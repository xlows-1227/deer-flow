"""Load MCP tools using langchain-mcp-adapters with persistent sessions."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from langgraph.config import get_config

from deerflow.config.extensions_config import ExtensionsConfig
from deerflow.mcp.client import build_servers_config
from deerflow.mcp.oauth import build_oauth_tool_interceptor, get_initial_oauth_headers
from deerflow.mcp.session_pool import get_session_pool
from deerflow.reflection import resolve_variable
from deerflow.tools.sync import make_sync_tool_wrapper
from deerflow.tools.types import Runtime

logger = logging.getLogger(__name__)

# Final function names exposed to the model: letters/digits/underscore/hyphen,
# must start with a letter, max 64 chars.
_TOOL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

# A server that failed discovery is skipped for this long. Reconnecting every
# turn would pay the full connect timeout on each request, and the model would
# keep seeing a tool list that cannot work.
MCP_SERVER_FAILURE_RETRY_SECONDS = 60.0
# Extra slack on top of the configured per-server timeout for tool discovery.
_SERVER_DISCOVERY_SLACK_SECONDS = 5.0

_server_unavailable_until: dict[str, float] = {}


class McpToolsUnavailableError(RuntimeError):
    """Raised when every configured MCP server failed tool discovery.

    Callers (the tools cache) use this to keep the previously cached tool set
    instead of overwriting it with an empty list.
    """


def reset_mcp_server_availability() -> None:
    """Clear per-server failure markers (tests / global reload)."""
    _server_unavailable_until.clear()


def _server_available(server_name: str, now: float) -> bool:
    until = _server_unavailable_until.get(server_name)
    return until is None or now >= until


def _mark_server_unavailable(server_name: str, now: float) -> None:
    _server_unavailable_until[server_name] = now + MCP_SERVER_FAILURE_RETRY_SECONDS


def _mark_server_available(server_name: str) -> None:
    _server_unavailable_until.pop(server_name, None)


def _extract_thread_id(runtime: Runtime | None) -> str:
    """Extract thread_id from the injected tool runtime or LangGraph config."""
    if runtime is not None:
        tid = runtime.context.get("thread_id") if runtime.context else None
        if tid is not None:
            return str(tid)
        config = runtime.config or {}
        tid = config.get("configurable", {}).get("thread_id")
        if tid is not None:
            return str(tid)

    try:
        tid = get_config().get("configurable", {}).get("thread_id")
        return str(tid) if tid is not None else "default"
    except RuntimeError:
        return "default"


def _convert_call_tool_result(call_tool_result: Any) -> Any:
    """Convert an MCP CallToolResult to the LangChain ``content_and_artifact`` format.

    Implements the same conversion logic as the adapter without relying on
    the private ``langchain_mcp_adapters.tools._convert_call_tool_result`` symbol.
    """
    from langchain_core.messages import ToolMessage
    from langchain_core.messages.content import create_file_block, create_image_block, create_text_block
    from langchain_core.tools import ToolException
    from mcp.types import EmbeddedResource, ImageContent, ResourceLink, TextContent, TextResourceContents

    # Pass ToolMessage through directly (interceptor short-circuit).
    if isinstance(call_tool_result, ToolMessage):
        return call_tool_result, None

    # Pass LangGraph Command through directly when langgraph is installed.
    try:
        from langgraph.types import Command

        if isinstance(call_tool_result, Command):
            return call_tool_result, None
    except ImportError:
        # langgraph is optional; if unavailable, continue with standard MCP content conversion.
        pass

    # Convert MCP content blocks to LangChain content blocks.
    lc_content = []
    for item in call_tool_result.content:
        if isinstance(item, TextContent):
            lc_content.append(create_text_block(text=item.text))
        elif isinstance(item, ImageContent):
            lc_content.append(create_image_block(base64=item.data, mime_type=item.mimeType))
        elif isinstance(item, ResourceLink):
            mime = item.mimeType or None
            if mime and mime.startswith("image/"):
                lc_content.append(create_image_block(url=str(item.uri), mime_type=mime))
            else:
                lc_content.append(create_file_block(url=str(item.uri), mime_type=mime))
        elif isinstance(item, EmbeddedResource):
            from mcp.types import BlobResourceContents

            res = item.resource
            if isinstance(res, TextResourceContents):
                lc_content.append(create_text_block(text=res.text))
            elif isinstance(res, BlobResourceContents):
                mime = res.mimeType or None
                if mime and mime.startswith("image/"):
                    lc_content.append(create_image_block(base64=res.blob, mime_type=mime))
                else:
                    lc_content.append(create_file_block(base64=res.blob, mime_type=mime))
            else:
                lc_content.append(create_text_block(text=str(res)))
        else:
            lc_content.append(create_text_block(text=str(item)))

    if call_tool_result.isError:
        error_parts = [item["text"] for item in lc_content if isinstance(item, dict) and item.get("type") == "text"]
        raise ToolException("\n".join(error_parts) if error_parts else str(lc_content))

    artifact = None
    if call_tool_result.structuredContent is not None:
        artifact = {"structured_content": call_tool_result.structuredContent}

    return lc_content, artifact


def _make_session_pool_tool(
    tool: BaseTool,
    server_name: str,
    connection: dict[str, Any],
    tool_interceptors: list[Any] | None = None,
    *,
    pool_server_name: str | None = None,
) -> BaseTool:
    """Wrap an MCP tool so it reuses a persistent session from the pool.

    Replaces the per-call session creation with pool-managed sessions scoped
    by ``(server_name, thread_id)``.  This ensures stateful MCP servers (e.g.
    Playwright) keep their state across tool calls within the same thread.

    The configured ``tool_interceptors`` (OAuth, custom) are preserved and
    applied on every call before invoking the pooled session.
    """
    # Strip the server-name prefix to recover the original MCP tool name.
    original_name = tool.name
    prefix = f"{server_name}_"
    if original_name.startswith(prefix):
        original_name = original_name[len(prefix) :]

    pool = get_session_pool()
    session_server_name = pool_server_name or server_name

    async def call_with_persistent_session(
        runtime: Runtime | None = None,
        **arguments: Any,
    ) -> Any:
        thread_id = _extract_thread_id(runtime)
        session = await pool.get_session(session_server_name, thread_id, connection)

        if tool_interceptors:
            from langchain_mcp_adapters.interceptors import MCPToolCallRequest

            async def base_handler(request: MCPToolCallRequest) -> Any:
                return await session.call_tool(request.name, request.args)

            handler = base_handler
            for interceptor in reversed(tool_interceptors):
                outer = handler

                async def wrapped(req: Any, _i: Any = interceptor, _h: Any = outer) -> Any:
                    return await _i(req, _h)

                handler = wrapped

            request = MCPToolCallRequest(
                name=original_name,
                args=arguments,
                server_name=server_name,
                runtime=runtime,
            )
            call_tool_result = await handler(request)
        else:
            call_tool_result = await session.call_tool(original_name, arguments)

        return _convert_call_tool_result(call_tool_result)

    return StructuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
        coroutine=call_with_persistent_session,
        response_format="content_and_artifact",
        metadata=tool.metadata,
    )


def _namespaced_server_name(user_id: str, server_name: str) -> str:
    return f"{user_id}::{server_name}"


async def _discover_server_tools(
    server_name: str,
    params: dict[str, Any],
    tool_interceptors: list[Any],
) -> list[BaseTool]:
    """Connect to exactly one MCP server and return its tools.

    A dedicated client per server keeps failures isolated: one unreachable
    server can no longer empty the whole tool list, and its configured
    ``timeout`` bounds the wait.
    """
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient(
        {server_name: params},
        tool_interceptors=tool_interceptors,
        tool_name_prefix=True,
    )
    timeout = float(params.get("timeout") or 30.0) + _SERVER_DISCOVERY_SLACK_SECONDS
    return list(await asyncio.wait_for(client.get_tools(), timeout=timeout))


async def _discover_tools_isolated(
    servers_config: dict[str, dict[str, Any]],
    tool_interceptors: list[Any],
) -> tuple[list[BaseTool], dict[str, str]]:
    """Discover tools per server; failures only drop that server's tools."""
    now = time.time()
    pending: list[tuple[str, dict[str, Any]]] = []
    for server_name, params in servers_config.items():
        if _server_available(server_name, now):
            pending.append((server_name, params))
            continue
        remaining = max(0.0, _server_unavailable_until.get(server_name, now) - now)
        logger.warning(
            "MCP server %s 不可用（失败冷却中，%.0fs 后重试）：本轮不暴露它的任何工具",
            server_name,
            remaining,
        )

    if not pending:
        raise McpToolsUnavailableError("all configured MCP servers are cooling down after failures")

    results = await asyncio.gather(
        *(_discover_server_tools(server_name, params, tool_interceptors) for server_name, params in pending),
        return_exceptions=True,
    )

    tools: list[BaseTool] = []
    failures: dict[str, str] = {}
    for (server_name, _params), result in zip(pending, results, strict=True):
        if isinstance(result, BaseException):
            _mark_server_unavailable(server_name, now)
            failures[server_name] = str(result)
            logger.warning(
                "MCP server %s 不可用：%s（该 server 的工具本轮全部丢弃，模型不应假设它们存在）",
                server_name,
                result,
            )
            continue
        _mark_server_available(server_name)
        tools.extend(result)

    if failures:
        logger.warning(
            "MCP tool discovery failures: %d/%d server(s) unavailable (%s); %d tool(s) kept from healthy servers",
            len(failures),
            len(pending),
            ", ".join(sorted(failures)),
            len(tools),
        )
    if failures and not tools and len(failures) == len(pending):
        raise McpToolsUnavailableError(
            "MCP tool discovery failed for every configured server: " + ", ".join(sorted(failures))
        )
    return tools, failures


async def get_mcp_tools(
    *,
    extensions_config: ExtensionsConfig | None = None,
    user_id: str = "default",
) -> list[BaseTool]:
    """Get all tools from enabled MCP servers.

    Tools are wrapped with persistent-session logic so that consecutive
    calls within the same thread reuse the same MCP session.

    Returns:
        List of LangChain tools from all enabled MCP servers.
    """
    try:
        import langchain_mcp_adapters.client  # noqa: F401 - availability probe
    except ImportError:
        logger.warning("langchain-mcp-adapters not installed. Install it to enable MCP tools: pip install langchain-mcp-adapters")
        return []

    # NOTE: We use ExtensionsConfig.from_file() instead of get_extensions_config()
    # to always read the latest configuration from disk. This ensures that changes
    # made through the Gateway API (which runs in a separate process) are immediately
    # reflected when initializing MCP tools.
    extensions_config = extensions_config or ExtensionsConfig.from_file()
    servers_config = build_servers_config(extensions_config)

    if not servers_config:
        logger.info("No enabled MCP servers configured")
        return []

    try:
        # Create the multi-server MCP client
        logger.info(f"Initializing MCP client with {len(servers_config)} server(s)")

        # Inject initial OAuth headers for server connections (tool discovery/session init)
        initial_oauth_headers = await get_initial_oauth_headers(extensions_config)
        for server_name, auth_header in initial_oauth_headers.items():
            if server_name not in servers_config:
                continue
            if servers_config[server_name].get("transport") in ("sse", "http", "streamable_http"):
                existing_headers = dict(servers_config[server_name].get("headers", {}))
                existing_headers["Authorization"] = auth_header
                servers_config[server_name]["headers"] = existing_headers

        tool_interceptors: list[Any] = []
        oauth_interceptor = build_oauth_tool_interceptor(extensions_config)
        if oauth_interceptor is not None:
            tool_interceptors.append(oauth_interceptor)

        # Load custom interceptors declared in extensions_config.json
        # Format: "mcpInterceptors": ["pkg.module:builder_func", ...]
        raw_interceptor_paths = (extensions_config.model_extra or {}).get("mcpInterceptors")
        if isinstance(raw_interceptor_paths, str):
            raw_interceptor_paths = [raw_interceptor_paths]
        elif not isinstance(raw_interceptor_paths, list):
            if raw_interceptor_paths is not None:
                logger.warning(f"mcpInterceptors must be a list of strings, got {type(raw_interceptor_paths).__name__}; skipping")
            raw_interceptor_paths = []
        for interceptor_path in raw_interceptor_paths:
            try:
                builder = resolve_variable(interceptor_path)
                interceptor = builder()
                if callable(interceptor):
                    tool_interceptors.append(interceptor)
                    logger.info(f"Loaded MCP interceptor: {interceptor_path}")
                elif interceptor is not None:
                    logger.warning(f"Builder {interceptor_path} returned non-callable {type(interceptor).__name__}; skipping")
            except Exception as e:
                logger.warning(
                    f"Failed to load MCP interceptor {interceptor_path}: {e}",
                    exc_info=True,
                )

        # Discover tool definitions per server (temporary sessions; the
        # persistent-session wrapping is applied below). A failing server only
        # loses its own tools and is skipped for a short retry window.
        tools, _failures = await _discover_tools_isolated(servers_config, tool_interceptors)
        logger.info(f"Successfully loaded {len(tools)} tool(s) from MCP servers")

        # Drop tools whose final function name is invalid for the model
        # (e.g. overlong ``{server}_{tool}``); one bad adapter name would make
        # the whole chat completion fail with 400.
        valid_tools: list[BaseTool] = []
        for tool in tools:
            if not _TOOL_NAME_RE.fullmatch(tool.name):
                logger.warning(f"Skipping MCP tool with invalid function name: {tool.name!r}")
                continue
            valid_tools.append(tool)
        tools = valid_tools

        # Wrap each tool with persistent-session logic.
        wrapped_tools: list[BaseTool] = []
        for tool in tools:
            tool_server: str | None = None
            for name in servers_config:
                if tool.name.startswith(f"{name}_"):
                    tool_server = name
                    break

            if tool_server is not None:
                pool_server_name = _namespaced_server_name(user_id, tool_server)
                wrapped_tools.append(
                    _make_session_pool_tool(
                        tool,
                        tool_server,
                        servers_config[tool_server],
                        tool_interceptors,
                        pool_server_name=pool_server_name,
                    )
                )
            else:
                wrapped_tools.append(tool)

        # Patch tools to support sync invocation, as deerflow client streams synchronously
        for tool in wrapped_tools:
            if getattr(tool, "func", None) is None and getattr(tool, "coroutine", None) is not None:
                tool.func = make_sync_tool_wrapper(tool.coroutine, tool.name)

        return wrapped_tools

    except McpToolsUnavailableError:
        # Let the tools cache decide: it keeps the previous tool set alive
        # instead of overwriting it with an empty list.
        raise
    except Exception as e:
        logger.error(f"Failed to load MCP tools: {e}", exc_info=True)
        return []
