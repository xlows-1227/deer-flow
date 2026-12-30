"""Request IDs and metadata-only auditing for External API traffic."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_API_KEY_RE = re.compile(r"df[ak]_[A-Za-z0-9_-]+")
# Default ceiling for managed routes whose body carries prompt text only.
_MAX_REQUEST_BYTES = 256 * 1024
# Mirror of the fallback in ``agent_public_api._MAX_MESSAGE_BYTES``, used only
# when that module cannot be imported (kept in sync by ``_run_message_byte_cap``
# preferring the live, configuration-derived cap).
_DEFAULT_RUN_MESSAGE_BYTES = 8_000_000
# Run requests may inline image payloads, so their body ceiling follows the
# configured attachment budget. The allowance covers the JSON envelope (message
# parts, metadata) that is not counted as attachment bytes; without it the two
# limits would contradict each other at the boundary.
_RUN_BODY_ENVELOPE_ALLOWANCE = 64 * 1024
_RUN_PATH_RE = re.compile(
    r"^/api/v1/agents/[^/]+/conversations/[^/]+/runs(?:/wait|/stream)?/?$"
)

# Upload routes whose body policy lives inside the route: ``skills.MAX_SKILL_
# ARCHIVE_UPLOAD_BYTES`` and ``files.MAX_UPLOAD_BYTES`` count the bytes while
# streaming them to disk and answer their own 413, while ``uploads.*`` governs
# the per-thread image/file routes. The gateway must not pre-empt them with the
# prompt-only ceiling. Explicit patterns (never an ``endswith("/upload")`` test)
# keep every other route on the default.
#
# Maintenance: a new upload route must be added to this table *and* to the
# parametrized matrix in ``backend/tests/test_external_api_audit.py`` in the
# same change, otherwise it silently inherits the 256 KiB prompt ceiling.
_UPLOAD_ROUTE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^/api/skills/upload/?$"),
    re.compile(r"^/api/skills/custom/[^/]+/upload/?$"),
    re.compile(r"^/api/files/upload/?$"),
    re.compile(r"^/api/threads/[^/]+/uploads/?$"),
    re.compile(r"^/api/v1/agents/[^/]+/conversations/[^/]+/uploads/?$"),
)

# Column widths of ``external_api_audit_logs``. Every value is clamped before it
# reaches the repository: PostgreSQL rejects an over-long varchar and the audit
# writer swallows that error, so one unbounded value would silently drop the
# whole row.
_AUDIT_COLUMN_WIDTHS: dict[str, int] = {
    "request_id": 64,
    "user_id": 36,
    "api_key_id": 32,
    "owner_user_id": 36,
    "agent_id": 64,
    "credential_id": 64,
    "external_actor_hash": 64,
    "source": 16,
    "action": 64,
    "resource_type": 32,
    "resource_id": 64,
    "skill_name": 128,
    "method": 8,
    "path_template": 256,
    "client_ip_hash": 64,
    "user_agent": 256,
}


def _is_upload_path(path: str) -> bool:
    """Upload routes are bounded by their own archive/``uploads.*`` ceiling."""
    return any(pattern.match(path) for pattern in _UPLOAD_ROUTE_PATTERNS)


def _is_run_path(path: str) -> bool:
    return bool(_RUN_PATH_RE.fullmatch(path))


def request_body_limit(path: str) -> int | None:
    """Return the body ceiling for *path*, or ``None`` when uncapped here.

    * upload routes (``_UPLOAD_ROUTE_PATTERNS``) -> ``None``: the archive and
      file handlers count the bytes themselves while streaming to disk
      (``skills.MAX_SKILL_ARCHIVE_UPLOAD_BYTES``, ``files.MAX_UPLOAD_BYTES``,
      ``uploads.max_file_size``), so a 256 KB pre-check would reject every real
      attachment or skill package.
    * run routes -> the per-message byte bound of the public API (+ envelope
      allowance).  That bound *is* ``public_api.total_bytes``: a run request
      may inline several large images (the configured budget allows eight
      ~10 MiB images), so a body of that size is one a legal message can
      produce.  The static constant is only the fallback for when the live
      configuration cannot be resolved.
    * everything else -> the conservative prompt-only default.
    """
    if _is_upload_path(path):
        return None
    if _is_run_path(path):
        return _run_message_byte_cap() + _RUN_BODY_ENVELOPE_ALLOWANCE
    return _MAX_REQUEST_BYTES


def _run_message_byte_cap() -> int:
    """Per-message byte bound enforced by the public run request schema.

    It resolves to ``public_api.total_bytes`` — the same budget the attachment
    validation charges against — so the request body ceiling and the
    attachment budget can never disagree.
    """
    try:
        from app.gateway.routers.agent_public_api import _configured_message_byte_cap

        return int(_configured_message_byte_cap())
    except Exception:  # pragma: no cover - import cycle / partial install
        logger.debug("Falling back to the default run message byte cap", exc_info=True)
        return _DEFAULT_RUN_MESSAGE_BYTES


def resolve_request_id(request: Request) -> str:
    """Accept a bounded caller request id or generate a trusted replacement."""
    supplied = request.headers.get("X-Request-ID", "")
    if _REQUEST_ID_RE.fullmatch(supplied):
        return supplied
    return f"req_{uuid4().hex}"


def _client_ip_hash(request: Request) -> str | None:
    host = request.client.host if request.client is not None else None
    return hashlib.sha256(host.encode()).hexdigest() if host else None


def _safe_user_agent(request: Request) -> str | None:
    value = request.headers.get("user-agent", "")
    return _API_KEY_RE.sub("[redacted-api-key]", value)[:256] or None


def _bounded_audit_payload(values: dict[str, Any]) -> dict[str, Any]:
    """Clamp every audited string to its database column width."""
    bounded: dict[str, Any] = {}
    for key, value in values.items():
        width = _AUDIT_COLUMN_WIDTHS.get(key)
        if width is not None and isinstance(value, str) and len(value) > width:
            value = value[:width]
        bounded[key] = value
    return bounded


def _request_too_large_payload(limit: int, request_id: str | None) -> dict[str, Any]:
    """413 body for both body-ceiling checks.

    ``detail.message`` is what the browser clients read (``frontend/src/core/
    skills/api.ts`` reads ``errorData.detail``), while ``error`` keeps the
    documented External API envelope. Both carry the same content.
    """
    message = f"请求体超过网关限制，上限 {limit} 字节"
    detail: dict[str, Any] = {"code": "request_too_large", "message": message}
    if request_id:
        detail["request_id"] = request_id
    return {"error": dict(detail), "detail": detail}


class _RequestBodyLimitMiddleware:
    """Stop oversized bodies on the ASGI ``receive`` channel.

    ``Content-Length`` is only a hint — a chunked request carries none — so the
    header pre-check in :class:`ExternalAuditMiddleware` alone let a chunked
    body past the ceiling. Counting the bytes as they arrive rejects the request
    as soon as it crosses the limit, before the route body parser buffers the
    rest.

    The ``413`` is written straight from the receive hook rather than raised: an
    exception would have to unwind through the inner ``BaseHTTPMiddleware``
    layers (``AgentAPIAuthMiddleware``), which close their send channel and
    replace it with a bare ``RuntimeError``. After the response is written the
    hook only reports ``http.disconnect``, so the downstream body parser fails
    closed and its own (discarded) response never reaches the caller.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = request_body_limit(scope.get("path", ""))
        if limit is None:
            await self.app(scope, receive, send)
            return

        received = 0
        response_started = False
        rejected = False

        async def reject() -> None:
            nonlocal rejected
            if rejected or response_started:  # a response already went out
                return
            rejected = True
            logger.warning(
                "Rejected oversized %s request body: read %d bytes, limit %d",
                scope.get("path", ""),
                received,
                limit,
            )
            request_id = (scope.get("state") or {}).get("request_id")
            body = _request_too_large_payload(limit, request_id)
            await send(
                {
                    "type": "http.response.start",
                    "status": 413,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send(
                {
                    "type": "http.response.body",
                    "body": json.dumps(body).encode(),
                    "more_body": False,
                }
            )

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message.get("type") != "http.request":
                return message
            received += len(message.get("body") or b"")
            if received > limit:
                await reject()
                return {"type": "http.disconnect"}
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        await self.app(scope, counting_receive, tracking_send)


class ExternalAuditMiddleware(BaseHTTPMiddleware):
    """Attach request metadata and persist sanitized dual-principal audits."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(_RequestBodyLimitMiddleware(app))

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Audit managed external routes without recording request contents."""
        managed_path = request.url.path.startswith("/api/v1/external/") or request.url.path.startswith("/api/v1/api-keys/") or request.url.path.startswith("/api/v1/agents/") or request.url.path.startswith("/api/v1/skills")
        if not managed_path:
            return await call_next(request)

        request_id = resolve_request_id(request)
        request.state.request_id = request_id
        started = time.perf_counter()
        content_length = request.headers.get("content-length")
        body_limit = request_body_limit(request.url.path)
        if (
            body_limit is not None
            and content_length is not None
            and content_length.isdecimal()
            and int(content_length) > body_limit
        ):
            response = JSONResponse(
                status_code=413,
                content=_request_too_large_payload(body_limit, request_id),
            )
        else:
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("Unhandled error while serving managed External API request %s", request_id)
                response = JSONResponse(
                    status_code=500,
                    content={
                        "error": {
                            "code": "internal_error",
                            "message": "An internal error occurred.",
                            "request_id": request_id,
                        }
                    },
                )
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("Cache-Control", "no-store")

        repository = getattr(request.app.state, "external_audit_repo", None)
        if repository is not None:
            try:
                user = getattr(request.state, "user", None)
                route = request.scope.get("route")
                agent_authenticated = getattr(request.state, "auth_method", None) == "agent_api_key"
                agent_targeted = request.url.path.startswith("/api/v1/agents/")
                credential_id = str(getattr(request.state, "agent_key_id", "")) or None if agent_targeted else None
                external_actor_hash = hashlib.sha256(f"agent-key:{credential_id}".encode()).hexdigest() if credential_id is not None else None
                await repository.append(
                    _bounded_audit_payload(
                        {
                            "request_id": request_id,
                            "user_id": (str(user.id) if user is not None and not agent_authenticated else None),
                            "api_key_id": getattr(request.state, "api_key_id", None),
                            "owner_user_id": (str(getattr(request.state, "owner_user_id", "")) or None if agent_targeted else None),
                            "agent_id": (str(getattr(request.state, "agent_id", "")) or None if agent_targeted else None),
                            "credential_id": credential_id,
                            "external_actor_hash": external_actor_hash,
                            "source": "api" if agent_targeted else None,
                            "action": f"{request.method.lower()}:{getattr(route, 'name', 'unknown')}",
                            "resource_type": getattr(request.state, "external_audit_resource_type", None),
                            "resource_id": getattr(request.state, "external_audit_resource_id", None),
                            "skill_name": getattr(request.state, "external_audit_skill_name", None),
                            "method": request.method,
                            "path_template": getattr(route, "path", request.url.path),
                            "status_code": response.status_code,
                            "client_ip_hash": _client_ip_hash(request),
                            "user_agent": _safe_user_agent(request),
                            "duration_ms": max(0, int((time.perf_counter() - started) * 1000)),
                        }
                    )
                )
            except Exception:
                logger.exception("Failed to write External API audit event")
        return response
