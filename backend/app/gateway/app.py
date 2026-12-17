import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from app.gateway.api_key_auth import ExternalAPIAuthMiddleware
from app.gateway.auth_middleware import AuthMiddleware
from app.gateway.config import get_gateway_config
from app.gateway.csrf_middleware import CSRFMiddleware, get_configured_cors_origins
from app.gateway.deps import langgraph_runtime
from app.gateway.effective_config_middleware import EffectiveConfigMiddleware
from app.gateway.external.agent_auth import AgentAPIAuthMiddleware
from app.gateway.external.audit import ExternalAuditMiddleware
from app.gateway.routers import (
    admin_logs,
    admin_users,
    agent_public_api,
    agents,
    api_keys,
    artifacts,
    assistants_compat,
    auth,
    channels,
    connectors,
    external,
    feedback,
    files,
    invite_codes,
    mcp,
    memory,
    models,
    published_agent_channels,
    published_agent_keys,
    published_agents,
    runs,
    scheduler,
    shares,
    skills,
    skills_external,
    suggestions,
    thread_runs,
    threads,
    tools,
    uploads,
    user_models,
    users,
)
from deerflow.config import app_config as deerflow_app_config
from deerflow.config.app_config import apply_logging_level
from deerflow.config.logging_config import apply_formatter_to_uvicorn, configure_root_logging

AppConfig = deerflow_app_config.AppConfig
get_app_config = deerflow_app_config.get_app_config

# Default logging; lifespan overrides from config.yaml log_level.
# Each line starts with an ISO 8601 timestamp (with the real UTC offset) so
# run durations can be read from gateway.log; uvicorn's own handlers are
# stamped too unless they already carry a timestamp.
configure_root_logging(logging.INFO)
apply_formatter_to_uvicorn()

logger = logging.getLogger(__name__)

# Upper bound (seconds) each lifespan shutdown hook is allowed to run.
# Bounds worker exit time so uvicorn's reload supervisor does not keep
# firing signals into a worker that is stuck waiting for shutdown cleanup.
_SHUTDOWN_HOOK_TIMEOUT_SECONDS = 5.0


async def _ensure_admin_user(app: FastAPI) -> None:
    """Startup hook: handle first boot and migrate orphan threads otherwise.

    After admin creation, migrate orphan threads from the LangGraph
    store (metadata.user_id unset) to the admin account. This is the
    "no-auth → with-auth" upgrade path: users who ran DeerFlow without
    authentication have existing LangGraph thread data that needs an
    owner assigned.
        First boot (no admin exists):
            - Does NOT create any user accounts automatically.
            - The operator must visit ``/setup`` to create the first admin.

    Subsequent boots (admin already exists):
      - Runs the one-time "no-auth → with-auth" orphan thread migration for
        existing LangGraph thread metadata that has no user_id.

    No SQL persistence migration is needed: the four user_id columns
    (threads_meta, runs, run_events, feedback) only come into existence
    alongside the auth module via create_all, so freshly created tables
    never contain NULL-owner rows.
    """
    from sqlalchemy import select

    from app.gateway.deps import get_local_provider
    from deerflow.persistence.engine import get_session_factory
    from deerflow.persistence.user.model import UserRow

    try:
        provider = get_local_provider()
    except RuntimeError:
        # Auth persistence may not be initialized in some test/boot paths.
        # Skip admin migration work rather than failing gateway startup.
        logger.warning("Auth persistence not ready; skipping admin bootstrap check")
        return

    sf = get_session_factory()
    if sf is None:
        return

    admin_count = await provider.count_admin_users()

    if admin_count == 0:
        logger.info("=" * 60)
        logger.info("  First boot detected — no admin account exists.")
        logger.info("  Visit /setup to complete admin account creation.")
        logger.info("=" * 60)
        return

    # Admin already exists — run orphan thread migration for any
    # LangGraph thread metadata that pre-dates the auth module.
    async with sf() as session:
        stmt = select(UserRow).where(UserRow.system_role == "admin").limit(1)
        row = (await session.execute(stmt)).scalar_one_or_none()

    if row is None:
        return  # Should not happen (admin_count > 0 above), but be safe.

    admin_id = str(row.id)

    # LangGraph store orphan migration — non-fatal.
    # This covers the "no-auth → with-auth" upgrade path for users
    # whose existing LangGraph thread metadata has no user_id set.
    store = getattr(app.state, "store", None)
    if store is not None:
        try:
            migrated = await _migrate_orphaned_threads(store, admin_id)
            if migrated:
                logger.info("Migrated %d orphan LangGraph thread(s) to admin", migrated)
        except Exception:
            logger.exception("LangGraph thread migration failed (non-fatal)")


async def _iter_store_items(store, namespace, *, page_size: int = 500):
    """Paginated async iterator over a LangGraph store namespace.

    Replaces the old hardcoded ``limit=1000`` call with a cursor-style
    loop so that environments with more than one page of orphans do
    not silently lose data. Terminates when a page is empty OR when a
    short page arrives (indicating the last page).
    """
    offset = 0
    while True:
        batch = await store.asearch(namespace, limit=page_size, offset=offset)
        if not batch:
            return
        for item in batch:
            yield item
        if len(batch) < page_size:
            return
        offset += page_size


async def _migrate_orphaned_threads(store, admin_user_id: str) -> int:
    """Migrate LangGraph store threads with no user_id to the given admin.

    Uses cursor pagination so all orphans are migrated regardless of
    count. Returns the number of rows migrated.
    """
    migrated = 0
    async for item in _iter_store_items(store, ("threads",)):
        metadata = item.value.get("metadata", {})
        if not metadata.get("user_id"):
            metadata["user_id"] = admin_user_id
            item.value["metadata"] = metadata
            await store.aput(("threads",), item.key, item.value)
            migrated += 1
    return migrated


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan handler."""

    # Load config and check necessary environment variables at startup.
    # `startup_config` is a local snapshot used only for one-shot bootstrap
    # work (logging level, langgraph_runtime engines, channels). Request-time
    # config resolution always routes through `get_app_config()` in
    # `app/gateway/deps.py::get_config()` so `config.yaml` edits become
    # visible without a process restart. We deliberately do NOT cache this
    # snapshot on `app.state` to keep that contract enforceable.
    try:
        startup_config = get_app_config()
        apply_logging_level(startup_config.log_level)
        logger.info("Configuration loaded successfully")
    except Exception as e:
        error_msg = f"Failed to load configuration during gateway startup: {e}"
        logger.exception(error_msg)
        raise RuntimeError(error_msg) from e
    config = get_gateway_config()
    logger.info(f"Starting API Gateway on {config.host}:{config.port}")

    # Initialize LangGraph runtime components (StreamBridge, RunManager, checkpointer, store)
    async with langgraph_runtime(app, startup_config):
        logger.info("LangGraph runtime initialised")

        # Check admin bootstrap state and migrate orphan threads after admin exists.
        # Must run AFTER langgraph_runtime so app.state.store is available for thread migration
        await _ensure_admin_user(app)

        try:
            from app.gateway.scheduler import start_scheduler_loop

            start_scheduler_loop(app)
        except Exception:
            logger.exception("Failed to start scheduled task loop")

        try:
            from app.gateway.memory_scheduler import start_memory_rollup_loop

            start_memory_rollup_loop(app)
        except Exception:
            logger.exception("Failed to start daily memory rollup loop")

        try:
            from app.gateway.skill_security_scheduler import start_skill_security_rescan_loop

            start_skill_security_rescan_loop(app)
        except Exception:
            logger.exception("Failed to start skill security rescan loop")

        # Warm caches for the hot path (flash direct model) so the first
        # user request does not pay the cold-start penalty of loading skills
        # and constructing chat model instances.
        try:
            from deerflow.agents.lead_agent.prompt import warm_enabled_skills_cache
            from deerflow.models.factory import get_cached_chat_model

            warm_enabled_skills_cache(timeout_seconds=10)

            # Pre-warm every configured model so the first request hits cache
            # regardless of which model the frontend has selected.
            warmed_models: list[str] = []
            for model_cfg in startup_config.models:
                try:
                    get_cached_chat_model(
                        name=model_cfg.name,
                        thinking_enabled=False,
                        app_config=startup_config,
                    )
                    warmed_models.append(model_cfg.name)
                except Exception:
                    logger.warning(
                        "Failed to warm model %s (non-fatal)",
                        model_cfg.name,
                        exc_info=True,
                    )

            logger.info(
                "Flash direct path warmed (skills + %d model(s): %s)",
                len(warmed_models),
                ", ".join(warmed_models),
            )
        except Exception:
            logger.warning("Flash direct path warm-up failed (non-fatal)", exc_info=True)

        # Start IM channel service if any channels are configured
        channel_service = None
        feishu_supervisor = None
        try:
            from app.channels.service import start_channel_service

            channel_service = await start_channel_service(startup_config)
            logger.info("Channel service started: %s", channel_service.get_status())
        except Exception:
            logger.exception("No IM channels configured or channel service failed to start")

        # DB-backed Feishu bindings share the legacy service bus/dispatcher,
        # but each binding owns an isolated channel instance and lifecycle.
        app.state.agent_channel_secret_store = None
        app.state.feishu_supervisor = None
        app.state.published_channel_runtime = None
        if channel_service is not None and getattr(app.state, "agent_channel_repo", None) is not None:
            try:
                from app.channels.published_runtime import GatewayPublishedRunExecutor, PublishedChannelRuntime

                app.state.published_channel_runtime = PublishedChannelRuntime(
                    mapping_store=app.state.channel_mapping_store,
                    resolver=app.state.published_agent_resolver,
                    quota_ledger=app.state.quota_ledger,
                    executor=GatewayPublishedRunExecutor(app),
                )
                channel_service.configure_published_runtime(app.state.published_channel_runtime)
                logger.info("Published channel execution runtime configured")
            except Exception:
                logger.exception("Published channel execution runtime unavailable")

            try:
                from app.channels.supervisor import FeishuSupervisor
                from deerflow.publishing.secret_store import get_secret_store

                app.state.agent_channel_secret_store = get_secret_store()
                feishu_supervisor = FeishuSupervisor(
                    app.state.agent_channel_repo,
                    app.state.agent_channel_secret_store,
                    channel_service.bus,
                    channel_registry=channel_service,
                    event_deduplicator=app.state.channel_event_repo,
                )
                app.state.feishu_supervisor = feishu_supervisor
                await feishu_supervisor.load_active_bindings()
                logger.info("Published Feishu Supervisor started with %d binding(s)", len(feishu_supervisor.running_binding_ids))
            except Exception as exc:
                # A missing deployment encryption key disables only DB-backed
                # Feishu integrations; legacy config.yaml channels and Agent
                # publication remain available.
                logger.warning("Published Feishu Supervisor unavailable: %s", type(exc).__name__)
                app.state.agent_channel_secret_store = None
                app.state.feishu_supervisor = None

        yield

        if feishu_supervisor is not None:
            try:
                from app.channels.supervisor import RUNTIME_SUPERVISOR_SHUTDOWN_TIMEOUT_SECONDS

                supervisor_shutdown_timeout = RUNTIME_SUPERVISOR_SHUTDOWN_TIMEOUT_SECONDS + _SHUTDOWN_HOOK_TIMEOUT_SECONDS
                await asyncio.wait_for(
                    feishu_supervisor.shutdown(),
                    timeout=supervisor_shutdown_timeout,
                )
            except TimeoutError:
                logger.warning(
                    "Published Feishu Supervisor shutdown exceeded %.1fs",
                    supervisor_shutdown_timeout,
                )
            except Exception:
                logger.exception("Failed to stop Published Feishu Supervisor")

        try:
            from app.channels.feishu import stop_published_attachment_backlog_scanner

            await asyncio.to_thread(stop_published_attachment_backlog_scanner)
        except Exception:
            logger.exception("Failed to stop Published Feishu attachment backlog scanner")

        # Stop channel service on shutdown (bounded to prevent worker hang)
        try:
            from app.channels.service import stop_channel_service

            await asyncio.wait_for(
                stop_channel_service(),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "Channel service shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to stop channel service")

        try:
            from app.gateway.scheduler import stop_scheduler_loop

            await asyncio.wait_for(
                stop_scheduler_loop(app),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "Scheduled task loop shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to stop scheduled task loop")

        try:
            from app.gateway.memory_scheduler import stop_memory_rollup_loop

            await asyncio.wait_for(
                stop_memory_rollup_loop(app),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "Daily memory rollup loop shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to stop daily memory rollup loop")

        try:
            from app.gateway.skill_security_scheduler import stop_skill_security_rescan_loop

            await asyncio.wait_for(
                stop_skill_security_rescan_loop(app),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "Skill security rescan loop shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to stop skill security rescan loop")

        quota_tasks = set(getattr(app.state, "agent_quota_tasks", ()) or ())
        if quota_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*quota_tasks, return_exceptions=True),
                    timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                # Every executing published Run is durably bound to a pending
                # reservation, so startup recovery can safely resume any task
                # that does not finish within the bounded shutdown window.
                logger.warning(
                    "Published-Agent quota settlement drain exceeded %.1fs; deferring to startup recovery.",
                    _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )

    logger.info("Shutting down API Gateway")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application.

    Returns:
        Configured FastAPI application instance.
    """
    config = get_gateway_config()
    docs_url = "/docs" if config.enable_docs else None
    redoc_url = "/redoc" if config.enable_docs else None
    openapi_url = "/openapi.json" if config.enable_docs else None

    app = FastAPI(
        title="DeerFlow API Gateway",
        description="""
## DeerFlow API Gateway

API Gateway for DeerFlow - A LangGraph-based AI agent backend with sandbox execution capabilities.

### Features

- **Models Management**: Query and retrieve available AI models
- **MCP Configuration**: Manage Model Context Protocol (MCP) server configurations
- **Memory Management**: Access and manage global memory data for personalized conversations
- **Skills Management**: Query and manage skills and their enabled status
- **Artifacts**: Access thread artifacts and generated files
- **Health Monitoring**: System health check endpoints

### Architecture

LangGraph-compatible requests are routed through nginx to this gateway.
This gateway provides runtime endpoints for agent runs plus custom endpoints for models, MCP configuration, skills, and artifacts.
        """,
        version="0.1.0",
        lifespan=lifespan,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        openapi_tags=[
            {
                "name": "models",
                "description": "Operations for querying available AI models and their configurations",
            },
            {
                "name": "mcp",
                "description": "Manage Model Context Protocol (MCP) server configurations",
            },
            {
                "name": "tools",
                "description": "Manage built-in tool configurations",
            },
            {
                "name": "memory",
                "description": "Access and manage global memory data for personalized conversations",
            },
            {
                "name": "skills",
                "description": "Manage skills and their configurations",
            },
            {
                "name": "artifacts",
                "description": "Access and download thread artifacts and generated files",
            },
            {
                "name": "files",
                "description": "Manage the current user's document library",
            },
            {
                "name": "uploads",
                "description": "Upload and manage user files for threads",
            },
            {
                "name": "threads",
                "description": "Manage DeerFlow thread-local filesystem data",
            },
            {
                "name": "agents",
                "description": "Create and manage custom agents with per-agent config and prompts",
            },
            {
                "name": "suggestions",
                "description": "Generate follow-up question suggestions for conversations",
            },
            {
                "name": "channels",
                "description": "Manage IM channel integrations (Feishu, Slack, Telegram)",
            },
            {
                "name": "assistants-compat",
                "description": "LangGraph Platform-compatible assistants API (stub)",
            },
            {
                "name": "runs",
                "description": "LangGraph Platform-compatible runs lifecycle (create, stream, cancel)",
            },
            {
                "name": "scheduler",
                "description": "Create, manage, and trigger scheduled agent tasks",
            },
            {
                "name": "health",
                "description": "Health check and system status endpoints",
            },
        ],
    )

    @app.exception_handler(HTTPException)
    async def external_http_exception_handler(request: Request, exc: HTTPException):
        path = request.url.path
        is_external = path.startswith("/api/v1/external/")
        is_skill = path.startswith("/api/v1/skills")
        if not is_external and not is_skill:
            return await http_exception_handler(request, exc)
        request_id = getattr(request.state, "request_id", None)
        if is_skill:
            # Skill external API: keep {"detail": {...}} format, inject request_id
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            content = {"request_id": request_id, "detail": detail}
            return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)
        # External API (agents / api-keys): wrap in {"error": {...}} with request_id
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        raw_error = detail["error"] if isinstance(detail.get("error"), dict) else detail
        code = str(raw_error.get("code") or "external_api_error")
        error = {
            "code": code,
            "message": str(raw_error.get("message") or code.replace("_", " ")),
        }
        safe_details = {key: raw_error[key] for key in ("conversation_id", "run_id") if key in raw_error}
        if safe_details:
            error["details"] = safe_details
        error["request_id"] = request_id
        return JSONResponse(status_code=exc.status_code, content={"error": error}, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def external_validation_exception_handler(request: Request, exc: RequestValidationError):
        path = request.url.path
        is_external = path.startswith("/api/v1/external/")
        is_skill = path.startswith("/api/v1/skills")
        if not is_external and not is_skill:
            return await request_validation_exception_handler(request, exc)
        request_id = getattr(request.state, "request_id", None)
        details = [
            {
                "location": list(error.get("loc") or []),
                "type": error.get("type"),
                "message": error.get("msg"),
            }
            for error in exc.errors()
        ]
        if is_skill:
            content = {
                "request_id": request_id,
                "detail": {
                    "code": "invalid_request",
                    "message": "Request validation failed.",
                    "details": details,
                },
            }
            return JSONResponse(status_code=422, content=content)
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "Request validation failed.",
                    "request_id": request_id,
                    "details": details,
                }
            },
        )

    # Merge per-user custom models into AppConfig after auth context is set.
    app.add_middleware(EffectiveConfigMiddleware)

    # Auth: reject unauthenticated requests to non-public paths (fail-closed safety net)
    app.add_middleware(AuthMiddleware)

    # CSRF: Double Submit Cookie pattern for state-changing requests
    app.add_middleware(CSRFMiddleware)

    # External API Key auth must execute before CSRF and browser-session auth.
    app.add_middleware(ExternalAPIAuthMiddleware)
    app.add_middleware(AgentAPIAuthMiddleware)
    app.add_middleware(ExternalAuditMiddleware)

    # CORS: the unified nginx endpoint is same-origin by default. Split-origin
    # browser clients must opt in with this explicit Gateway allowlist so CORS
    # and CSRF origin checks share the same source of truth.
    cors_origins = sorted(get_configured_cors_origins())
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # Include routers
    # Custom model CRUD must register before /api/models/{model_name}, otherwise
    # "custom" is captured as a model name.
    app.include_router(user_models.router)

    # Models API is mounted at /api/models
    app.include_router(models.router)

    # MCP API is mounted at /api/mcp
    app.include_router(mcp.router)

    # Built-in tool configuration API is mounted at /api/tools
    app.include_router(tools.router)

    # Memory API is mounted at /api/memory
    app.include_router(memory.router)

    # Skills API is mounted at /api/skills
    app.include_router(skills.router)

    # External Skills API is mounted at /api/v1/skills
    app.include_router(skills_external.router)

    # Scheduler API is mounted at /api/scheduler
    app.include_router(scheduler.router)

    # User file library API is mounted at /api/files
    app.include_router(files.router)

    # Artifacts API is mounted at /api/threads/{thread_id}/artifacts
    app.include_router(artifacts.router)

    # Uploads API is mounted at /api/threads/{thread_id}/uploads
    app.include_router(uploads.router)

    # Thread cleanup API is mounted at /api/threads/{thread_id}
    app.include_router(threads.router)

    # Share API is mounted at /api/threads/{thread_id}/share and /api/share/{token}
    app.include_router(shares.router)

    # Agents API is mounted at /api/agents
    app.include_router(agents.router)

    # Suggestions API is mounted at /api/threads/{thread_id}/suggestions
    app.include_router(suggestions.router)

    # Channels API is mounted at /api/channels
    app.include_router(channels.router)

    # Connector Platform API is mounted at /api/connectors and /api/connector-types
    app.include_router(connectors.router)

    # Published-agent control plane (draft CRUD). Mounted at /api/published-agents.
    app.include_router(published_agents.router)
    app.include_router(published_agent_channels.router)
    app.include_router(published_agent_keys.router)
    app.include_router(agent_public_api.router)

    # Assistants compatibility API (LangGraph Platform stub)
    app.include_router(assistants_compat.router)

    # Auth API is mounted at /api/v1/auth
    app.include_router(auth.router)

    # User listing API (share pickers, ownership chips). Mounted at /api/users.
    app.include_router(users.router)

    # Admin user management (list / reset password / soft delete).
    # Mounted at /api/admin/users.
    app.include_router(admin_users.router)
    app.include_router(invite_codes.router)

    # Admin log viewer (tail of gateway.log / frontend.log).
    # Mounted at /api/admin/logs.
    app.include_router(admin_logs.router)

    # Browser-session management API for External API Keys.
    app.include_router(api_keys.router)
    app.include_router(external.router)

    # Feedback API is mounted at /api/threads/{thread_id}/runs/{run_id}/feedback
    app.include_router(feedback.router)

    # Thread Runs API (LangGraph Platform-compatible runs lifecycle)
    app.include_router(thread_runs.router)

    # Stateless Runs API (stream/wait without a pre-existing thread)
    app.include_router(runs.router)

    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        """Health check endpoint.

        Returns:
            Service health status information.
        """
        return {"status": "healthy", "service": "deer-flow-gateway"}

    return app


# Create app instance for uvicorn
app = create_app()
