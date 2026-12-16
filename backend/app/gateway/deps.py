"""Centralized accessors for singleton objects stored on ``app.state``.

**Getters** (used by routers): raise 503 when a required dependency is
missing, except ``get_store`` which returns ``None``.

``AppConfig`` is intentionally *not* cached on ``app.state``. Routers and the
run path resolve it through :func:`deerflow.config.app_config.get_app_config`,
which performs mtime-based hot reload, so edits to ``config.yaml`` take
effect on the next request without a process restart. The engines created in
:func:`langgraph_runtime` (stream bridge, persistence, checkpointer, store,
run-event store) accept a ``startup_config`` snapshot — they are
restart-required by design and stay bound to that snapshot to keep the live
process consistent with itself.

Initialization is handled directly in ``app.py`` via :class:`AsyncExitStack`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from typing import TYPE_CHECKING, TypeVar, cast

from fastapi import FastAPI, HTTPException, Request
from langgraph.types import Checkpointer

from deerflow.config.app_config import AppConfig, get_app_config
from deerflow.persistence.feedback import FeedbackRepository
from deerflow.runtime import RunContext, RunManager, StreamBridge
from deerflow.runtime.events.store.base import RunEventStore
from deerflow.runtime.runs.store.base import RunStore

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.gateway.auth.ldap_provider import LdapAuthProvider
    from app.gateway.auth.local_provider import LocalAuthProvider
    from app.gateway.auth.repositories.sqlite import SQLiteUserRepository
    from deerflow.persistence.agent_api_key import AgentAPIKeyRepository
    from deerflow.persistence.agent_channel import AgentChannelRepository
    from deerflow.persistence.agent_usage import AgentUsageRepository
    from deerflow.persistence.api_key import APIKeyRepository
    from deerflow.persistence.external_audit import ExternalAuditRepository
    from deerflow.persistence.external_conversation import ExternalConversationRepository
    from deerflow.persistence.external_idempotency import ExternalIdempotencyRepository
    from deerflow.persistence.invite_code import InviteCodeRepository
    from deerflow.persistence.published_agent import PublishedAgentRepository
    from deerflow.persistence.skill_share.store import SkillShareRepository
    from deerflow.persistence.thread_meta.base import ThreadMetaStore
    from deerflow.publishing.quota import QuotaLedger
    from deerflow.publishing.resolver import PublishedAgentResolver
    from deerflow.runtime import RunRecord


T = TypeVar("T")


async def _mark_latest_recovered_threads_error(
    run_manager: RunManager,
    thread_store: ThreadMetaStore,
    recovered_runs: list[RunRecord],
) -> None:
    """Mark thread status as error only when its newest run was recovered."""
    recovered_by_thread: dict[str, set[str]] = {}
    for record in recovered_runs:
        recovered_by_thread.setdefault(record.thread_id, set()).add(record.run_id)

    for thread_id, recovered_run_ids in recovered_by_thread.items():
        try:
            latest_runs = await run_manager.list_by_thread(thread_id, user_id=None, limit=1)
        except Exception:
            logger.warning("Failed to find latest run for thread %s during run reconciliation", thread_id, exc_info=True)
            continue
        if not latest_runs or latest_runs[0].run_id not in recovered_run_ids:
            continue
        try:
            await thread_store.update_status(thread_id, "error", user_id=None)
        except Exception:
            logger.warning("Failed to mark thread %s as error during run reconciliation", thread_id, exc_info=True)


def get_config() -> AppConfig:
    """Return the freshest ``AppConfig`` for the current request.

    Routes through :func:`deerflow.config.app_config.get_app_config`, which
    honours runtime ``ContextVar`` overrides and reloads ``config.yaml`` from
    disk when its mtime changes. ``AppConfig`` is not cached on ``app.state``
    at all — the only startup-time snapshot lives as a local
    ``startup_config`` variable inside ``lifespan()`` and is passed
    explicitly into :func:`langgraph_runtime` for the engines that are
    restart-required by design. Routing every request through
    :func:`get_app_config` closes the bytedance/deer-flow issue #3107 BUG-001
    split-brain where the worker / lead-agent thread saw a stale startup
    snapshot.

    Any failure to materialise the config (missing file, permission denied,
    YAML parse error, validation error) is reported as 503 — semantically
    "the gateway cannot serve requests without a usable configuration" — and
    logged with the original exception so operators have something to debug.
    """
    try:
        return get_app_config()
    except Exception as exc:  # noqa: BLE001 - request boundary: log and degrade gracefully
        logger.exception("Failed to load AppConfig at request time")
        raise HTTPException(status_code=503, detail="Configuration not available") from exc


@asynccontextmanager
async def langgraph_runtime(app: FastAPI, startup_config: AppConfig) -> AsyncGenerator[None, None]:
    """Bootstrap and tear down all LangGraph runtime singletons.

    ``startup_config`` is the ``AppConfig`` snapshot taken once during
    ``lifespan()`` for one-shot infrastructure bootstrap. The engines and
    stores constructed here (stream bridge, persistence engine, checkpointer,
    store, run-event store) are restart-required by design — they hold live
    connections, file handles, or singleton providers — so they bind to this
    snapshot and survive across `config.yaml` edits. Request-time consumers
    must still go through :func:`get_config` for any field that should be
    hot-reloadable. See ``backend/CLAUDE.md`` "Config Hot-Reload Boundary".

    The matching ``run_events_config`` is frozen onto ``app.state`` so
    :func:`get_run_context` pairs a freshly-loaded ``AppConfig`` with the
    *startup-time* run-events configuration the underlying ``event_store``
    was built from — otherwise the runtime could end up combining a live
    new ``run_events_config`` with an event store still bound to the
    previous backend.

    Usage in ``app.py``::

        async with langgraph_runtime(app, startup_config):
            yield
    """
    from deerflow.persistence.engine import close_engine, get_session_factory, init_engine_from_config
    from deerflow.runtime import make_store, make_stream_bridge
    from deerflow.runtime.checkpointer.async_provider import make_checkpointer
    from deerflow.runtime.events.store import make_run_event_store

    async with AsyncExitStack() as stack:
        config = startup_config

        app.state.stream_bridge = await stack.enter_async_context(make_stream_bridge(config))

        # Initialize persistence engine BEFORE checkpointer so that
        # auto-create-database logic runs first (postgres backend).
        await init_engine_from_config(config.database)

        app.state.checkpointer = await stack.enter_async_context(make_checkpointer(config))
        app.state.store = await stack.enter_async_context(make_store(config))

        # Initialize repositories — one get_session_factory() call for all.
        sf = get_session_factory()
        if sf is not None:
            from app.channels.store import DbMappingStore
            from deerflow.persistence.agent_api_key import AgentAPIKeyRepository
            from deerflow.persistence.agent_channel import AgentChannelRepository
            from deerflow.persistence.agent_usage import AgentUsageRepository
            from deerflow.persistence.api_key import APIKeyRepository
            from deerflow.persistence.channel_mapping import ChannelEventRepository
            from deerflow.persistence.external_audit import ExternalAuditRepository
            from deerflow.persistence.external_conversation import ExternalConversationRepository
            from deerflow.persistence.external_idempotency import ExternalIdempotencyRepository
            from deerflow.persistence.feedback import FeedbackRepository
            from deerflow.persistence.invite_code import InviteCodeRepository
            from deerflow.persistence.published_agent import PublishedAgentRepository
            from deerflow.persistence.run import RunRepository
            from deerflow.persistence.scheduled_task import make_scheduled_task_store

            app.state.run_store = RunRepository(sf)
            app.state.feedback_repo = FeedbackRepository(sf)
            app.state.scheduler_store = make_scheduled_task_store(sf)
            from deerflow.persistence.scheduled_task_run import ScheduledTaskRunRepository

            app.state.scheduler_run_store = ScheduledTaskRunRepository(sf)
            app.state.api_key_repo = APIKeyRepository(sf)
            from app.gateway.external.config import get_external_api_config

            external_api_cfg = get_external_api_config()
            app.state.agent_api_key_repo = AgentAPIKeyRepository(
                sf,
                pepper=external_api_cfg.api_key_pepper,
            )
            app.state.agent_channel_repo = AgentChannelRepository(sf)
            app.state.channel_mapping_store = DbMappingStore(sf)
            app.state.channel_event_repo = ChannelEventRepository(sf)
            app.state.published_agent_repo = PublishedAgentRepository(sf)
            app.state.agent_usage_repo = AgentUsageRepository(sf)
            app.state.external_conversation_repo = ExternalConversationRepository(sf)
            app.state.external_idempotency_repo = ExternalIdempotencyRepository(sf)
            app.state.external_audit_repo = ExternalAuditRepository(sf)
            app.state.invite_code_repo = InviteCodeRepository(sf)
            from deerflow.persistence.skill_share.store import SkillShareRepository
            app.state.skill_share_repo = SkillShareRepository(sf)

            from deerflow.connectors.service import make_connector_service
            from deerflow.persistence.agent_release import AgentReleaseRepository
            from deerflow.persistence.skill_revision import SkillRevisionRepository
            from deerflow.publishing.content_store import get_content_store
            from deerflow.publishing.quota import PublishedQuotaResolver, QuotaLedger
            from deerflow.publishing.resolver import PublishedAgentResolver
            from deerflow.publishing.skills_index import ConnectorServiceRepo

            quota_resolver = PublishedQuotaResolver(
                startup_config.publishing.platform_quota,
                app.state.agent_api_key_repo,
            )
            app.state.publishing_platform_quota = startup_config.publishing.platform_quota
            app.state.publishing_model_costs = {model_name: pricing.model_dump(mode="json") for model_name, pricing in startup_config.publishing.model_costs.items()}
            app.state.quota_ledger = QuotaLedger(app.state.agent_usage_repo)

            app.state.published_agent_resolver = PublishedAgentResolver(
                agent_repo=app.state.published_agent_repo,
                release_repo=AgentReleaseRepository(sf),
                connector_repo=ConnectorServiceRepo(make_connector_service()),
                quota_resolver=quota_resolver,
                skill_revision_repo=SkillRevisionRepository(sf),
                content_store=get_content_store(),
            )
        else:
            from deerflow.persistence.scheduled_task import make_scheduled_task_store
            from deerflow.persistence.scheduled_task_run import MemoryScheduledTaskRunStore
            from deerflow.runtime.runs.store.memory import MemoryRunStore

            app.state.run_store = MemoryRunStore()
            app.state.feedback_repo = None
            app.state.scheduler_store = make_scheduled_task_store(None)
            app.state.scheduler_run_store = MemoryScheduledTaskRunStore()
            app.state.api_key_repo = None
            app.state.agent_api_key_repo = None
            app.state.agent_channel_repo = None
            app.state.channel_mapping_store = None
            app.state.channel_event_repo = None
            app.state.published_agent_repo = None
            app.state.published_agent_resolver = None
            app.state.agent_usage_repo = None
            app.state.publishing_model_costs = {}
            app.state.quota_ledger = None
            app.state.external_conversation_repo = None
            app.state.external_idempotency_repo = None
            app.state.external_audit_repo = None
            app.state.invite_code_repo = None

        from deerflow.persistence.thread_meta import make_thread_store

        app.state.thread_store = make_thread_store(sf, app.state.store)

        # Run event store. The store and the matching ``run_events_config`` are
        # both frozen at startup so ``get_run_context`` does not combine a
        # freshly-reloaded ``AppConfig.run_events`` with a store still bound to
        # the previous backend.
        run_events_config = getattr(config, "run_events", None)
        app.state.run_events_config = run_events_config
        app.state.run_event_store = make_run_event_store(run_events_config)

        # RunManager with store backing for persistence
        app.state.run_manager = RunManager(store=app.state.run_store)

        # Startup-only recovery: clean shutdowns return no active rows and the
        # thread-status update below becomes a no-op. Runs are process-local, so
        # a restart leaves durable pending/running rows behind; reconcile them
        # for every persistence backend (postgres included), not just sqlite.
        # The manager only converges rows whose last activity predates this
        # process start minus a safety window, so a live worker sharing the
        # database is never mistaken for an orphan.
        from deerflow.utils.time import now_iso

        process_start = now_iso()
        recovered_runs = await app.state.run_manager.reconcile_orphaned_inflight_runs(
            error="Gateway restarted before this run reached a durable final state.",
            before=process_start,
        )
        await _mark_latest_recovered_threads_error(app.state.run_manager, app.state.thread_store, recovered_runs)

        quota_recovery_task: asyncio.Task | None = None
        if app.state.agent_usage_repo is not None:
            try:
                from app.gateway.routers.agent_public_api import (
                    recover_pending_quota_settlements,
                    run_quota_settlement_recovery_loop,
                )
            except Exception:
                logger.exception("Failed to initialize published-Agent quota recovery")
            else:
                try:
                    recovered_settlements = await recover_pending_quota_settlements(app)
                    if recovered_settlements:
                        logger.info(
                            "Recovered %d published-Agent quota settlement(s)",
                            recovered_settlements,
                        )
                except Exception:
                    # The periodic task below keeps the durable outbox pending
                    # and retries after a transient startup failure.
                    logger.exception("Failed to recover published-Agent quota settlements")
                quota_recovery_task = asyncio.create_task(
                    run_quota_settlement_recovery_loop(app),
                    name="published-quota-settlement-recovery",
                )
                app.state.agent_quota_recovery_task = quota_recovery_task

        # Published-agent control plane services (M1). Built best-effort: when
        # persistence or a subsystem is unavailable the factory returns None and
        # the routers answer 503 rather than failing the whole startup. The
        # conversational agent tools reuse the same factories (they cannot
        # import app.*), so the Gateway and tool paths share one wiring.
        try:
            from deerflow.publishing.factory import (
                build_draft_service,
                build_import_service,
                build_publish_service,
            )

            app.state.draft_service = build_draft_service()
            app.state.publish_service = build_publish_service()
            app.state.import_service = build_import_service()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Published-agent services unavailable: %s", exc)
            app.state.draft_service = None
            app.state.publish_service = None
            app.state.import_service = None

        try:
            yield
        finally:
            if quota_recovery_task is not None:
                quota_recovery_task.cancel()
                with suppress(asyncio.CancelledError):
                    await quota_recovery_task
            await close_engine()


# ---------------------------------------------------------------------------
# Getters – called by routers per-request
# ---------------------------------------------------------------------------


def _require(attr: str, label: str) -> Callable[[Request], T]:
    """Create a FastAPI dependency that returns ``app.state.<attr>`` or 503."""

    def dep(request: Request) -> T:
        val = getattr(request.app.state, attr, None)
        if val is None:
            raise HTTPException(status_code=503, detail=f"{label} not available")
        return cast(T, val)

    dep.__name__ = dep.__qualname__ = f"get_{attr}"
    return dep


get_stream_bridge: Callable[[Request], StreamBridge] = _require("stream_bridge", "Stream bridge")
get_run_manager: Callable[[Request], RunManager] = _require("run_manager", "Run manager")
get_checkpointer: Callable[[Request], Checkpointer] = _require("checkpointer", "Checkpointer")
get_run_event_store: Callable[[Request], RunEventStore] = _require("run_event_store", "Run event store")
get_feedback_repo: Callable[[Request], FeedbackRepository] = _require("feedback_repo", "Feedback")
get_run_store: Callable[[Request], RunStore] = _require("run_store", "Run store")
get_scheduler_store: Callable[[Request], object] = _require("scheduler_store", "Scheduler store")
get_api_key_repo: Callable[[Request], APIKeyRepository] = _require("api_key_repo", "External API persistence")
get_agent_api_key_repo: Callable[[Request], AgentAPIKeyRepository] = _require("agent_api_key_repo", "Agent API Key persistence")
get_agent_channel_repo: Callable[[Request], AgentChannelRepository] = _require("agent_channel_repo", "Agent channel persistence")
get_published_agent_repo: Callable[[Request], PublishedAgentRepository] = _require("published_agent_repo", "Published Agent persistence")
get_published_agent_resolver: Callable[[Request], PublishedAgentResolver] = _require("published_agent_resolver", "Published Agent resolver")
get_agent_usage_repo: Callable[[Request], AgentUsageRepository] = _require("agent_usage_repo", "Agent usage persistence")
get_quota_ledger: Callable[[Request], QuotaLedger] = _require("quota_ledger", "Published Agent quota ledger")
get_external_conversation_repo: Callable[[Request], ExternalConversationRepository] = _require("external_conversation_repo", "External API persistence")
get_external_idempotency_repo: Callable[[Request], ExternalIdempotencyRepository] = _require("external_idempotency_repo", "External API persistence")
get_external_audit_repo: Callable[[Request], ExternalAuditRepository] = _require("external_audit_repo", "External API persistence")
get_invite_code_repo: Callable[[Request], InviteCodeRepository] = _require("invite_code_repo", "Invite code")
get_skill_share_repo: Callable[[Request], SkillShareRepository] = _require("skill_share_repo", "Skill share grants")


def get_optional_skill_share_repo(request: Request) -> SkillShareRepository | None:
    """Return the skill share repository, or ``None`` when sharing is disabled.

    Deployments without persistent shares (memory mode) must still serve the
    Skills API, so "is this skill shared with me?" checks degrade to ``False``
    instead of failing the endpoint with a 503.
    """
    return getattr(request.app.state, "skill_share_repo", None)


def get_store(request: Request):
    """Return the global store (may be ``None`` if not configured)."""
    return getattr(request.app.state, "store", None)


def get_thread_store(request: Request) -> ThreadMetaStore:
    """Return the thread metadata store (SQL or memory-backed)."""
    val = getattr(request.app.state, "thread_store", None)
    if val is None:
        raise HTTPException(status_code=503, detail="Thread metadata store not available")
    return val


def get_run_context(request: Request) -> RunContext:
    """Build a :class:`RunContext` from ``app.state`` singletons.

    Returns a *base* context with infrastructure dependencies. The
    ``app_config`` field is resolved live so per-run fields (e.g.
    ``models[*].max_tokens``) follow ``config.yaml`` edits; the
    ``event_store`` / ``run_events_config`` pair stays frozen to the snapshot
    captured in :func:`langgraph_runtime` so callers never see a store bound
    to one backend paired with a config pointing at another.
    """
    return RunContext(
        checkpointer=get_checkpointer(request),
        store=get_store(request),
        event_store=get_run_event_store(request),
        run_events_config=getattr(request.app.state, "run_events_config", None),
        thread_store=get_thread_store(request),
        app_config=get_config(),
    )


# ---------------------------------------------------------------------------
# Auth helpers (used by authz.py and auth middleware)
# ---------------------------------------------------------------------------

# Cached singletons to avoid repeated instantiation per request
_cached_local_provider: LocalAuthProvider | None = None
_cached_ldap_provider: LdapAuthProvider | None = None
_cached_repo: SQLiteUserRepository | None = None
_cached_session_factory_id: int | None = None


def get_local_provider() -> LocalAuthProvider:
    """Get or create the cached LocalAuthProvider singleton.

    Must be called after ``init_engine_from_config()`` — the shared
    session factory is required to construct the user repository.

    The cache is keyed on the session factory identity so that engine
    rebuilds (tests, hot reload, programmatic restarts) do not leave us
    holding a repository bound to a disposed engine.
    """
    global _cached_local_provider, _cached_repo, _cached_session_factory_id

    from app.gateway.auth.repositories.sqlite import SQLiteUserRepository
    from deerflow.persistence.engine import get_session_factory

    sf = get_session_factory()
    if sf is None:
        raise RuntimeError("get_local_provider() called before init_engine_from_config(); cannot access users table")

    current_sf_id = id(sf)
    if _cached_repo is None or _cached_session_factory_id != current_sf_id:
        _cached_repo = SQLiteUserRepository(sf)
        _cached_session_factory_id = current_sf_id
        # Both providers hold the repo, so recreate them when the repo changes.
        _cached_local_provider = None
        _cached_ldap_provider = None

    if _cached_local_provider is None:
        from app.gateway.auth.local_provider import LocalAuthProvider

        _cached_local_provider = LocalAuthProvider(repository=_cached_repo)
    return _cached_local_provider


def get_ldap_provider() -> LdapAuthProvider | None:
    """Get the cached :class:`LdapAuthProvider` singleton, or ``None`` if LDAP disabled.

    Shares the same :class:`SQLiteUserRepository` as the local provider so
    LDAP shadow rows live in the same ``users`` table. Returns ``None``
    when ``AUTH_LDAP_ENABLED`` is off so callers can short-circuit to the
    local provider.
    """
    global _cached_ldap_provider, _cached_repo, _cached_session_factory_id

    from app.gateway.auth.config import get_auth_config
    from app.gateway.auth.repositories.sqlite import SQLiteUserRepository
    from deerflow.persistence.engine import get_session_factory

    ldap_config = get_auth_config().ldap
    if not ldap_config.enabled:
        return None

    sf = get_session_factory()
    if sf is None:
        raise RuntimeError("get_ldap_provider() called before init_engine_from_config(); cannot access users table")

    current_sf_id = id(sf)
    if _cached_repo is None or _cached_session_factory_id != current_sf_id:
        _cached_repo = SQLiteUserRepository(sf)
        _cached_session_factory_id = current_sf_id
        _cached_local_provider = None
        _cached_ldap_provider = None

    if _cached_ldap_provider is None:
        from app.gateway.auth.ldap_provider import LdapAuthProvider

        _cached_ldap_provider = LdapAuthProvider(repository=_cached_repo, config=ldap_config)
    return _cached_ldap_provider


async def get_current_user_from_request(request: Request):
    """Get the current authenticated user from the request cookie.

    Raises HTTPException 401 if not authenticated.
    """
    from app.gateway.auth import decode_token
    from app.gateway.auth.errors import AuthErrorCode, AuthErrorResponse, TokenError, token_error_to_code

    access_token = request.cookies.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=401,
            detail=AuthErrorResponse(code=AuthErrorCode.NOT_AUTHENTICATED, message="Not authenticated").model_dump(),
        )

    payload = decode_token(access_token)
    if isinstance(payload, TokenError):
        raise HTTPException(
            status_code=401,
            detail=AuthErrorResponse(code=token_error_to_code(payload), message=f"Token error: {payload.value}").model_dump(),
        )

    provider = get_local_provider()
    user = await provider.get_user(payload.sub)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail=AuthErrorResponse(code=AuthErrorCode.USER_NOT_FOUND, message="User not found").model_dump(),
        )

    # Soft-deleted accounts are rejected even with an otherwise valid
    # token (soft_delete_user also bumps token_version, this is a
    # belt-and-suspenders check).
    if user.deleted:
        raise HTTPException(
            status_code=401,
            detail=AuthErrorResponse(code=AuthErrorCode.USER_NOT_FOUND, message="User account has been deleted").model_dump(),
        )

    # Token version mismatch → password was changed, token is stale
    if user.token_version != payload.ver:
        raise HTTPException(
            status_code=401,
            detail=AuthErrorResponse(code=AuthErrorCode.TOKEN_INVALID, message="Token revoked (password changed)").model_dump(),
        )

    return user


async def get_optional_user_from_request(request: Request):
    """Get optional authenticated user from request.

    Returns None if not authenticated.
    """
    try:
        return await get_current_user_from_request(request)
    except HTTPException:
        return None


async def get_current_user(request: Request) -> str | None:
    """Extract user_id from request cookie, or None if not authenticated.

    Thin adapter that returns the string id for callers that only need
    identification (e.g., ``feedback.py``). Full-user callers should use
    ``get_current_user_from_request`` or ``get_optional_user_from_request``.
    """
    user = await get_optional_user_from_request(request)
    return str(user.id) if user else None
