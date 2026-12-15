"""MCP tool discovery isolation, failure cooldown and cache retention."""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.tools import StructuredTool

from deerflow.config.extensions_config import ExtensionsConfig, McpServerConfig
from deerflow.mcp import cache as mcp_cache
from deerflow.mcp import tools as mcp_tools


def _tool(name: str) -> StructuredTool:
    return StructuredTool(name=name, description="x", func=lambda: "ok", args_schema={})


@pytest.fixture(autouse=True)
def _reset_state():
    mcp_tools.reset_mcp_server_availability()
    mcp_cache.reset_mcp_tools_cache()
    yield
    mcp_tools.reset_mcp_server_availability()
    mcp_cache.reset_mcp_tools_cache()


def _config(**servers: dict) -> ExtensionsConfig:
    return ExtensionsConfig(
        mcp_servers={name: McpServerConfig(enabled=True, command="run", **params) for name, params in servers.items()}
    )


@pytest.mark.asyncio
async def test_one_failed_server_keeps_the_healthy_server_tools(monkeypatch):
    async def fake_discover(server_name, params, interceptors):
        if server_name == "broken":
            raise TimeoutError("connect timeout")
        return [_tool(f"{server_name}-tool")]

    monkeypatch.setattr(mcp_tools, "_discover_server_tools", fake_discover)
    monkeypatch.setattr(mcp_tools, "build_servers_config", lambda config: config.mcp_servers)

    tools = await mcp_tools.get_mcp_tools(extensions_config=_config(healthy={}, broken={}), user_id="u1")

    assert [tool.name for tool in tools] == ["healthy-tool"]
    assert "broken" in mcp_tools._server_unavailable_until


@pytest.mark.asyncio
async def test_failed_server_is_skipped_within_the_retry_window(monkeypatch):
    calls: list[str] = []

    async def fake_discover(server_name, params, interceptors):
        calls.append(server_name)
        raise RuntimeError("still down")

    monkeypatch.setattr(mcp_tools, "_discover_server_tools", fake_discover)
    monkeypatch.setattr(mcp_tools, "build_servers_config", lambda config: config.mcp_servers)
    config = _config(broken={})

    with pytest.raises(mcp_tools.McpToolsUnavailableError):
        await mcp_tools.get_mcp_tools(extensions_config=config, user_id="u1")
    with pytest.raises(mcp_tools.McpToolsUnavailableError):
        await mcp_tools.get_mcp_tools(extensions_config=config, user_id="u1")

    # Second call must not pay the connect timeout again.
    assert calls == ["broken"]


@pytest.mark.asyncio
async def test_all_servers_failing_raises_instead_of_returning_empty(monkeypatch):
    async def fake_discover(server_name, params, interceptors):
        raise ConnectionError("no route")

    monkeypatch.setattr(mcp_tools, "_discover_server_tools", fake_discover)
    monkeypatch.setattr(mcp_tools, "build_servers_config", lambda config: config.mcp_servers)

    with pytest.raises(mcp_tools.McpToolsUnavailableError):
        await mcp_tools.get_mcp_tools(extensions_config=_config(a={}, b={}), user_id="u1")


@pytest.mark.asyncio
async def test_successful_server_clears_its_failure_marker(monkeypatch):
    async def fake_discover(server_name, params, interceptors):
        return []

    monkeypatch.setattr(mcp_tools, "_discover_server_tools", fake_discover)
    monkeypatch.setattr(mcp_tools, "build_servers_config", lambda config: config.mcp_servers)
    mcp_tools._server_unavailable_until["a"] = float("inf")

    await mcp_tools.get_mcp_tools(extensions_config=_config(b={}), user_id="u1")

    assert "b" not in mcp_tools._server_unavailable_until


def test_cache_keeps_the_previous_tool_set_when_initialization_fails(monkeypatch):
    config = _config(srv={})
    # A config change forces re-initialization while the previous tool set is
    # still usable.
    changed_config = _config(srv={}, extra={})
    calls = {"count": 0}

    async def fake_get_mcp_tools(*, extensions_config=None, user_id="default"):
        calls["count"] += 1
        if calls["count"] == 1:
            return [_tool("srv-tool")]
        raise mcp_tools.McpToolsUnavailableError("all down")

    monkeypatch.setattr("deerflow.mcp.tools.get_mcp_tools", fake_get_mcp_tools)
    prewarm_calls: list[str] = []
    monkeypatch.setattr(mcp_cache, "_schedule_prewarm", lambda key, cfg: prewarm_calls.append(key))

    first = asyncio.run(mcp_cache._ensure_cached_tools(user_id="u1", extensions_config=config))
    second = asyncio.run(mcp_cache._ensure_cached_tools(user_id="u1", extensions_config=changed_config))

    assert [tool.name for tool in first] == ["srv-tool"]
    # The empty/failed result must NOT overwrite the working tool set.
    assert [tool.name for tool in second] == ["srv-tool"]
    assert prewarm_calls == ["u1"]


def test_cold_cache_inside_event_loop_does_not_block(monkeypatch):
    prewarm_calls: list[str] = []
    monkeypatch.setattr(mcp_cache, "_schedule_prewarm", lambda key, cfg: prewarm_calls.append(key))

    async def scenario():
        return mcp_cache.get_cached_mcp_tools(user_id="u1")

    assert asyncio.run(scenario()) == []
    assert prewarm_calls == ["u1"]


def test_server_timeout_default_and_override():
    assert McpServerConfig(enabled=True, command="x").timeout == 30.0
    assert McpServerConfig(enabled=True, command="x", timeout=5).timeout == 5.0
