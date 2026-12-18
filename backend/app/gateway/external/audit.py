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
# Mirror of ``agent_public_api._MAX_MESSAGE_BYTES`` used only when that module
# cannot be imported (kept in sync by ``_run_message_byte_cap`` preferring the
# live constant).
_DEFAULT_RUN_MESSAGE_BYTES = 4_000_000
# Run requests may inline image payloads, so their body ceiling is the *smaller*
# of the attachment budget and the per-message schema bound. The allowance
# covers the JSON envelope (message parts, metadata) that is not counted as
# attachment bytes; without it the two limits would contradict each other at
# the boundary.
_RUN_BODY_ENVELOPE_ALLOWANCE = 64 * 1024
_RUN_PATH_RE = re.compile(
    r"^/api/v1/agents/[^/]+/conversations/[^/]+/runs(?:/wait|/stream)?/?$"
)
_UPLOAD_PATH_SUFFIX = "/uploads"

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
    """Multipart upload routes are bounded by ``uploads.*``, not by this cap."""
    return path.rstrip("/").endswith(_UPLOAD_PATH_SUFFIX)


def _is_run_path(path: str) -> bool:
    return bool(_RUN_PATH_RE.fullmatch(path))


def _public_api_total_bytes() -> int | None:
    """Return ``public_api.total_bytes`` from the live config, if available."""
    try:
        from deerflow.config import get_app_config

        budget = getattr(get_app_config(), "public_api", None)
        total = int(getattr(budget, "total_bytes", 0))
    except Exception:  # configuration problems must not break auditing
        logger.warning("Could not resolve public_api.total_bytes for request size limit", exc_info=True)
        return None
    return total if total > 0 else None


def request_body_limit(path: str) -> int | None:
    """Return the body ceiling for *path*, or ``None`` when uncapped here.

    * ``/uploads`` -> ``None``: multipart uploads are governed by
      ``uploads.max_file_size`` / ``uploads.max_total_size`` inside the route,
      so a 256 KB pre-check would reject every real image.
    * run routes -> ``min(public_api.total_bytes, per-message schema bound)``
      (+ envelope allowance) so the request-level ceiling and the attachment
      budget cannot disagree. The attachment budget alone is not a body
      ceiling: a generous budget (e.g. 120 MB) would admit a body no legal
      message can ever produce.
    * everything else -> the conservative prompt-only default.
    """
    if _is_upload_path(path):
        return None
    if _is_run_path(path):
        total = _public_api_total_bytes()
        message_cap = _run_message_byte_cap()
        if total is not None:
            message_cap = min(total, message_cap)
        return message_cap + _RUN_BODY_ENVELOPE_ALLOWANCE
    return _MAX_REQUEST_BYTES


def _run_message_byte_cap() -> int:
    """Per-message byte bound enforced by the public run request schema."""
    try:
        from app.gateway.routers.agent_public_api import _MAX_MESSAGE_BYTES

        return int(_MAX_MESSAGE_BYTES)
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
            body = {
                "error": {
                    "code": "request_too_large",
                    "message": f"Request body exceeds the {limit} byte limit.",
                    **({"request_id": request_id} if request_id else {}),
                }
            }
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
                content={
                    "error": {
                        "code": "request_too_large",
                        "message": f"Request body exceeds the {body_limit} byte limit.",
                        "request_id": request_id,
                    }
                },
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
