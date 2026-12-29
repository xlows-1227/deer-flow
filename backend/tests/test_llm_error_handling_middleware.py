from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    message_chunk_to_message,
)
from langgraph.errors import GraphBubbleUp

from deerflow.agents.middlewares.empty_assistant_guard import (
    EMPTY_ASSISTANT_TRUNCATED_TEXT,
    EmptyAssistantMessageError,
    EmptyAssistantOutputTruncatedError,
    NoSendableMessagesError,
    ai_message_has_payload,
)
from deerflow.agents.middlewares.llm_error_handling_middleware import (
    LLM_BUSY_ERROR_TEXT,
    LLM_QUOTA_ERROR_TEXT,
    LLMCallFailedError,
    LLMErrorHandlingMiddleware,
    restore_streamed_tool_calls,
)
from deerflow.agents.middlewares.token_usage_middleware import (
    PublishedRunTokenLimitError,
)
from deerflow.config.app_config import AppConfig
from deerflow.config.sandbox_config import SandboxConfig


def _make_app_config() -> AppConfig:
    """Minimal AppConfig for middleware tests; circuit_breaker uses defaults."""
    return AppConfig(sandbox=SandboxConfig(use="test"))


class FakeError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        headers: dict[str, str] | None = None,
        body: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.body = body
        self.response = SimpleNamespace(status_code=status_code, headers=headers or {}) if status_code is not None or headers else None


def _build_middleware(**attrs: int) -> LLMErrorHandlingMiddleware:
    middleware = LLMErrorHandlingMiddleware(app_config=_make_app_config())
    for key, value in attrs.items():
        setattr(middleware, key, value)
    return middleware


def test_async_model_call_retries_busy_provider_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=25, retry_cap_delay_ms=25)
    attempts = 0
    waits: list[float] = []
    events: list[dict] = []

    async def fake_sleep(delay: float) -> None:
        waits.append(delay)

    def fake_writer():
        return events.append

    async def handler(_request) -> AIMessage:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise FakeError("当前服务集群负载较高，请稍后重试，感谢您的耐心等待。 (2064)")
        return AIMessage(content="ok")

    monkeypatch.setattr("asyncio.sleep", fake_sleep)
    monkeypatch.setattr(
        "langgraph.config.get_stream_writer",
        fake_writer,
    )

    result = asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))

    assert isinstance(result, AIMessage)
    assert result.content == "ok"
    assert attempts == 3
    assert waits == [0.025, 0.025]
    assert [event["type"] for event in events] == ["llm_retry", "llm_retry"]


def test_async_model_call_raises_typed_error_for_quota_errors() -> None:
    middleware = _build_middleware(retry_max_attempts=3)

    async def handler(_request) -> AIMessage:
        raise FakeError(
            "insufficient_quota: account balance is empty",
            status_code=429,
            code="insufficient_quota",
        )

    with pytest.raises(LLMCallFailedError) as exc_info:
        asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))

    assert exc_info.value.public_message == LLM_QUOTA_ERROR_TEXT
    assert exc_info.value.reason == "quota"


def test_sync_model_call_uses_retry_after_header(monkeypatch: pytest.MonkeyPatch) -> None:
    middleware = _build_middleware(retry_max_attempts=2, retry_base_delay_ms=10, retry_cap_delay_ms=10)
    waits: list[float] = []
    attempts = 0

    def fake_sleep(delay: float) -> None:
        waits.append(delay)

    def handler(_request) -> AIMessage:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise FakeError(
                "server busy",
                status_code=503,
                headers={"Retry-After": "2"},
            )
        return AIMessage(content="ok")

    monkeypatch.setattr("time.sleep", fake_sleep)

    result = middleware.wrap_model_call(SimpleNamespace(), handler)

    assert isinstance(result, AIMessage)
    assert result.content == "ok"
    assert waits == [2.0]


def test_sync_model_call_propagates_graph_bubble_up() -> None:
    middleware = _build_middleware()

    def handler(_request) -> AIMessage:
        raise GraphBubbleUp()

    with pytest.raises(GraphBubbleUp):
        middleware.wrap_model_call(SimpleNamespace(), handler)


def test_async_model_call_propagates_graph_bubble_up() -> None:
    middleware = _build_middleware()

    async def handler(_request) -> AIMessage:
        raise GraphBubbleUp()

    with pytest.raises(GraphBubbleUp):
        asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))


def test_async_model_call_propagates_published_token_preflight_failure() -> None:
    """Runtime policy failures must fail the Run instead of becoming an answer."""
    middleware = _build_middleware()

    async def handler(_request) -> AIMessage:
        raise PublishedRunTokenLimitError("cannot preflight published model token usage")

    with pytest.raises(PublishedRunTokenLimitError, match="cannot preflight"):
        asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))


def test_circuit_half_open_graph_bubble_up_resets_probe() -> None:
    """Verify that GraphBubbleUp in half_open state resets probe_in_flight."""
    middleware = _build_middleware()

    # Step 1: Manually set state to half_open and check_circuit() to set probe_in_flight=True
    middleware._circuit_state = "half_open"
    middleware._circuit_probe_in_flight = False
    # Call _check_circuit() once to simulate the probe being allowed through
    assert middleware._check_circuit() is False
    assert middleware._circuit_probe_in_flight is True

    # Step 2: Now trigger handler that raises GraphBubbleUp
    def handler(_request) -> AIMessage:
        raise GraphBubbleUp()

    # Mock _check_circuit() to return False (since we already did the probe check)
    import unittest.mock

    with unittest.mock.patch.object(middleware, "_check_circuit", return_value=False):
        with pytest.raises(GraphBubbleUp):
            middleware.wrap_model_call(SimpleNamespace(), handler)

    # Verify probe_in_flight was reset, state should remain half_open
    assert middleware._circuit_probe_in_flight is False
    assert middleware._circuit_state == "half_open"


@pytest.mark.anyio
async def test_async_circuit_half_open_graph_bubble_up_resets_probe() -> None:
    """Verify that GraphBubbleUp in half_open state resets probe_in_flight (async version)."""
    middleware = _build_middleware()

    # Step 1: Manually set state to half_open and check_circuit() to set probe_in_flight=True
    middleware._circuit_state = "half_open"
    middleware._circuit_probe_in_flight = False
    # Call _check_circuit() once to simulate the probe being allowed through
    assert middleware._check_circuit() is False
    assert middleware._circuit_probe_in_flight is True

    # Step 2: Now trigger handler that raises GraphBubbleUp
    async def handler(_request) -> AIMessage:
        raise GraphBubbleUp()

    # Mock _check_circuit() to return False (since we already did the probe check)
    import unittest.mock

    with unittest.mock.patch.object(middleware, "_check_circuit", return_value=False):
        with pytest.raises(GraphBubbleUp):
            await middleware.awrap_model_call(SimpleNamespace(), handler)

    # Verify probe_in_flight was reset, state should remain half_open
    assert middleware._circuit_probe_in_flight is False
    assert middleware._circuit_state == "half_open"


# ---------- Circuit Breaker Tests ----------


def transient_failing_handler(request: Any) -> Any:
    raise FakeError("Server Error", status_code=502)  # Used for transient error


def quota_failing_handler(request: Any) -> Any:
    raise FakeError("Quota exceeded", body={"error": {"code": "insufficient_quota"}})  # Used for quota error


def success_handler(request: Any) -> Any:
    return AIMessage(content="Success")


def mock_classify_retriable(exc: BaseException) -> tuple[bool, str]:
    return True, "transient"


def mock_classify_non_retriable(exc: BaseException) -> tuple[bool, str]:
    return False, "quota"


def test_circuit_breaker_trips_and_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that circuit breaker trips, fast fails, correctly transitions to Half-Open, and recovers or re-opens."""

    # Mock time.sleep to avoid slow tests during retry loops (Speed up from ~4s to 0.1s)
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", lambda d: waits.append(d))

    # Mock time.time to decouple from private implementation details and enable time travel
    current_time = 1000.0
    monkeypatch.setattr("time.time", lambda: current_time)

    middleware = _build_middleware(circuit_failure_threshold=3, circuit_recovery_timeout_sec=10)
    monkeypatch.setattr(middleware, "_classify_error", mock_classify_retriable)

    request: Any = {"messages": []}

    # --- 0. Test initial state & Success ---
    # Success handler does not increase count. If it's already 0, it stays 0.
    middleware.wrap_model_call(request, success_handler)
    assert middleware._circuit_failure_count == 0
    assert middleware._check_circuit() is False

    # --- 1. Trip the circuit ---
    # Fails 3 overall calls. Threshold (3) is reached.
    with pytest.raises(LLMCallFailedError):
        middleware.wrap_model_call(request, transient_failing_handler)
    assert middleware._circuit_failure_count == 1
    with pytest.raises(LLMCallFailedError):
        middleware.wrap_model_call(request, transient_failing_handler)
    assert middleware._circuit_failure_count == 2
    with pytest.raises(LLMCallFailedError):
        middleware.wrap_model_call(request, transient_failing_handler)
    assert middleware._circuit_failure_count == 3
    assert middleware._check_circuit() is True  # Circuit is OPEN

    # --- 2. Fast Fail ---
    # 2nd call: fast fail immediately without calling handler.
    # Count should not increase during OPEN state. The fast-fail must surface as
    # a typed failure so the worker records "failed", not "success".
    with pytest.raises(LLMCallFailedError) as exc_info:
        middleware.wrap_model_call(request, success_handler)
    assert exc_info.value.public_message == middleware._build_circuit_breaker_message()
    assert exc_info.value.reason == "circuit_open"
    assert middleware._circuit_failure_count == 3

    # --- 3. Half-Open -> Fail -> Re-Open ---
    # Time travel 11 seconds (timeout is 10s). Current time becomes 1011.0
    current_time += 11.0

    # Verify that the timeout was set EXACTLY relative to current_time + timeout_sec
    assert middleware._circuit_open_until == current_time - 11.0 + middleware.circuit_recovery_timeout_sec

    # Fails again! The request will go through the 3-attempt retry loop again.
    with pytest.raises(LLMCallFailedError):
        middleware.wrap_model_call(request, transient_failing_handler)
    assert middleware._circuit_failure_count == middleware.circuit_failure_threshold
    assert middleware._circuit_state == "open"  # Re-OPENed

    # --- 4. Half-Open -> Success -> Reset ---
    # Time travel another 11 seconds
    current_time += 11.0

    # Succeeds this time! Should completely reset.
    result = middleware.wrap_model_call(request, success_handler)
    assert result.content == "Success"
    assert middleware._circuit_failure_count == 0  # Fully RESET!
    assert middleware._check_circuit() is False


def test_circuit_breaker_does_not_trip_on_non_retriable_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that circuit breaker ignores business errors like Quota or Auth."""
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", lambda d: waits.append(d))

    middleware = _build_middleware(circuit_failure_threshold=3)
    monkeypatch.setattr(middleware, "_classify_error", mock_classify_non_retriable)

    request: Any = {"messages": []}

    for _ in range(3):
        with pytest.raises(LLMCallFailedError):
            middleware.wrap_model_call(request, quota_failing_handler)

    assert middleware._circuit_failure_count == 0
    assert middleware._check_circuit() is False


# ---------- ReadError / RemoteProtocolError retriable classification ----------


class _ReadError(Exception):
    """Local stand-in for httpx.ReadError — same class name, no httpx dependency."""


class _RemoteProtocolError(Exception):
    """Local stand-in for httpx.RemoteProtocolError — same class name, no httpx dependency."""


_ReadError.__name__ = "ReadError"
_RemoteProtocolError.__name__ = "RemoteProtocolError"


def test_classify_error_read_error_is_retriable() -> None:
    middleware = _build_middleware()
    exc = _ReadError("Connection dropped mid-stream")
    exc.__class__.__name__ = "ReadError"
    retriable, reason = middleware._classify_error(exc)
    assert retriable is True
    assert reason == "transient"


def test_classify_error_remote_protocol_error_is_retriable() -> None:
    middleware = _build_middleware()
    exc = _RemoteProtocolError("Server closed connection unexpectedly")
    exc.__class__.__name__ = "RemoteProtocolError"
    retriable, reason = middleware._classify_error(exc)
    assert retriable is True
    assert reason == "transient"


# ---------- Empty stream (no generations) is retriable ----------


def test_classify_error_empty_stream_is_retriable() -> None:
    middleware = _build_middleware()
    exc = ValueError("No generations found in stream.")
    retriable, reason = middleware._classify_error(exc)
    assert retriable is True
    assert reason == "transient"


def test_classify_error_empty_stream_match_is_case_insensitive() -> None:
    middleware = _build_middleware()
    exc = RuntimeError("Codex API STREAM ENDED WITHOUT response.completed event")
    retriable, reason = middleware._classify_error(exc)
    assert retriable is True
    assert reason == "transient"


def test_classify_error_quota_stays_non_retriable() -> None:
    """Regression: quota must never be retried."""
    middleware = _build_middleware()
    exc = FakeError("insufficient_quota: account balance is empty", status_code=429)
    retriable, reason = middleware._classify_error(exc)
    assert retriable is False
    assert reason == "quota"


def test_classify_error_generic_stays_non_retriable() -> None:
    """Regression: ordinary unknown errors must still not be retried."""
    middleware = _build_middleware()
    exc = ValueError("Unexpected value in response payload")
    retriable, reason = middleware._classify_error(exc)
    assert retriable is False
    assert reason == "generic"


def test_classify_error_existing_transient_branch_unchanged() -> None:
    """Regression: pre-existing transient classifiers keep their behavior."""
    middleware = _build_middleware()
    assert middleware._classify_error(FakeError("Server Error", status_code=503)) == (
        True,
        "transient",
    )
    assert middleware._classify_error(_ReadError("Connection dropped mid-stream")) == (
        True,
        "transient",
    )


def test_sync_empty_stream_triggers_retry_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The empty-stream error goes through retry_max_attempts, not one-shot failure."""
    middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=10, retry_cap_delay_ms=10)
    attempts = 0
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", lambda d: waits.append(d))

    def handler(_request) -> AIMessage:
        nonlocal attempts
        attempts += 1
        raise ValueError("No generations found in stream.")

    with pytest.raises(LLMCallFailedError) as exc_info:
        middleware.wrap_model_call(SimpleNamespace(), handler)

    assert exc_info.value.public_message == LLM_BUSY_ERROR_TEXT
    assert exc_info.value.reason == "transient"
    assert attempts == 4  # initial attempt + 3 retries
    assert len(waits) == 3


def test_sync_read_error_triggers_retry_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=10, retry_cap_delay_ms=10)
    attempts = 0
    waits: list[float] = []
    monkeypatch.setattr("time.sleep", lambda d: waits.append(d))

    def handler(_request) -> AIMessage:
        nonlocal attempts
        attempts += 1
        raise _ReadError("Connection dropped mid-stream")

    with pytest.raises(LLMCallFailedError) as exc_info:
        middleware.wrap_model_call(SimpleNamespace(), handler)

    assert exc_info.value.public_message == LLM_BUSY_ERROR_TEXT
    assert attempts == 4  # initial attempt + 3 retries
    assert len(waits) == 3  # slept between each attempt


@pytest.mark.anyio
async def test_async_read_error_triggers_retry_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=10, retry_cap_delay_ms=10)
    attempts = 0
    waits: list[float] = []

    async def fake_sleep(d: float) -> None:
        waits.append(d)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    async def handler(_request) -> AIMessage:
        nonlocal attempts
        attempts += 1
        raise _ReadError("Connection dropped mid-stream")

    with pytest.raises(LLMCallFailedError) as exc_info:
        await middleware.awrap_model_call(SimpleNamespace(), handler)

    assert exc_info.value.public_message == LLM_BUSY_ERROR_TEXT
    assert attempts == 4  # initial attempt + 3 retries
    assert len(waits) == 3  # slept between each attempt


@pytest.mark.anyio
async def test_circuit_breaker_trips_after_threshold_failures_async(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify async version of circuit breaker correctly handles state transitions."""
    waits: list[float] = []

    async def fake_sleep(d: float) -> None:
        waits.append(d)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    current_time = 1000.0
    monkeypatch.setattr("time.time", lambda: current_time)

    middleware = _build_middleware(circuit_failure_threshold=3, circuit_recovery_timeout_sec=10)
    monkeypatch.setattr(middleware, "_classify_error", mock_classify_retriable)

    async def async_failing_handler(request: Any) -> Any:
        raise FakeError("Server Error", status_code=502)

    request: Any = {"messages": []}

    # --- 1. Trip the circuit ---
    # Fails 3 overall calls. Threshold (3) is reached.
    with pytest.raises(LLMCallFailedError):
        await middleware.awrap_model_call(request, async_failing_handler)
    assert middleware._circuit_failure_count == 1
    with pytest.raises(LLMCallFailedError):
        await middleware.awrap_model_call(request, async_failing_handler)
    assert middleware._circuit_failure_count == 2
    with pytest.raises(LLMCallFailedError):
        await middleware.awrap_model_call(request, async_failing_handler)
    assert middleware._circuit_failure_count == 3
    assert middleware._check_circuit() is True

    # --- 2. Fast Fail ---
    # 2nd call: fast fail immediately without calling handler
    async def async_success_handler(request: Any) -> Any:
        return AIMessage(content="Success")

    with pytest.raises(LLMCallFailedError) as exc_info:
        await middleware.awrap_model_call(request, async_success_handler)
    assert exc_info.value.public_message == middleware._build_circuit_breaker_message()
    assert exc_info.value.reason == "circuit_open"
    assert middleware._circuit_failure_count == 3  # Unchanged

    # --- 3. Half-Open -> Fail -> Re-Open ---
    # Time travel 11 seconds
    current_time += 11.0

    # Verify timeout formula
    assert middleware._circuit_open_until == current_time - 11.0 + middleware.circuit_recovery_timeout_sec

    # Fails again! The request goes through the 3-attempt retry loop.
    with pytest.raises(LLMCallFailedError):
        await middleware.awrap_model_call(request, async_failing_handler)
    assert middleware._circuit_failure_count == middleware.circuit_failure_threshold
    assert middleware._circuit_state == "open"  # Re-OPENed

    # --- 4. Half-Open -> Success -> Reset ---
    # Time travel another 11 seconds
    current_time += 11.0

    result = await middleware.awrap_model_call(request, async_success_handler)
    assert result.content == "Success"
    assert middleware._circuit_failure_count == 0  # RESET
    assert middleware._check_circuit() is False


# ---------------------------------------------------------------------------
# Failure diagnostics (P0): log request shape, never content
# ---------------------------------------------------------------------------


class BadRequestError(Exception):
    def __init__(self, message: str, *, body: dict | None = None, headers: dict | None = None) -> None:
        super().__init__(message)
        self.status_code = 400
        self.body = body
        self.response = SimpleNamespace(status_code=400, headers=headers or {})


def test_summarize_messages_counts_shape_only() -> None:
    from deerflow.agents.middlewares.llm_error_handling_middleware import _summarize_messages

    messages = [
        {"role": "system", "content": "sys"},
        {"role": "human", "content": "hello"},
        AIMessage(content="", tool_calls=[{"name": "bash", "args": {"command": "ls"}, "id": "c1"}]),
        {"role": "tool", "content": "x" * 120},
    ]

    summary = _summarize_messages(messages)

    assert "count=4" in summary
    assert "roles={'system': 1, 'human': 1, 'ai': 1, 'tool': 1}" in summary
    assert "chars=128" in summary  # 3 + 5 + 0 + 120
    assert "tool_call_msgs=1" in summary
    assert "first=system(len=3" in summary
    # previews are capped at 60 chars and no full content is leaked
    assert "x" * 61 not in summary


def test_failure_diagnostics_logged_without_content(caplog: pytest.LogCaptureFixture) -> None:
    middleware = _build_middleware(retry_max_attempts=0)
    secret = "secret-token-value-" + "x" * 80  # longer than the 60-char preview cap
    request = SimpleNamespace(messages=[{"role": "human", "content": secret}])

    def handler(_request):
        raise BadRequestError(
            "Range of input length should be [1, 983616]",
            body={"error": {"code": "invalid_parameter_error", "request_id": "req-abc"}},
        )

    with caplog.at_level("WARNING", logger="deerflow.agents.middlewares.llm_error_handling_middleware"):
        with pytest.raises(LLMCallFailedError):
            middleware.wrap_model_call(request, handler)

    diagnostics = [r.getMessage() for r in caplog.records if "LLM request diagnostics" in r.getMessage()]
    assert diagnostics, "diagnostics line must be emitted at WARNING level"
    line = diagnostics[0]
    assert "count=1" in line
    assert "roles={'human': 1}" in line
    assert "chars=99" in line
    assert "request_id=req-abc" in line
    assert "error_code=invalid_parameter_error" in line
    assert secret not in line  # only a <=60-char preview may appear
    assert "x" * 61 not in line


def test_sync_model_call_rejects_empty_assistant_message() -> None:
    """An empty response must fail the run instead of being persisted."""
    middleware = _build_middleware()

    def handler(_request) -> AIMessage:
        return AIMessage(content="")

    with pytest.raises(EmptyAssistantMessageError):
        middleware.wrap_model_call(SimpleNamespace(), handler)


def test_async_model_call_rejects_whitespace_only_assistant_message() -> None:
    middleware = _build_middleware()

    async def handler(_request) -> AIMessage:
        return AIMessage(content="  \n\t ")

    with pytest.raises(EmptyAssistantMessageError):
        asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))


def test_sync_model_call_keeps_tool_only_assistant_message() -> None:
    """Tool-only messages (empty content + tool_calls) are legitimate."""
    middleware = _build_middleware()
    tool_only = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "read_file",
                "args": {"path": "/mnt/user-data/a.txt"},
                "id": "call-1",
                "type": "tool_call",
            }
        ],
    )

    def handler(_request) -> AIMessage:
        return tool_only

    assert middleware.wrap_model_call(SimpleNamespace(), handler) is tool_only


def test_sync_model_call_rejects_empty_message_inside_model_response() -> None:
    middleware = _build_middleware()
    response = SimpleNamespace(result=[AIMessage(content="")])

    def handler(_request):
        return response

    with pytest.raises(EmptyAssistantMessageError):
        middleware.wrap_model_call(SimpleNamespace(), handler)


class _RequestStub:
    """Minimal ModelRequest stand-in: state is never touched, only the request."""

    def __init__(self, messages: list[Any], model: Any = None) -> None:
        self.messages = messages
        self.model = model
        self.runtime = SimpleNamespace(context={"thread_id": "thread-1"})

    def override(self, **kwargs: Any) -> _RequestStub:
        return _RequestStub(kwargs["messages"], self.model)


def test_model_call_drops_empty_assistant_message_from_request() -> None:
    middleware = _build_middleware()
    sent: list[Any] = []

    def handler(request) -> AIMessage:
        sent.extend(request.messages)
        return AIMessage(content="ok")

    history = [HumanMessage(content="你好"), AIMessage(content="")]
    result = middleware.wrap_model_call(_RequestStub(history), handler)

    assert result.content == "ok"
    assert [m.type for m in sent] == ["human"]
    # The caller's list is untouched: state/checkpoint keeps the message.
    assert [m.type for m in history] == ["human", "ai"]


def test_model_call_keeps_tool_only_message_in_request() -> None:
    middleware = _build_middleware()
    sent: list[Any] = []

    def handler(request) -> AIMessage:
        sent.extend(request.messages)
        return AIMessage(content="ok")

    tool_only = AIMessage(
        content="",
        tool_calls=[
            {"name": "read_file", "args": {"path": "/a"}, "id": "call-1", "type": "tool_call"}
        ],
    )
    middleware.wrap_model_call(_RequestStub([HumanMessage(content="你好"), tool_only]), handler)

    assert [m.type for m in sent] == ["human", "ai"]


def test_model_call_with_only_system_messages_raises() -> None:
    middleware = _build_middleware()

    def handler(_request) -> AIMessage:
        return AIMessage(content="ok")

    with pytest.raises(NoSendableMessagesError):
        middleware.wrap_model_call(_RequestStub([SystemMessage(content="sys")]), handler)


def test_sync_empty_response_retried_once_then_succeeds() -> None:
    """One in-place retry may recover a provider that ended without content."""
    middleware = _build_middleware()
    calls = 0

    def handler(_request) -> AIMessage:
        nonlocal calls
        calls += 1
        return AIMessage(content="") if calls == 1 else AIMessage(content="ok")

    result = middleware.wrap_model_call(SimpleNamespace(), handler)

    assert result.content == "ok"
    assert calls == 2


def test_async_empty_response_retried_once_then_succeeds() -> None:
    middleware = _build_middleware()
    calls = 0

    async def handler(_request) -> AIMessage:
        nonlocal calls
        calls += 1
        return AIMessage(content="  ") if calls == 1 else AIMessage(content="ok")

    result = asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))

    assert result.content == "ok"
    assert calls == 2


def test_sync_empty_response_after_retry_raises() -> None:
    """Two empty answers in a row still fail; only one extra call is spent."""
    middleware = _build_middleware()
    calls = 0

    def handler(_request) -> AIMessage:
        nonlocal calls
        calls += 1
        return AIMessage(content="")

    with pytest.raises(EmptyAssistantMessageError):
        middleware.wrap_model_call(SimpleNamespace(), handler)

    assert calls == 2


def test_async_empty_response_after_retry_raises() -> None:
    middleware = _build_middleware()
    calls = 0

    async def handler(_request) -> AIMessage:
        nonlocal calls
        calls += 1
        return AIMessage(content="")

    with pytest.raises(EmptyAssistantMessageError):
        asyncio.run(middleware.awrap_model_call(SimpleNamespace(), handler))

    assert calls == 2


def _request_with_cap(value: int = 8192):
    return SimpleNamespace(
        model_settings={"max_tokens": value},
        model=SimpleNamespace(max_tokens=value),
    )


def test_truncated_response_escalates_and_succeeds() -> None:
    middleware = _build_middleware()
    caps: list[int] = []
    truncated = AIMessage(content="", response_metadata={"finish_reason": "length"})

    def handler(request) -> AIMessage:
        caps.append(request.model_settings["max_tokens"])
        if len(caps) == 1:
            return truncated
        return AIMessage(content="ok")

    result = middleware.wrap_model_call(_request_with_cap(), handler)

    assert result.content == "ok"
    assert caps == [8192, 16384]


def test_async_truncated_response_escalates_and_succeeds() -> None:
    middleware = _build_middleware()
    caps: list[int] = []
    truncated = AIMessage(content="", response_metadata={"finish_reason": "length"})

    async def handler(request) -> AIMessage:
        caps.append(request.model_settings["max_tokens"])
        if len(caps) == 1:
            return truncated
        return AIMessage(content="ok")

    result = asyncio.run(middleware.awrap_model_call(_request_with_cap(), handler))

    assert result.content == "ok"
    assert caps == [8192, 16384]


def test_truncated_after_escalation_fails() -> None:
    middleware = _build_middleware()
    caps: list[int] = []
    truncated = AIMessage(content="", response_metadata={"finish_reason": "length"})

    def handler(request) -> AIMessage:
        caps.append(request.model_settings["max_tokens"])
        return truncated

    with pytest.raises(EmptyAssistantOutputTruncatedError):
        middleware.wrap_model_call(_request_with_cap(), handler)

    assert caps == [8192, 16384]


def test_anthropic_max_tokens_stop_reason_is_treated_as_truncation() -> None:
    middleware = _build_middleware()
    caps: list[int] = []
    truncated = AIMessage(content="", response_metadata={"stop_reason": "max_tokens"})

    def handler(request) -> AIMessage:
        caps.append(request.model_settings["max_tokens"])
        return truncated

    with pytest.raises(EmptyAssistantOutputTruncatedError):
        middleware.wrap_model_call(_request_with_cap(), handler)

    assert caps == [8192, 16384]


def test_escalated_cap_rejected_400_fails_without_retry(caplog) -> None:
    middleware = _build_middleware()
    caps: list[int] = []
    truncated = AIMessage(content="", response_metadata={"finish_reason": "length"})

    class _Rejected(Exception):
        status_code = 400

        def __str__(self) -> str:
            return "max_tokens 16384 exceeds the model limit"

    def handler(request) -> AIMessage:
        caps.append(request.model_settings["max_tokens"])
        if len(caps) == 1:
            return truncated
        raise _Rejected()

    with caplog.at_level("WARNING"):
        with pytest.raises(EmptyAssistantOutputTruncatedError):
            middleware.wrap_model_call(_request_with_cap(), handler)

    assert caps == [8192, 16384]
    assert "Escalated max_tokens=16384" in caplog.text
    assert "exceeds the model limit" in caplog.text


def test_escalation_respects_published_remaining_budget() -> None:
    from langchain.agents.middleware.types import ModelRequest
    from langchain.chat_models import BaseChatModel
    from langchain_core.messages import HumanMessage

    from deerflow.agents.middlewares.token_usage_middleware import TokenUsageMiddleware

    class _BudgetModel(BaseChatModel):
        max_tokens: int = 8192

        @property
        def _llm_type(self) -> str:
            return "budget"

        def _generate(self, *args, **kwargs):
            raise NotImplementedError

        async def _agenerate(self, *args, **kwargs):
            raise NotImplementedError

        def get_num_tokens_from_messages(self, messages) -> int:
            return 0

    token_middleware = TokenUsageMiddleware(max_tokens_per_run=12000)
    error_middleware = _build_middleware()
    caps: list[int] = []
    truncated = AIMessage(content="", response_metadata={"finish_reason": "length"})

    def final_handler(request) -> AIMessage:
        caps.append(request.model_settings["max_tokens"])
        if len(caps) == 1:
            return truncated
        return AIMessage(content="ok")

    request = ModelRequest(
        model=_BudgetModel(),
        messages=[HumanMessage(content="hi")],
        model_settings={},
    )

    error_middleware.wrap_model_call(
        request,
        lambda req: token_middleware.wrap_model_call(req, final_handler),
    )

    # 12000 remaining budget is smaller than the doubled 16384, so the retry
    # must be sent with the remaining budget rather than the raw doubled value.
    assert caps == [8192, 12000]


def test_truncated_message_is_publicly_whitelisted() -> None:
    from app.gateway.external.agent_serialization import _PUBLIC_RUN_ERROR_ALLOWLIST

    assert EMPTY_ASSISTANT_TRUNCATED_TEXT in _PUBLIC_RUN_ERROR_ALLOWLIST


def test_failed_run_public_payload_keeps_answer_null() -> None:
    """The synthetic error turn must never be exposed as the public answer."""
    from app.gateway.external.agent_serialization import serialize_agent_run

    row = SimpleNamespace(
        status="error",
        error=EMPTY_ASSISTANT_TRUNCATED_TEXT,
        last_ai_message=EMPTY_ASSISTANT_TRUNCATED_TEXT,
        run_id="run-1",
        created_at=None,
        updated_at=None,
    )

    payload = serialize_agent_run(row, conversation_id="conv-1")

    assert payload["status"] == "failed"
    assert payload["answer"] is None
    assert payload["error"] == EMPTY_ASSISTANT_TRUNCATED_TEXT


def test_reasoning_only_response_is_not_a_payload() -> None:
    """Reasoning-only output must not be persisted as an assistant turn."""
    middleware = _build_middleware()
    calls = 0
    reasoning_only = AIMessage(
        content="",
        additional_kwargs={"reasoning_content": "internal chain of thought"},
        response_metadata={"finish_reason": "stop"},
    )

    def handler(_request) -> AIMessage:
        nonlocal calls
        calls += 1
        return reasoning_only

    with pytest.raises(EmptyAssistantMessageError):
        middleware.wrap_model_call(SimpleNamespace(), handler)

    assert calls == 2
    assert ai_message_has_payload(reasoning_only) is False


def test_empty_response_diagnostics_log_shape_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The empty-response warning carries metadata and lengths, never text."""
    middleware = _build_middleware()
    secret = "user-secret-thoughts"
    empty = AIMessage(
        content="",
        additional_kwargs={"reasoning_content": secret},
        response_metadata={
            "finish_reason": "length",
            "token_usage": {
                "prompt_tokens": 11,
                "completion_tokens": 0,
                "total_tokens": 11,
            },
        },
    )

    def handler(_request) -> AIMessage:
        return empty

    with caplog.at_level("WARNING"):
        with pytest.raises(EmptyAssistantOutputTruncatedError):
            middleware.wrap_model_call(SimpleNamespace(), handler)

    lines = [r.getMessage() for r in caplog.records if "Empty assistant response" in r.getMessage()]
    assert len(lines) == 1
    assert "empty_attempt=1" in lines[0]
    assert "finish_reason=length" in lines[0]
    assert "input_tokens=11" in lines[0]
    assert "output_tokens=0" in lines[0]
    assert "content_len=0" in lines[0]
    assert f"reasoning_len={len(secret)}" in lines[0]
    assert secret not in caplog.text


def _model_stub(llm_type: str) -> SimpleNamespace:
    return SimpleNamespace(_llm_type=llm_type)


def test_filter_request_messages_drops_stream_event_blocks_for_anthropic(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The leaked streaming delta is removed from the request, not the checkpoint."""
    thinking = {"type": "thinking", "thinking": "reason", "signature": "sig"}
    text = {"type": "text", "text": "hello"}
    delta = {"type": "input_json_delta", "index": 1, "partial_json": '{"cmd":"ls"}'}
    tool_use = {"type": "tool_use", "id": "toolu_1", "name": "bash", "input": {"cmd": "ls"}}
    ai = AIMessage(content=[thinking, text, delta, tool_use])
    original_content = list(ai.content)
    request = _RequestStub(
        [HumanMessage(content="go"), ai],
        model=_model_stub("anthropic-chat"),
    )

    with caplog.at_level("WARNING"):
        filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered is not request
    assert filtered.messages[1].content == [thinking, text, tool_use]
    # checkpoint (the original message) is untouched
    assert ai.content == original_content
    assert len(ai.content) == 4
    # log carries counts/types/index but never block bodies
    assert "types={'input_json_delta': 1}" in caplog.text
    assert "message_indices=[1]" in caplog.text
    assert "total_messages=2" in caplog.text
    assert "partial_json" not in caplog.text


def test_filter_request_messages_keeps_all_allowed_blocks() -> None:
    blocks = [
        {"type": "text", "text": "t"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "x"}},
        {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "d"}},
        {"type": "tool_use", "id": "toolu_1", "name": "bash", "input": {"cmd": "ls"}},
        {
            "type": "tool_result",
            "tool_use_id": "toolu_1",
            "content": "ok",
            "is_error": False,
        },
        {"type": "thinking", "thinking": "t", "signature": "s"},
        {"type": "redacted_thinking", "data": "opaque"},
    ]
    ai = AIMessage(content=blocks)
    human = HumanMessage(content="plain text stays a string")
    request = _RequestStub([human, ai], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered is request
    assert filtered.messages[1].content == blocks
    assert filtered.messages[0].content == "plain text stays a string"


def test_filter_request_messages_keeps_image_url_for_anthropic() -> None:
    """LangChain's image_url block is requestable for Anthropic (translated to image)."""
    data_uri = {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}
    human = HumanMessage(content=[{"type": "text", "text": "what is this?"}, data_uri])
    request = _RequestStub([human], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[0].content == [{"type": "text", "text": "what is this?"}, data_uri]


def test_filter_request_messages_fails_when_current_turn_image_is_dropped() -> None:
    """A dropped current-turn image must fail the run, never look like success."""
    unresolved = {"type": "file_path", "path": "/mnt/user-data/uploads/pic.png"}
    human = HumanMessage(content=[{"type": "text", "text": "describe"}, unresolved])
    request = _RequestStub([human], model=_model_stub("anthropic-chat"))

    with pytest.raises(LLMCallFailedError) as exc_info:
        LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert exc_info.value.reason == "image_block_dropped"
    assert "图片" in exc_info.value.public_message


def test_filter_request_messages_keeps_historical_file_path_without_failing() -> None:
    """Older turns keep file_path references; only the current turn is fatal."""
    historical = HumanMessage(content=[{"type": "file_path", "path": "uploads/old.png"}])
    ai = AIMessage(content="described")
    current = HumanMessage(content=[{"type": "text", "text": "next question"}])
    request = _RequestStub([historical, ai, current], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[0].content == []
    assert filtered.messages[2] is current


def test_filter_request_messages_replaces_historical_file_path_for_non_anthropic() -> None:
    """OpenAI-compatible endpoints answer 400 to a replayed ``file_path`` block."""
    historical = HumanMessage(content=[{"type": "file_path", "path": "/mnt/user-data/uploads/pic.png"}])
    ai = AIMessage(content="described")
    current = HumanMessage(content=[{"type": "text", "text": "tell me more"}])
    request = _RequestStub([historical, ai, current], model=_model_stub("openai-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    sent = filtered.messages[0].content
    assert [part["type"] for part in sent] == ["text"]
    assert "pic.png" in sent[0]["text"]
    assert "/mnt/user-data/uploads/pic.png" in sent[0]["text"]
    assert "view_image" in sent[0]["text"]
    # checkpoint untouched, current turn untouched
    assert historical.content == [{"type": "file_path", "path": "/mnt/user-data/uploads/pic.png"}]
    assert filtered.messages[2] is current


def test_filter_request_messages_keeps_non_image_file_path_for_non_anthropic() -> None:
    historical = HumanMessage(content=[{"type": "file_path", "path": "/mnt/user-data/uploads/report.txt"}])
    current = HumanMessage(content="next")
    request = _RequestStub([historical, current], model=_model_stub("openai-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered is request


def test_filter_request_messages_fails_when_current_turn_file_path_is_unrequestable() -> None:
    """A current-turn image reference is never silently dropped on any protocol."""
    unresolved = {"type": "file_path", "path": "/mnt/user-data/uploads/pic.png"}
    historical = HumanMessage(content=[{"type": "file_path", "path": "/mnt/user-data/uploads/old.png"}])
    current = HumanMessage(content=[{"type": "text", "text": "describe"}, unresolved])
    request = _RequestStub([historical, AIMessage(content="ok"), current], model=_model_stub("openai-chat"))

    with pytest.raises(LLMCallFailedError) as exc_info:
        LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert exc_info.value.reason == "image_block_dropped"


def test_filter_request_messages_drops_stream_events_for_non_anthropic_only() -> None:
    """Other providers keep their own blocks (e.g. image_url); only stream events go."""
    text = {"type": "text", "text": "hi"}
    image_url = {"type": "image_url", "image_url": {"url": "http://example.test/x.png"}}
    delta = {"type": "text_delta", "text": "leak"}
    ai = AIMessage(content=[text, image_url, delta])
    request = _RequestStub([ai], model=_model_stub("openai-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[0].content == [text, image_url]


def test_worker_maps_typed_llm_failure_to_public_message() -> None:
    from deerflow.agents.middlewares.llm_error_handling_middleware import (
        LLM_GENERIC_ERROR_TEXT,
    )
    from deerflow.runtime.runs.worker import _friendly_error_message

    exc = LLMCallFailedError(LLM_GENERIC_ERROR_TEXT, reason="generic")

    assert _friendly_error_message(exc) == LLM_GENERIC_ERROR_TEXT


def test_worker_maps_forced_skill_rejection_to_actionable_message() -> None:
    """A7: paths bypassing the Gateway 422 (scheduled/IM/resume) get a usable hint.

    ``_forced_skill_rejection_message`` now distinguishes the four runtime
    rejection reasons (agent whitelist / another owner / disabled / unknown),
    so the assertion pins the reason-specific sentence instead of the single
    generic one that used to cover all of them.
    """
    from deerflow.runtime.runs.worker import _friendly_error_message

    message = _friendly_error_message(
        ValueError("Forced skill 'allot-agent-data-analysis' is not enabled. Enable it on the Skills page, then retry.")
    )

    assert "所选技能已被停用" in message
    assert "Forced skill" not in message

    assert "所选技能不存在" in _friendly_error_message(
        ValueError("Forced skill 'other-skill' is not available: it was not found.")
    )


# ---------------------------------------------------------------------------
# 流式 tool_use：partial_json 拼装 + 展示标记回灌
# ---------------------------------------------------------------------------


def test_streaming_partial_args_merge_into_tool_calls() -> None:
    """分片到达的参数能拼成一个完整 tool_call（标准流式聚合路径）。"""
    chunks = [
        AIMessageChunk(
            content=[],
            tool_call_chunks=[
                {"name": "query_database", "args": "", "id": "toolu_1", "index": 0, "type": "tool_call_chunk"}
            ],
        ),
        AIMessageChunk(
            content=[{"type": "input_json_delta", "index": 0, "partial_json": '{"sql": '}],
            tool_call_chunks=[{"name": None, "args": '{"sql": ', "id": None, "index": 0, "type": "tool_call_chunk"}],
        ),
        AIMessageChunk(
            content=[{"type": "input_json_delta", "index": 0, "partial_json": '"SELECT 1"}'}],
            tool_call_chunks=[{"name": None, "args": '"SELECT 1"}', "id": None, "index": 0, "type": "tool_call_chunk"}],
        ),
    ]
    accumulated = chunks[0]
    for chunk in chunks[1:]:
        accumulated = accumulated + chunk

    message = message_chunk_to_message(accumulated)

    assert message.tool_calls == [
        {
            "name": "query_database",
            "args": {"sql": "SELECT 1"},
            "id": "toolu_1",
            "type": "tool_call",
        }
    ]


def test_restore_streamed_tool_calls_from_merged_partial_json() -> None:
    """聚合后的 tool_use 块保留 id/name/partial_json，但 tool_calls 为空时可重建。"""
    message = AIMessage(
        content=[
            {"type": "thinking", "thinking": "reason", "signature": "sig", "index": 0},
            {
                "type": "tool_use",
                "id": "toolu_abc",
                "name": "query_database",
                "input": {},
                "index": 1,
                "partial_json": '{"sql": "SELECT 1", "connector": "mysql"}',
            },
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert restored.tool_calls == [
        {
            "name": "query_database",
            "args": {"sql": "SELECT 1", "connector": "mysql"},
            "id": "toolu_abc",
            "type": "tool_call",
        }
    ]


def test_restore_streamed_tool_calls_from_delta_blocks() -> None:
    """参数以独立 input_json_delta 块存在时，按 index 拼接并解析。"""
    message = AIMessage(
        content=[
            {"type": "tool_use", "id": "toolu_x", "name": "query_database", "input": {}, "index": 2},
            {"type": "input_json_delta", "index": 2, "partial_json": '{"sql": '},
            {"type": "input_json_delta", "index": 2, "partial_json": '"SELECT 2"}'},
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert restored.tool_calls == [
        {
            "name": "query_database",
            "args": {"sql": "SELECT 2"},
            "id": "toolu_x",
            "type": "tool_call",
        }
    ]


def test_restore_streamed_tool_calls_does_not_duplicate_existing() -> None:
    """已有同名同 id 的真实 tool_calls 时不得重复添加。"""
    message = AIMessage(
        content=[
            {
                "type": "tool_use",
                "id": "toolu_keep",
                "name": "query_database",
                "input": {},
                "index": 0,
                "partial_json": '{"sql": "SELECT 1"}',
            }
        ],
        tool_calls=[
            {"name": "query_database", "args": {"sql": "SELECT 1"}, "id": "toolu_keep", "type": "tool_call"}
        ],
    )

    restored = restore_streamed_tool_calls(message)

    assert len(restored.tool_calls) == 1


def test_restore_streamed_tool_calls_from_delta_blocks_and_marker_names() -> None:
    """网关连 tool_use 起始块都没发：从标记文本取名字、从 delta 取参数。"""
    message = AIMessage(
        content=[
            {"type": "thinking", "thinking": "r", "signature": "s", "index": 0},
            {"type": "text", "text": "[工具调用: query_database]"},
            {"type": "input_json_delta", "index": 1, "partial_json": '{"sql": "SELECT 1"}'},
            {"type": "text", "text": "[工具调用: list_connectors]"},
            {"type": "input_json_delta", "index": 2, "partial_json": "{}"},
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert [c["name"] for c in restored.tool_calls] == ["query_database", "list_connectors"]
    assert restored.tool_calls[0]["args"] == {"sql": "SELECT 1"}
    assert restored.tool_calls[1]["args"] == {}


def test_restore_streamed_tool_calls_pairs_names_by_position_not_by_index() -> None:
    """网关乱序发事件时，名字必须跟着它在流中的位置走，而不是按 index 排序硬凑。"""
    message = AIMessage(
        content=[
            {"type": "text", "text": "[工具调用: alpha]"},
            {"type": "input_json_delta", "index": 2, "partial_json": '{"x": 2}'},
            {"type": "text", "text": "[工具调用: beta]"},
            {"type": "input_json_delta", "index": 1, "partial_json": '{"x": 1}'},
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert [(c["name"], c["args"]) for c in restored.tool_calls] == [
        ("alpha", {"x": 2}),
        ("beta", {"x": 1}),
    ]


def test_restore_streamed_tool_calls_keeps_repeated_tool_names() -> None:
    """同一个工具被调用两次时，两次都要重建出来。"""
    message = AIMessage(
        content=[
            {"type": "text", "text": "[工具调用: query_database]"},
            {"type": "input_json_delta", "index": 1, "partial_json": '{"sql": "SELECT 1"}'},
            {"type": "text", "text": "[工具调用: query_database]"},
            {"type": "input_json_delta", "index": 2, "partial_json": '{"sql": "SELECT 2"}'},
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert [(c["name"], c["args"]) for c in restored.tool_calls] == [
        ("query_database", {"sql": "SELECT 1"}),
        ("query_database", {"sql": "SELECT 2"}),
    ]


def test_restore_streamed_tool_calls_skips_arguments_without_a_marker() -> None:
    """没有对应标记的参数宁可丢弃，也不能安到别的工具上。"""
    message = AIMessage(
        content=[
            {"type": "text", "text": "[工具调用: alpha]"},
            {"type": "input_json_delta", "index": 1, "partial_json": '{"x": 1}'},
            {"type": "input_json_delta", "index": 2, "partial_json": '{"x": 2}'},
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert [(c["name"], c["args"]) for c in restored.tool_calls] == [("alpha", {"x": 1})]


def test_restore_streamed_tool_calls_ignores_marker_without_args() -> None:
    """只有标记文本、没有可解析参数时不臆造工具调用。"""
    message = AIMessage(
        content=[
            {"type": "text", "text": "我来查一下"},
            {"type": "text", "text": "[工具调用: query_database]"},
        ],
        tool_calls=[],
    )

    restored = restore_streamed_tool_calls(message)

    assert restored.tool_calls == []


def test_filter_request_messages_strips_display_tool_markers() -> None:
    """请求副本里剥离 [工具调用: …] 标记，checkpoint 原文保持不变。"""
    marker = "[工具调用: query_database]"
    ai = AIMessage(content=f"我来查一下\n{marker}", tool_calls=[
        {"name": "query_database", "args": {"sql": "SELECT 1"}, "id": "toolu_1", "type": "tool_call"}
    ])
    original = ai.content
    request = _RequestStub([HumanMessage(content="go"), ai], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[1].content == "我来查一下"
    assert ai.content == original  # checkpoint/原文未被修改


def test_filter_request_messages_strips_markers_from_tool_and_human_messages() -> None:
    """工具结果与人类消息里的标记同样会被剥离，否则会重新喂回模型。"""
    tool_message = ToolMessage(content="rows: 1\n[工具调用: query_database]", tool_call_id="toolu_1")
    human_message = HumanMessage(content="[工具调用: query_database] 请继续")
    request = _RequestStub([human_message, tool_message], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[0].content == "请继续"
    assert filtered.messages[1].content == "rows: 1"


def test_filter_request_messages_keeps_a_tool_message_that_only_carries_a_marker() -> None:
    """只有标记的工具消息保持原样：剥空后的空轮次比留着标记更糟。"""
    tool_message = ToolMessage(content="[工具调用: query_database]", tool_call_id="toolu_1")
    request = _RequestStub([HumanMessage(content="go"), tool_message], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[1].content == "[工具调用: query_database]"


def test_filter_request_messages_strips_marker_text_blocks_from_list_content() -> None:
    """列表内容里的纯标记文本块被移除，其它块（tool_use/thinking）保留。"""
    thinking = {"type": "thinking", "thinking": "reason", "signature": "sig", "index": 0}
    marker_block = {"type": "text", "text": "[工具调用: query_database]"}
    tool_use = {"type": "tool_use", "id": "toolu_1", "name": "query_database", "input": {"sql": "SELECT 1"}, "index": 1}
    ai = AIMessage(content=[thinking, marker_block, tool_use], tool_calls=[
        {"name": "query_database", "args": {"sql": "SELECT 1"}, "id": "toolu_1", "type": "tool_call"}
    ])
    request = _RequestStub([HumanMessage(content="go"), ai], model=_model_stub("anthropic-chat"))

    filtered = LLMErrorHandlingMiddleware._filter_request_messages(request)

    assert filtered.messages[1].content == [thinking, tool_use]


def test_ensure_response_has_payload_strips_imitated_markers_before_persist() -> None:
    """模型模仿吐出的 [工具调用: …] 不允许随响应落盘（tool_calls 才是徽标来源）。"""
    thinking = {"type": "thinking", "thinking": "plan", "signature": "", "index": 0}
    marker_block = {"type": "text", "text": "[工具调用: ls]"}
    delta = {"type": "input_json_delta", "partial_json": '{"path": "."}', "index": 1}
    ai = AIMessage(
        content=[thinking, marker_block, delta],
        tool_calls=[
            {"name": "ls", "args": {"path": "."}, "id": "toolu_1", "type": "tool_call"}
        ],
    )

    response = LLMErrorHandlingMiddleware._ensure_response_has_payload(ai)

    assert response.content == [thinking, delta]
    assert response.tool_calls and response.tool_calls[0]["name"] == "ls"
    assert ai.content == [thinking, marker_block, delta]  # 入参对象不被就地修改


def test_ensure_response_has_payload_rejects_marker_only_text_without_tool_calls() -> None:
    """A response that carries nothing but a marker is an empty turn."""
    ai = AIMessage(content="[工具调用: query_database]")

    with pytest.raises(EmptyAssistantMessageError):
        LLMErrorHandlingMiddleware._ensure_response_has_payload(ai)


def test_ensure_response_has_payload_strips_markers_from_a_text_response() -> None:
    """Markers are a display artefact: they must not reach the stored history."""
    ai = AIMessage(content="[工具调用: query_database]\n今天的数据如下")

    response = LLMErrorHandlingMiddleware._ensure_response_has_payload(ai)

    assert response.content == "今天的数据如下"
    assert ai.content == "[工具调用: query_database]\n今天的数据如下"


def test_restored_tool_call_ids_differ_between_messages() -> None:
    """A reconstructed id must not repeat across the turns of a conversation."""
    def _message(name: str) -> AIMessage:
        return AIMessage(
            content=[
                {"type": "text", "text": f"[工具调用: {name}]"},
                {"type": "input_json_delta", "partial_json": '{"path": "."}', "index": 0},
            ]
        )

    first = restore_streamed_tool_calls(_message("alpha"))
    second = restore_streamed_tool_calls(_message("beta"))

    assert first.tool_calls and second.tool_calls
    assert first.tool_calls[0]["id"] != second.tool_calls[0]["id"]
    assert first.tool_calls[0]["id"].startswith("toolu_restored_")
