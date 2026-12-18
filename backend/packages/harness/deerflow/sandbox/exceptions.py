"""Sandbox-related exceptions with structured error information."""

import errno

# errno values that mean "the sandbox endpoint is unreachable", never a business
# failure of the command itself.
_CONNECTION_ERRNOS = {
    errno.ECONNREFUSED,
    errno.ECONNRESET,
    errno.ECONNABORTED,
    errno.ETIMEDOUT,
    errno.EHOSTUNREACH,
    errno.ENETUNREACH,
    errno.EPIPE,
}

_CONNECTION_ERROR_MARKERS = (
    "connection refused",
    "connection reset",
    "connection aborted",
    "connect error",
    "connecttimeout",
    "connect timeout",
    "max retries exceeded",
    "temporary failure in name resolution",
    "name or service not known",
    "remote end closed connection",
    "server disconnected",
    "all connection attempts failed",
    "errno 111",
    "errno 104",
    "errno 113",
)

# Markers of a failure that happened *after* the request was sent: the sandbox
# may have started (and even finished) the operation, so its effect is unknown.
_OUTCOME_UNKNOWN_MARKERS = (
    "read timed out",
    "write timed out",
    "read timeout",
    "write timeout",
    "timed out",
    "timeout",
)


def is_sandbox_connection_error(exc: BaseException) -> bool:
    """Return whether ``exc`` means the sandbox endpoint itself is unavailable.

    Business failures (non-zero exit code, missing file, ...) are surfaced by the
    sandbox protocol as values, not exceptions. An exception that looks like a
    transport failure therefore always means "the sandbox cannot be reached",
    which callers must report instead of treating it as an empty result.
    """
    if isinstance(exc, SandboxUnavailableError):
        return True

    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx is a runtime dependency
        httpx = None  # type: ignore[assignment]
    if httpx is not None and isinstance(
        exc,
        (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadError,
            httpx.ReadTimeout,
            httpx.WriteError,
            httpx.WriteTimeout,
            httpx.RemoteProtocolError,
            httpx.NetworkError,
        ),
    ):
        return True

    try:
        import requests
    except ImportError:  # pragma: no cover - requests is a runtime dependency
        requests = None  # type: ignore[assignment]
    if requests is not None and isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return True

    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    if isinstance(exc, OSError) and exc.errno in _CONNECTION_ERRNOS:
        return True

    message = str(exc).lower()
    return any(marker in message for marker in _CONNECTION_ERROR_MARKERS)


def is_sandbox_outcome_unknown(exc: BaseException) -> bool:
    """Return whether ``exc`` left the sandbox operation's outcome unknown.

    A read/write timeout means the request may already have reached the sandbox
    and started running: replaying it could execute a command twice or append
    the same content twice. Failures that happen while *establishing* the
    connection (refused, DNS, connect timeout) are provably "never executed"
    and can be retried safely, so they must not be reported as ambiguous.
    """
    if isinstance(exc, SandboxUnavailableError):
        # Already classified by the layer that raised it.
        return bool(exc.details.get("outcome_unknown"))

    message = str(exc).lower()
    if any(marker in message for marker in ("connect timeout", "connecttimeout", "connection refused", "name resolution")):
        return False

    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx is a runtime dependency
        httpx = None  # type: ignore[assignment]
    if httpx is not None:
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return False
        if isinstance(exc, (httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError, httpx.WriteError, httpx.PoolTimeout)):
            return True

    try:
        import requests
    except ImportError:  # pragma: no cover - requests is a runtime dependency
        requests = None  # type: ignore[assignment]
    if requests is not None:
        if isinstance(exc, requests.exceptions.ConnectTimeout):
            return False
        if isinstance(exc, requests.exceptions.Timeout):
            return True

    if isinstance(exc, TimeoutError):
        # A bare timeout carries no information about whether the request was
        # sent, so callers must assume the worst case.
        return True

    return any(marker in message for marker in _OUTCOME_UNKNOWN_MARKERS)


def is_sandbox_retry_safe(exc: BaseException) -> bool:
    """Return whether a failed sandbox call is safe to replay.

    Only failures where the request provably never reached the sandbox qualify;
    anything else may already have applied its effect.
    """
    return is_sandbox_connection_error(exc) and not is_sandbox_outcome_unknown(exc)


class SandboxError(Exception):
    """Base exception for all sandbox-related errors."""

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        if self.details:
            detail_str = ", ".join(f"{k}={v}" for k, v in self.details.items())
            return f"{self.message} ({detail_str})"
        return self.message


class SandboxNotFoundError(SandboxError):
    """Raised when a sandbox cannot be found or is not available."""

    def __init__(self, message: str = "Sandbox not found", sandbox_id: str | None = None):
        details = {"sandbox_id": sandbox_id} if sandbox_id else None
        super().__init__(message, details)
        self.sandbox_id = sandbox_id


class SandboxRuntimeError(SandboxError):
    """Raised when sandbox runtime is not available or misconfigured."""

    pass


class SandboxCommandError(SandboxError):
    """Raised when a command execution fails in the sandbox."""

    def __init__(self, message: str, command: str | None = None, exit_code: int | None = None):
        details = {}
        if command:
            details["command"] = command[:100] + "..." if len(command) > 100 else command
        if exit_code is not None:
            details["exit_code"] = exit_code
        super().__init__(message, details)
        self.command = command
        self.exit_code = exit_code


class SandboxFileError(SandboxError):
    """Raised when a file operation fails in the sandbox."""

    def __init__(self, message: str, path: str | None = None, operation: str | None = None):
        details = {}
        if path:
            details["path"] = path
        if operation:
            details["operation"] = operation
        super().__init__(message, details)
        self.path = path
        self.operation = operation


class SandboxPermissionError(SandboxFileError):
    """Raised when a permission error occurs during file operations."""

    pass


class SandboxFileNotFoundError(SandboxFileError):
    """Raised when a file or directory is not found."""

    pass


class SandboxUnavailableError(SandboxRuntimeError):
    """Raised when the sandbox endpoint cannot be reached.

    This is deliberately distinct from business failures: the tool layer may
    rebuild the sandbox once and retry the operation, while callers must never
    render it as an empty listing or as command output.

    ``details["outcome_unknown"]`` tells the caller whether the failed call may
    already have taken effect: when it is true a blind retry can duplicate a
    command execution or an appended write, so the retry decision belongs to
    the caller. ``details["operation"]`` names the operation that failed.
    """

    def __init__(
        self,
        message: str = "Sandbox is unavailable",
        sandbox_id: str | None = None,
        reason: str | None = None,
        *,
        operation: str | None = None,
        outcome_unknown: bool | None = None,
    ):
        details = {}
        if sandbox_id:
            details["sandbox_id"] = sandbox_id
        if reason:
            details["reason"] = reason
        if operation:
            details["operation"] = operation
        if outcome_unknown is not None:
            details["outcome_unknown"] = outcome_unknown
        super().__init__(message, details)
        self.sandbox_id = sandbox_id
        self.reason = reason
        self.operation = operation
        self.outcome_unknown = outcome_unknown


class SandboxQuotaExceededError(SandboxRuntimeError):
    """Raised when one user already occupies the maximum number of sandboxes."""

    def __init__(self, message: str, user_id: str | None = None, limit: int | None = None):
        details = {}
        if user_id:
            details["user_id"] = user_id
        if limit is not None:
            details["limit"] = limit
        super().__init__(message, details)
        self.user_id = user_id
        self.limit = limit


class SandboxCapacityError(SandboxRuntimeError):
    """Raised when the global sandbox protection line rejects a new sandbox.

    Running sandboxes are never interrupted by this condition; only new
    sandbox creation is rejected until reconciliation frees capacity.
    """

    def __init__(self, message: str, active: int | None = None, limit: int | None = None):
        details = {}
        if active is not None:
            details["active"] = active
        if limit is not None:
            details["limit"] = limit
        super().__init__(message, details)
        self.active = active
        self.limit = limit


class SandboxRestartCircuitOpenError(SandboxUnavailableError):
    """Raised when a sandbox tripped its rebuild circuit breaker.

    The container was destroyed and rebuilds are refused for
    ``cooldown_seconds``; this is a structured, terminal answer instead of an
    endless rebuild storm.
    """

    def __init__(
        self,
        message: str = "Sandbox is cooling down after repeated rebuild failures",
        sandbox_id: str | None = None,
        *,
        failures: int | None = None,
        cooldown_seconds: int | None = None,
    ):
        details = {}
        if failures is not None:
            details["failures"] = failures
        if cooldown_seconds is not None:
            details["cooldown_seconds"] = cooldown_seconds
        super().__init__(message, sandbox_id=sandbox_id, reason="restart_circuit_open")
        self.details.update(details)
        self.failures = failures
        self.cooldown_seconds = cooldown_seconds
