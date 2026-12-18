"""Bearer authentication for stable published-Agent API routes."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from app.gateway.authz import AuthContext
from deerflow.runtime.user_context import reset_current_user, set_current_user

AGENT_API_PREFIX = "/api/v1/agents/"
_AGENT_PATH_RE = re.compile(r"^/api/v1/agents/([^/]+)(?:/|$)")

# Minimal abuse guard for *unauthenticated* Agent API traffic: a caller that
# keeps presenting a missing or invalid Agent Key is stopped before it can
# flood the audit log or the key store with lookups.
_UNAUTHENTICATED_ATTEMPT_LIMIT = 30
_UNAUTHENTICATED_ATTEMPT_WINDOW_SECONDS = 60.0
_UNAUTHENTICATED_MAX_TRACKED_CLIENTS = 4096

_attempt_lock = threading.Lock()
_attempt_windows: dict[str, tuple[float, int]] = {}


def _unauthenticated_attempt_allowed(client_host: str | None) -> bool:
    """Return False once one client exceeded its failed-attempt budget."""
    key = client_host or "unknown"
    now = time.monotonic()
    with _attempt_lock:
        started, count = _attempt_windows.get(key, (now, 0))
        if now - started >= _UNAUTHENTICATED_ATTEMPT_WINDOW_SECONDS:
            _attempt_windows[key] = (now, 0)
            return True
        return count < _UNAUTHENTICATED_ATTEMPT_LIMIT


def _record_unauthenticated_attempt(client_host: str | None) -> None:
    """Count one rejected authentication attempt for this client."""
    key = client_host or "unknown"
    now = time.monotonic()
    with _attempt_lock:
        if len(_attempt_windows) > _UNAUTHENTICATED_MAX_TRACKED_CLIENTS:
            _attempt_windows.clear()
        started, count = _attempt_windows.get(key, (now, 0))
        if now - started >= _UNAUTHENTICATED_ATTEMPT_WINDOW_SECONDS:
            started, count = now, 0
        _attempt_windows[key] = (started, count + 1)


def _client_host(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


@dataclass(frozen=True)
class PublishedAgentPrincipal:
    """Synthetic owner principal used only for tenant-scoped persistence."""

    id: str


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": {"code": code, "message": message}})


class AgentAPIAuthMiddleware(BaseHTTPMiddleware):
    """Authenticate Agent Keys before CSRF and browser-session auth."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Authenticate Agent API routes and establish trusted request state."""
        match = _AGENT_PATH_RE.match(request.url.path)
        if match is None:
            return await call_next(request)
        requested_agent_id = match.group(1)
        # The route path is a controlled resource identifier, so the Agent id
        # is attached before credential validation: metadata-only failure
        # audits stay visible to the target owner. ``resource_id`` deliberately
        # stays unset — it is caller-derived (URL length is unbounded) and must
        # not be written for an unproven credential.
        request.state.agent_id = requested_agent_id
        request.state.external_audit_resource_type = "agent"

        key_repo = getattr(request.app.state, "agent_api_key_repo", None)
        agent_repo = getattr(request.app.state, "published_agent_repo", None)
        if key_repo is None or agent_repo is None:
            return _error(503, "agent_api_unavailable", "Published Agent API persistence is unavailable.")

        host = _client_host(request)
        if not _unauthenticated_attempt_allowed(host):
            return _error(429, "too_many_requests", "Too many unauthenticated Agent API requests. Retry later.")

        owner_user_id = await agent_repo.get_owner(requested_agent_id)
        if owner_user_id is not None:
            request.state.owner_user_id = str(owner_user_id)

        scheme, _, credential = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not credential:
            _record_unauthenticated_attempt(host)
            return _error(401, "missing_agent_key", "A Bearer Agent Key is required.")
        try:
            key = await key_repo.verify(credential)
        except ValueError:
            key = None
        if key is None:
            _record_unauthenticated_attempt(host)
            return _error(401, "invalid_agent_key", "The Agent Key is invalid or expired.")
        if key["agent_id"] != requested_agent_id:
            _record_unauthenticated_attempt(host)
            return _error(404, "agent_not_found", "Published Agent not found.")
        # Only expose the credential identifier to audit after it is proven to
        # belong to the requested Agent. Otherwise a cross-Agent failure would
        # leak another tenant's stable Key ID into the target owner's console.
        request.state.agent_key_id = key["id"]

        if owner_user_id is None:
            _record_unauthenticated_attempt(host)
            return _error(404, "agent_not_found", "Published Agent not found.")

        # The credential is proven to belong to the requested Agent: the
        # audit-traceable resource id may now be recorded.
        request.state.external_audit_resource_id = requested_agent_id

        await key_repo.touch_last_used(key["id"])
        principal = PublishedAgentPrincipal(id=str(owner_user_id))
        request.state.user = principal
        request.state.auth = AuthContext(user=principal, permissions=[])
        request.state.auth_method = "agent_api_key"
        request.state.agent_key = key
        token = set_current_user(principal)
        try:
            return await call_next(request)
        finally:
            reset_current_user(token)


__all__ = ["AGENT_API_PREFIX", "AgentAPIAuthMiddleware", "PublishedAgentPrincipal"]
