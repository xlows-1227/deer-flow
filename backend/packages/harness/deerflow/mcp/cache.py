"""Cache for MCP tools to avoid repeated loading."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from langchain_core.tools import BaseTool

from deerflow.config.effective_config import extensions_config_fingerprint
from deerflow.config.extensions_config import ExtensionsConfig

logger = logging.getLogger(__name__)

# A failed (re)initialization must never replace a working tool set with an
# empty one, and the next turn must not pay the connect timeout again. Failures
# therefore keep the previous entry and schedule one background retry.
MCP_PREWARM_DELAY_SECONDS = 5.0
MCP_PREWARM_ATTEMPTS = 3


@dataclass
class _McpToolsCacheEntry:
    tools: list[BaseTool]
    fingerprint: str
    initialized: bool = True


_initialization_lock = asyncio.Lock()
_cache_by_user: dict[str, _McpToolsCacheEntry] = {}
_prewarm_tasks: dict[str, asyncio.Task] = {}


def _cache_key(user_id: str | None) -> str:
    return user_id or "default"


def invalidate_mcp_tools_cache_for_user(user_id: str) -> None:
    """Drop the cached MCP tools for ``user_id`` and close their live sessions.

    The MCP tools cache (``_cache_by_user``) has no TTL by design: it is kept
    fresh via this push-based invalidation, triggered whenever a user's
    extensions config changes. The matching persistent MCP sessions are
    namespaced as ``"<user_id>::<server>"`` in the session pool, so we close
    them by prefix.

    Cross-process note: this only affects the current process. Standard
    deployments (``make dev`` / Docker / prod) run the agent runtime inside
    the Gateway process, so the write and the agent share this cache. The
    LangGraph Studio dev workflow runs the graph in a separate process that
    does not receive this push; there the cache self-heals within
    ``_USER_EXTENSIONS_CACHE_TTL_SECONDS`` (see ``effective_config.py``) once
    the fingerprint is recomputed.
    """
    _cache_by_user.pop(_cache_key(user_id), None)
    task = _prewarm_tasks.pop(_cache_key(user_id), None)
    if task is not None and not task.done():
        task.cancel()
    try:
        from deerflow.mcp.session_pool import get_session_pool

        pool = get_session_pool()
        pool.close_servers_by_prefix(f"{_cache_key(user_id)}::")
    except Exception:
        logger.debug("Could not close MCP sessions for user %s", user_id, exc_info=True)


def reset_mcp_tools_cache() -> None:
    """Reset all MCP tools caches (for tests or global reload)."""
    global _cache_by_user
    _cache_by_user = {}
    for task in list(_prewarm_tasks.values()):
        if not task.done():
            task.cancel()
    _prewarm_tasks.clear()
    try:
        from deerflow.mcp.session_pool import get_session_pool, reset_session_pool

        pool = get_session_pool()
        pool.close_all_sync()
        reset_session_pool()
    except Exception:
        logger.debug("Could not reset MCP session pool on cache reset", exc_info=True)
    try:
        from deerflow.mcp.tools import reset_mcp_server_availability

        reset_mcp_server_availability()
    except Exception:
        logger.debug("Could not reset MCP server availability markers", exc_info=True)
    logger.info("MCP tools cache reset")


async def initialize_mcp_tools(
    *,
    user_id: str | None = None,
    extensions_config: ExtensionsConfig | None = None,
) -> list[BaseTool]:
    """Initialize and cache MCP tools for a user."""
    return await _ensure_cached_tools(user_id=user_id, extensions_config=extensions_config)


async def _ensure_cached_tools(
    *,
    user_id: str | None = None,
    extensions_config: ExtensionsConfig | None = None,
) -> list[BaseTool]:
    from deerflow.config.extensions_config import ExtensionsConfig as ExtensionsConfigClass
    from deerflow.mcp.tools import get_mcp_tools

    key = _cache_key(user_id)
    config = extensions_config or ExtensionsConfigClass.from_file()
    fingerprint = extensions_config_fingerprint(config)
    existing = _cache_by_user.get(key)
    if existing is not None and existing.fingerprint == fingerprint and existing.initialized:
        return existing.tools

    async with _initialization_lock:
        existing = _cache_by_user.get(key)
        if existing is not None and existing.fingerprint == fingerprint and existing.initialized:
            return existing.tools

        logger.info("Initializing MCP tools for user %s...", key)
        try:
            tools = await get_mcp_tools(extensions_config=config, user_id=key)
        except Exception:
            # Keep the previous tool set: writing an empty list here would make
            # every later turn believe no MCP server is configured. The retry
            # runs in the background so this turn is not blocked either.
            logger.exception(
                "MCP tool initialization failed for user %s; keeping the previous tool set (%d tool(s))",
                key,
                len(existing.tools) if existing is not None else 0,
            )
            _schedule_prewarm(key, config)
            return existing.tools if existing is not None else []
        _cache_by_user[key] = _McpToolsCacheEntry(tools=tools, fingerprint=fingerprint)
        logger.info("MCP tools initialized for user %s: %s tool(s)", key, len(tools))
        return tools


def _schedule_prewarm(key: str, config: ExtensionsConfig | None) -> None:
    """Retry MCP initialization in the background after a failure."""
    task = _prewarm_tasks.get(key)
    if task is not None and not task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.debug("No running event loop; skipping MCP background prewarm for user %s", key)
        return
    task = loop.create_task(_prewarm_loop(key, config))
    _prewarm_tasks[key] = task
    task.add_done_callback(lambda finished: _prewarm_tasks.pop(key, None) if _prewarm_tasks.get(key) is finished else None)


async def _prewarm_loop(key: str, config: ExtensionsConfig | None) -> None:
    """Reconnect a failed MCP tool set without blocking a user turn."""
    for attempt in range(1, MCP_PREWARM_ATTEMPTS + 1):
        await asyncio.sleep(MCP_PREWARM_DELAY_SECONDS * attempt)
        try:
            tools = await _ensure_cached_tools(user_id=key, extensions_config=config)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("MCP background prewarm attempt %d failed for user %s", attempt, key, exc_info=True)
            continue
        if tools:
            logger.info("MCP background prewarm succeeded for user %s: %d tool(s)", key, len(tools))
            return
    logger.warning("MCP background prewarm gave up for user %s after %d attempts", key, MCP_PREWARM_ATTEMPTS)


def get_cached_mcp_tools(
    *,
    user_id: str | None = None,
    extensions_config: ExtensionsConfig | None = None,
) -> list[BaseTool]:
    """Get cached MCP tools with lazy initialization.

    Never blocks a running event loop: when the cache is cold inside async code
    the (potentially slow) connect is moved to a background task and the caller
    gets the cached set — or an empty list — immediately.
    """
    key = _cache_key(user_id)
    config = extensions_config
    if config is not None:
        fingerprint = extensions_config_fingerprint(config)
        existing = _cache_by_user.get(key)
        if existing is not None and existing.fingerprint == fingerprint:
            return existing.tools

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        existing = _cache_by_user.get(key)
        if existing is not None:
            return existing.tools
        logger.info("MCP tools for user %s are cold; initializing in the background", key)
        _schedule_prewarm(key, extensions_config)
        return []

    try:
        loop = asyncio.get_event_loop()
        return loop.run_until_complete(_ensure_cached_tools(user_id=user_id, extensions_config=extensions_config))
    except RuntimeError:
        try:
            return asyncio.run(_ensure_cached_tools(user_id=user_id, extensions_config=extensions_config))
        except Exception:
            logger.exception("Failed to lazy-initialize MCP tools for user %s", key)
            return []
