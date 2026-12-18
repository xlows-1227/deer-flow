"""LLM error handling middleware with retry/backoff and user-facing fallbacks."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, override

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import (
    ModelCallResult,
    ModelRequest,
    ModelResponse,
)
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import GraphBubbleUp

from deerflow.agents.middlewares.empty_assistant_guard import (
    EmptyAssistantMessageError,
    EmptyAssistantOutputTruncatedError,
    NoSendableMessagesError,
    ai_message_has_payload,
    drop_unactionable_assistant_messages,
    has_sendable_messages,
)
from deerflow.agents.middlewares.token_usage_middleware import (
    PublishedRunTokenLimitError,
)
from deerflow.config.app_config import AppConfig
from deerflow.config.paths import VIEWABLE_IMAGE_EXTENSIONS

logger = logging.getLogger(__name__)

# NOTE: 403 is intentionally excluded — it is ambiguous between auth failures
# (invalid key, forbidden) and concurrency limits (Kimi "concurrent request
# limit").  Concurrency-related 403s are retried via _BUSY_PATTERNS below;
# auth-related 403s fall through to _AUTH_PATTERNS and are not retried.
_RETRIABLE_STATUS_CODES = {408, 409, 425, 429, 500, 502, 503, 504}
# Providers report an exhausted output budget as "length" (OpenAI-compatible)
# or "max_tokens" (Anthropic). Retrying such a response cannot help.
_TRUNCATION_FINISH_REASONS = frozenset({"length", "max_tokens"})
_BUSY_PATTERNS = (
    "server busy",
    "temporarily unavailable",
    "try again later",
    "please retry",
    "please try again",
    "overloaded",
    "high demand",
    "rate limit",
    "concurrent",
    "access_terminated",
    "负载较高",
    "服务繁忙",
    "稍后重试",
    "请稍后重试",
)
# A provider can terminate a stream without ever emitting a chunk.
# langchain_core raises ``ValueError("No generations found in stream.")``
# from ``generate_from_stream``; the Codex provider raises its own variant.
# Retrying is worthwhile — the next call often produces a normal stream.
_EMPTY_STREAM_PATTERNS = (
    "no generations found in stream",
    "stream ended without",
)
_QUOTA_PATTERNS = (
    "insufficient_quota",
    "quota",
    "billing",
    "credit",
    "payment",
    "余额不足",
    "超出限额",
    "额度不足",
    "欠费",
)
_AUTH_PATTERNS = (
    "authentication",
    "unauthorized",
    "invalid api key",
    "invalid_api_key",
    "permission",
    "forbidden",
    "access denied",
    "无权",
    "未授权",
)

# Anthropic Messages API 请求侧允许的 content block 类型。白名单之外的类型
# （典型是 input_json_delta / text_delta 这类流式事件）不允许回传到 provider。
#
# ``image_url`` 是 LangChain 的跨协议图片块：``ChatAnthropic._get_request_payload()``
# 会把它正确翻译成 ``{"type": "image", "source": {"type": "base64", ...}}``，
# 因此这里必须放行，否则本轮图片会在请求侧被静默丢弃。
_ALLOWED_ANTHROPIC_CONTENT_BLOCK_TYPES = frozenset(
    {
        "text",
        "image",
        "image_url",
        "document",
        "tool_use",
        "tool_result",
        "thinking",
        "redacted_thinking",
    }
)
# 图像类内容块一旦被丢弃，模型就没有收到用户发的图。这种情况不允许静默降级
# （否则会出现 HTTP 200 + “没看到图” 的假成功），必须让本次 run 失败。
_IMAGE_CONTENT_BLOCK_TYPES = frozenset({"image", "image_url", "file_path"})
# 流式响应事件块在任何 provider 的请求体里都非法，无条件丢弃。
_STREAM_EVENT_CONTENT_BLOCK_TYPES = frozenset(
    {
        "input_json_delta",
        "text_delta",
        "thinking_delta",
        "signature_delta",
        "citations_delta",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_start",
        "message_delta",
        "message_stop",
        "ping",
    }
)


# 面向用户的失败文案。抛出 LLMCallFailedError 时，worker 会把 run 置为
# failed 并展示这里的文案；外部 API 白名单也依赖这些常量放行。
LLM_QUOTA_ERROR_TEXT = "当前模型账户额度不足，请联系管理员充值后重试。"
LLM_AUTH_ERROR_TEXT = "当前模型账户认证失败，请检查 API Key 是否正确。"
LLM_BUSY_ERROR_TEXT = "服务暂时繁忙，请稍后重试。"
LLM_GENERIC_ERROR_TEXT = "抱歉，服务暂时不可用，请稍后重试。"
LLM_CIRCUIT_BREAKER_TEXT = "服务连续失败过多，熔断器已触发，请稍后再试。"
LLM_IMAGE_BLOCK_DROPPED_TEXT = (
    "本次请求中的图片没有真正发送给模型（图片内容块被协议层丢弃），"
    "为避免返回未看到图片的错误结果，本次运行已终止。请重试；若持续出现请联系管理员。"
)
LLM_PUBLIC_ERROR_TEXTS = frozenset(
    {
        LLM_QUOTA_ERROR_TEXT,
        LLM_AUTH_ERROR_TEXT,
        LLM_BUSY_ERROR_TEXT,
        LLM_GENERIC_ERROR_TEXT,
        LLM_CIRCUIT_BREAKER_TEXT,
        LLM_IMAGE_BLOCK_DROPPED_TEXT,
    }
)


class LLMCallFailedError(RuntimeError):
    """LLM 调用在重试耗尽后仍然失败。

    抛出而不是返回 AIMessage，让 worker 的异常分支把 run 置为 failed，
    避免把失败伪装成一次“成功完成”的回复。
    """

    def __init__(self, public_message: str, *, reason: str | None = None) -> None:
        super().__init__(public_message)
        self.public_message = public_message
        self.reason = reason


class LLMErrorHandlingMiddleware(AgentMiddleware[AgentState]):
    """Retry transient LLM errors and surface graceful assistant messages."""

    retry_max_attempts: int = 3
    retry_base_delay_ms: int = 1000
    retry_cap_delay_ms: int = 8000

    def __init__(self, *, app_config: AppConfig, **kwargs: Any) -> None:
        super().__init__(**kwargs)

        self.circuit_failure_threshold = app_config.circuit_breaker.failure_threshold
        self.circuit_recovery_timeout_sec = app_config.circuit_breaker.recovery_timeout_sec
        self._max_output_tokens = int(
            getattr(getattr(app_config, "model_defaults", None), "max_output_tokens", 32768)
        )

        # Circuit Breaker state
        self._circuit_lock = threading.Lock()
        self._circuit_failure_count = 0
        self._circuit_open_until = 0.0
        self._circuit_state = "closed"
        self._circuit_probe_in_flight = False

    def _check_circuit(self) -> bool:
        """Returns True if circuit is OPEN (fast fail), False otherwise."""
        with self._circuit_lock:
            now = time.time()

            if self._circuit_state == "open":
                if now < self._circuit_open_until:
                    return True
                self._circuit_state = "half_open"
                self._circuit_probe_in_flight = False

            if self._circuit_state == "half_open":
                if self._circuit_probe_in_flight:
                    return True
                self._circuit_probe_in_flight = True
                return False

            return False

    def _record_success(self) -> None:
        with self._circuit_lock:
            if self._circuit_state != "closed" or self._circuit_failure_count > 0:
                logger.info("Circuit breaker reset (Closed). LLM service recovered.")
            self._circuit_failure_count = 0
            self._circuit_open_until = 0.0
            self._circuit_state = "closed"
            self._circuit_probe_in_flight = False

    def _record_failure(self) -> None:
        with self._circuit_lock:
            if self._circuit_state == "half_open":
                self._circuit_open_until = time.time() + self.circuit_recovery_timeout_sec
                self._circuit_state = "open"
                self._circuit_probe_in_flight = False
                logger.error(
                    "Circuit breaker probe failed (Open). Will probe again after %ds.",
                    self.circuit_recovery_timeout_sec,
                )
                return

            self._circuit_failure_count += 1
            if self._circuit_failure_count >= self.circuit_failure_threshold:
                self._circuit_open_until = time.time() + self.circuit_recovery_timeout_sec
                if self._circuit_state != "open":
                    self._circuit_state = "open"
                    self._circuit_probe_in_flight = False
                    logger.error(
                        "Circuit breaker tripped (Open). Threshold reached (%d). Will probe after %ds.",
                        self.circuit_failure_threshold,
                        self.circuit_recovery_timeout_sec,
                    )

    def _classify_error(self, exc: BaseException) -> tuple[bool, str]:
        detail = _extract_error_detail(exc)
        lowered = detail.lower()
        error_code = _extract_error_code(exc)
        status_code = _extract_status_code(exc)
        exc_name = exc.__class__.__name__.lower()

        if _matches_any(lowered, _QUOTA_PATTERNS) or _matches_any(str(error_code).lower(), _QUOTA_PATTERNS):
            return False, "quota"

        # Kimi (Moonshot) concurrency limit: returns 403 with
        # error.message containing "concurrent request limit" wrapped in
        # PermissionDeniedError / APIError. The str(exc) may be the JSON
        # body or just the class name, so we also inspect status_code +
        # exception class name as a fallback to catch this reliably.
        #
        # Priority: check busy BEFORE auth because Kimi's 403 for concurrency
        # is a PermissionDeniedError (contains "permission" in class name)
        # which would otherwise be misclassified as "auth".
        if _matches_any(lowered, _BUSY_PATTERNS):
            return True, "busy"
        if status_code == 403 and ("concurrent" in lowered or "concurrent" in exc_name):
            return True, "busy"
        # Kimi SDK sometimes wraps 403 as PermissionDeniedError with the
        # actual JSON body in an `error` attribute — check that too.
        if status_code == 403 and "permissiondenied" in exc_name:
            # Extract nested error message if available
            nested_msg = _extract_nested_error_message(exc)
            if nested_msg and "concurrent" in nested_msg.lower():
                return True, "busy"
        if _matches_any(lowered, _AUTH_PATTERNS):
            return False, "auth"

        # Empty stream (provider closed without emitting a chunk): transient.
        if _matches_any(lowered, _EMPTY_STREAM_PATTERNS):
            return True, "transient"

        if exc_name in {
            "apitimeouterror",
            "apiconnectionerror",
            "internalservererror",
            "readerror",  # httpx.ReadError: connection dropped mid-stream
            "remoteprotocolerror",  # httpx: server closed connection unexpectedly
        }:
            return True, "transient"
        if status_code in _RETRIABLE_STATUS_CODES:
            return True, "transient"

        return False, "generic"

    def _build_retry_delay_ms(self, attempt: int, exc: BaseException) -> int:
        retry_after = _extract_retry_after_ms(exc)
        if retry_after is not None:
            return retry_after
        backoff = self.retry_base_delay_ms * (2 ** max(0, attempt - 1))
        return min(backoff, self.retry_cap_delay_ms)

    def _build_retry_message(self, attempt: int, wait_ms: int, reason: str) -> str:
        seconds = max(1, round(wait_ms / 1000))
        reason_text = "服务繁忙" if reason == "busy" else "服务暂时不可用"
        return f"LLM 请求第 {attempt}/{self.retry_max_attempts} 次重试：{reason_text}。{seconds} 秒后重试。"

    def _build_circuit_breaker_message(self) -> str:
        return LLM_CIRCUIT_BREAKER_TEXT

    def _build_user_message(self, exc: BaseException, reason: str) -> str:
        if reason == "quota":
            return LLM_QUOTA_ERROR_TEXT
        if reason == "auth":
            return LLM_AUTH_ERROR_TEXT
        if reason in {"busy", "transient"}:
            return LLM_BUSY_ERROR_TEXT
        return LLM_GENERIC_ERROR_TEXT

    def _log_failure_diagnostics(self, request: ModelRequest, exc: BaseException) -> None:
        """Log the *shape* of the failing request (never its content).

        When a provider answers with a bare range error such as
        ``Range of input length should be [1, 983616]`` this is the only way to
        tell "the prompt was empty" apart from "the prompt was too large".
        """
        try:
            shape = _summarize_messages(getattr(request, "messages", None))
        except Exception:  # diagnostics must never mask the original error
            logger.debug("Failed to summarize request messages", exc_info=True)
            shape = "unavailable"
        logger.warning(
            "LLM request diagnostics: %s request_id=%s error_code=%s",
            shape,
            _extract_request_id(exc) or "-",
            _extract_error_code(exc) or "-",
        )

    def _emit_retry_event(self, attempt: int, wait_ms: int, reason: str) -> None:
        try:
            from langgraph.config import get_stream_writer

            writer = get_stream_writer()
            if writer is None:
                logger.debug(
                    "No stream writer available — llm_retry event (attempt %d) skipped",
                    attempt,
                )
                return
            writer(
                {
                    "type": "llm_retry",
                    "attempt": attempt,
                    "max_attempts": self.retry_max_attempts,
                    "wait_ms": wait_ms,
                    "reason": reason,
                    "message": self._build_retry_message(attempt, wait_ms, reason),
                }
            )
        except Exception:
            logger.debug("Failed to emit llm_retry event", exc_info=True)

    @staticmethod
    def _request_targets_anthropic(request: ModelRequest) -> bool:
        """Best-effort detection of an Anthropic-backed chat model."""
        model = getattr(request, "model", None)
        for candidate in (model, getattr(model, "bound", None), getattr(model, "first", None)):
            if candidate is None:
                continue
            llm_type = str(getattr(candidate, "_llm_type", "") or "")
            module = type(candidate).__module__ or ""
            if "anthropic" in llm_type or "langchain_anthropic" in module:
                return True
        return False

    @staticmethod
    def _current_turn_index(messages: Any) -> int | None:
        """Return the index of the human message that belongs to the current turn.

        Mirrors ``FilePathImageMiddleware`` / ``VisionCapabilityMiddleware``:
        the last ``HumanMessage`` that is not the injected dynamic-context
        reminder.  Historical turns legitimately keep ``file_path`` references
        (they are re-read on demand via ``view_image``), so only blocks dropped
        from *this* turn mean the user's fresh image never reached the model.
        """
        for index in range(len(messages) - 1, -1, -1):
            candidate = messages[index]
            if not isinstance(candidate, HumanMessage):
                continue
            kwargs = getattr(candidate, "additional_kwargs", None) or {}
            if kwargs.get("dynamic_context_reminder"):
                continue
            return index
        return None

    @staticmethod
    def _drop_unrequestable_content_blocks(
        messages: Any,
        *,
        anthropic: bool,
        current_turn_index: int | None = None,
    ) -> tuple[list[Any], Counter[str], list[int], Counter[str]]:
        """Drop content blocks that must never be replayed in a request.

        Streaming events (``input_json_delta`` and friends) are always invalid.
        For Anthropic models every block outside the request-side whitelist is
        dropped as well.  Messages are copied, so the caller's list — and the
        checkpoint it came from — is never mutated.

        Returns the cleaned messages plus three diagnostics: per-type drop
        counts, the affected message indices, and — separately — the image
        blocks dropped from the *current turn*, which callers must treat as a
        hard failure instead of a silent downgrade.
        """
        dropped: Counter[str] = Counter()
        dropped_indices: list[int] = []
        dropped_current_turn_images: Counter[str] = Counter()
        cleaned: list[Any] = []
        for index, message in enumerate(messages):
            content = getattr(message, "content", None)
            if not isinstance(content, list):
                cleaned.append(message)
                continue
            kept: list[Any] = []
            for block in content:
                block_type = block.get("type") if isinstance(block, dict) else None
                unrequestable = isinstance(block_type, str) and (
                    block_type in _STREAM_EVENT_CONTENT_BLOCK_TYPES
                    or (
                        anthropic
                        and block_type not in _ALLOWED_ANTHROPIC_CONTENT_BLOCK_TYPES
                    )
                )
                if unrequestable:
                    dropped[block_type] += 1
                    if index == current_turn_index and _is_image_block(block, block_type):
                        dropped_current_turn_images[block_type] += 1
                    if not dropped_indices or dropped_indices[-1] != index:
                        dropped_indices.append(index)
                    continue
                kept.append(block)
            if len(kept) == len(content):
                cleaned.append(message)
                continue
            copy = getattr(message, "model_copy", None)
            cleaned.append(copy(update={"content": kept}) if callable(copy) else message)
        return cleaned, dropped, dropped_indices, dropped_current_turn_images

    @staticmethod
    def _filter_request_messages(request: ModelRequest) -> ModelRequest:
        """Sanitize the *outgoing request only*, never the checkpoint.

        Two request-side repairs happen here:

        1. content blocks that cannot appear in a request body are removed
           (streaming events such as ``input_json_delta``; for Anthropic, any
           type outside its request whitelist);
        2. empty assistant turns are skipped.

        The stored history keeps everything, which is what lets an already
        poisoned thread send again without deleting any message.

        Dropping an *image* block from the current turn is never silent. When the
        model is known to lack vision the block is replaced with the same
        readable capability notice ``VisionCapabilityMiddleware`` emits, so both
        protocols answer identically instead of failing the run; for a model
        that should have seen the image the run fails, because a 200 response
        from a model that never saw the attachment is worse than an explicit
        error.
        """
        messages = getattr(request, "messages", None)
        if not isinstance(messages, (list, tuple)) or not messages:
            return request
        runtime = getattr(request, "runtime", None)
        context = getattr(runtime, "context", None)
        thread_id = None
        if hasattr(context, "get"):
            thread_id = context.get("thread_id")
        anthropic = LLMErrorHandlingMiddleware._request_targets_anthropic(request)
        current_turn_index = LLMErrorHandlingMiddleware._current_turn_index(messages)
        cleaned, dropped, dropped_indices, dropped_turn_images = (
            LLMErrorHandlingMiddleware._drop_unrequestable_content_blocks(
                messages,
                anthropic=anthropic,
                current_turn_index=current_turn_index,
            )
        )
        if dropped:
            # Never log block bodies: they may contain user data.
            logger.warning(
                "Dropped %d non-request content block(s) from outgoing LLM request "
                "(request-only, checkpoint unchanged): types=%s message_indices=%s "
                "total_messages=%d anthropic=%s",
                sum(dropped.values()),
                dict(sorted(dropped.items())),
                dropped_indices,
                len(messages),
                anthropic,
            )
        if dropped_turn_images:
            notice = _vision_notice(
                context if hasattr(context, "get") else None,
                image_parts=sum(dropped_turn_images.values()),
            )
            if notice is not None:
                # A model without vision must produce the same readable answer
                # on every protocol: replace the undeliverable image with the
                # in-band capability notice instead of failing the run, so
                # Anthropic and OpenAI-compatible requests behave identically.
                logger.warning(
                    "Image content block(s) from the current turn cannot be sent by "
                    "this protocol (types=%s anthropic=%s) and the model has no vision "
                    "support; replaced with an explicit capability notice.",
                    dict(sorted(dropped_turn_images.items())),
                    anthropic,
                )
                cleaned = _append_vision_notice(cleaned, index=current_turn_index, text=notice)
            else:
                logger.error(
                    "Image content block(s) from the current turn would not reach the model "
                    "(types=%s anthropic=%s); failing the run instead of sending a "
                    "request the model cannot see the image in.",
                    dict(sorted(dropped_turn_images.items())),
                    anthropic,
                )
                raise LLMCallFailedError(
                    LLM_IMAGE_BLOCK_DROPPED_TEXT, reason="image_block_dropped"
                )
        filtered = drop_unactionable_assistant_messages(
            cleaned,
            thread_id=str(thread_id) if thread_id else None,
            origin="agent_graph",
        )
        if not has_sendable_messages(filtered):
            raise NoSendableMessagesError(
                "no sendable messages after dropping empty assistant turns"
            )
        if len(filtered) == len(messages) and all(
            kept is original for kept, original in zip(filtered, messages)
        ):
            return request
        return request.override(messages=filtered)

    @staticmethod
    def _ensure_response_has_payload(response: ModelCallResult) -> None:
        """Refuse to hand an empty assistant message back to the graph.

        ``AIMessage`` responses and the messages inside ``ModelResponse`` all
        flow into the ``messages`` channel.  Persisting one with neither text
        nor tool calls makes every later request fail with a provider 400
        ("role 'assistant' must not be empty"), so the run must fail before
        that write happens.
        """
        if isinstance(response, AIMessage):
            messages: list[Any] = [response]
        else:
            result = getattr(response, "result", None)
            messages = result if isinstance(result, list) else []
        for message in messages:
            if isinstance(message, AIMessage) and not ai_message_has_payload(message):
                raise EmptyAssistantMessageError(
                    "empty assistant response (no text and no tool calls)"
                )

    @staticmethod
    def _response_finish_reason(response: ModelCallResult) -> str | None:
        """Return the provider finish reason for the response, if reported."""
        if isinstance(response, AIMessage):
            messages: list[Any] = [response]
        else:
            result = getattr(response, "result", None)
            messages = result if isinstance(result, list) else []
        for message in messages:
            if not isinstance(message, AIMessage):
                continue
            metadata = getattr(message, "response_metadata", None) or {}
            if not isinstance(metadata, dict):
                continue
            reason = metadata.get("finish_reason") or metadata.get("stop_reason")
            if reason:
                return str(reason).lower()
        return None

    @staticmethod
    def _log_empty_response_diagnostics(
        response: ModelCallResult,
        empty_attempt: int,
    ) -> None:
        """Log the *shape* of an empty response, never its text.

        A thinking model can finish with reasoning only; recording token
        counts and content/reasoning lengths is enough to tell "truly empty"
        apart from "reasoning-only" without persisting or logging user data.
        """
        if isinstance(response, AIMessage):
            messages: list[Any] = [response]
        else:
            result = getattr(response, "result", None)
            messages = result if isinstance(result, list) else []
        for message in messages:
            if not isinstance(message, AIMessage):
                continue
            metadata = getattr(message, "response_metadata", None) or {}
            if not isinstance(metadata, dict):
                metadata = {}
            usage = metadata.get("token_usage") or metadata.get("usage")
            if not isinstance(usage, dict):
                usage = getattr(message, "usage_metadata", None)
            if not isinstance(usage, dict):
                usage = {}
            content = getattr(message, "content", None)
            if isinstance(content, str):
                content_len = len(content)
            elif isinstance(content, list):
                content_len = sum(
                    len(part.get("text") or "")
                    if isinstance(part, dict)
                    else len(part)
                    if isinstance(part, str)
                    else 0
                    for part in content
                )
            else:
                content_len = 0
            reasoning = (getattr(message, "additional_kwargs", None) or {}).get(
                "reasoning_content"
            )
            reasoning_len = len(reasoning) if isinstance(reasoning, str) else 0
            logger.warning(
                "Empty assistant response (empty_attempt=%d): finish_reason=%s "
                "input_tokens=%s output_tokens=%s total_tokens=%s "
                "content_len=%d reasoning_len=%d tool_calls=%d",
                empty_attempt,
                metadata.get("finish_reason")
                or metadata.get("stop_reason")
                or "-",
                _usage_value(usage, "prompt_tokens", "input_tokens"),
                _usage_value(usage, "completion_tokens", "output_tokens"),
                _usage_value(usage, "total_tokens"),
                content_len,
                reasoning_len,
                len(getattr(message, "tool_calls", None) or []),
            )

    @override
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelCallResult:
        if self._check_circuit():
            raise LLMCallFailedError(
                self._build_circuit_breaker_message(), reason="circuit_open"
            )

        request = self._filter_request_messages(request)

        retry_count = 0
        empty_retry_count = 0
        escalated_cap: int | None = None
        while True:
            try:
                response = handler(request)
            except (GraphBubbleUp, PublishedRunTokenLimitError):
                # Preserve LangGraph control-flow signals and fail-closed
                # Published runtime policy errors. Turning either into an
                # AIMessage would make the Run appear successfully completed.
                with self._circuit_lock:
                    if self._circuit_state == "half_open":
                        self._circuit_probe_in_flight = False
                raise
            except Exception as exc:
                if escalated_cap is not None and _extract_status_code(exc) == 400:
                    logger.warning(
                        "Escalated max_tokens=%d was rejected by the provider: %s",
                        escalated_cap,
                        _extract_error_detail(exc),
                    )
                    raise EmptyAssistantOutputTruncatedError(
                        "escalated max_tokens rejected by provider"
                    ) from exc
                retriable, reason = self._classify_error(exc)
                if retriable and retry_count < self.retry_max_attempts:
                    retry_count += 1
                    wait_ms = self._build_retry_delay_ms(retry_count, exc)
                    logger.warning(
                        "Transient LLM error (retry %d/%d); retrying in %dms: %s",
                        retry_count,
                        self.retry_max_attempts,
                        wait_ms,
                        _extract_error_detail(exc),
                    )
                    self._emit_retry_event(retry_count, wait_ms, reason)
                    time.sleep(wait_ms / 1000)
                    continue
                logger.warning(
                    "LLM call failed after %d retries: %s",
                    retry_count,
                    _extract_error_detail(exc),
                    exc_info=exc,
                )
                self._log_failure_diagnostics(request, exc)
                if retriable:
                    self._record_failure()
                raise LLMCallFailedError(
                    self._build_user_message(exc, reason), reason=reason
                ) from exc
            self._record_success()
            try:
                self._ensure_response_has_payload(response)
            except EmptyAssistantMessageError:
                empty_retry_count += 1
                self._log_empty_response_diagnostics(response, empty_retry_count)
                if self._response_finish_reason(response) in _TRUNCATION_FINISH_REASONS:
                    if escalated_cap is not None:
                        raise EmptyAssistantOutputTruncatedError(
                            "output still truncated after escalating max_tokens"
                        )
                    current_cap = _current_output_cap(request)
                    new_cap = min(current_cap * 2, self._max_output_tokens) if current_cap > 0 else 0
                    if new_cap <= current_cap:
                        raise EmptyAssistantOutputTruncatedError(
                            "no headroom to escalate the output token limit"
                        )
                    logger.info(
                        "Output truncated, retrying with higher cap: %d -> %d",
                        current_cap,
                        new_cap,
                    )
                    escalated_cap = new_cap
                    request = _with_max_tokens(request, new_cap)
                    continue
                if empty_retry_count > 1:
                    raise
                # One in-place retry: a provider can end a stream without
                # content; a second attempt often yields a usable message.
                # Deliberately outside the transient retry loop above so an
                # empty response costs at most one extra model call.
                continue
            return response

    @override
    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        if self._check_circuit():
            raise LLMCallFailedError(
                self._build_circuit_breaker_message(), reason="circuit_open"
            )

        request = self._filter_request_messages(request)

        retry_count = 0
        empty_retry_count = 0
        escalated_cap: int | None = None
        while True:
            try:
                response = await handler(request)
            except (GraphBubbleUp, PublishedRunTokenLimitError):
                # Preserve LangGraph control-flow signals and fail-closed
                # Published runtime policy errors. Turning either into an
                # AIMessage would make the Run appear successfully completed.
                with self._circuit_lock:
                    if self._circuit_state == "half_open":
                        self._circuit_probe_in_flight = False
                raise
            except Exception as exc:
                if escalated_cap is not None and _extract_status_code(exc) == 400:
                    logger.warning(
                        "Escalated max_tokens=%d was rejected by the provider: %s",
                        escalated_cap,
                        _extract_error_detail(exc),
                    )
                    raise EmptyAssistantOutputTruncatedError(
                        "escalated max_tokens rejected by provider"
                    ) from exc
                retriable, reason = self._classify_error(exc)
                if retriable and retry_count < self.retry_max_attempts:
                    retry_count += 1
                    wait_ms = self._build_retry_delay_ms(retry_count, exc)
                    logger.warning(
                        "Transient LLM error (retry %d/%d); retrying in %dms: %s",
                        retry_count,
                        self.retry_max_attempts,
                        wait_ms,
                        _extract_error_detail(exc),
                    )
                    self._emit_retry_event(retry_count, wait_ms, reason)
                    await asyncio.sleep(wait_ms / 1000)
                    continue
                logger.warning(
                    "LLM call failed after %d retries: %s",
                    retry_count,
                    _extract_error_detail(exc),
                    exc_info=exc,
                )
                self._log_failure_diagnostics(request, exc)
                if retriable:
                    self._record_failure()
                raise LLMCallFailedError(
                    self._build_user_message(exc, reason), reason=reason
                ) from exc
            self._record_success()
            try:
                self._ensure_response_has_payload(response)
            except EmptyAssistantMessageError:
                empty_retry_count += 1
                self._log_empty_response_diagnostics(response, empty_retry_count)
                if self._response_finish_reason(response) in _TRUNCATION_FINISH_REASONS:
                    if escalated_cap is not None:
                        raise EmptyAssistantOutputTruncatedError(
                            "output still truncated after escalating max_tokens"
                        )
                    current_cap = _current_output_cap(request)
                    new_cap = min(current_cap * 2, self._max_output_tokens) if current_cap > 0 else 0
                    if new_cap <= current_cap:
                        raise EmptyAssistantOutputTruncatedError(
                            "no headroom to escalate the output token limit"
                        )
                    logger.info(
                        "Output truncated, retrying with higher cap: %d -> %d",
                        current_cap,
                        new_cap,
                    )
                    escalated_cap = new_cap
                    request = _with_max_tokens(request, new_cap)
                    continue
                if empty_retry_count > 1:
                    raise
                # Single in-place retry, same empty check on the next pass.
                continue
            return response


def _matches_any(detail: str, patterns: tuple[str, ...]) -> bool:
    return any(pattern in detail for pattern in patterns)


def _is_image_block(block: Any, block_type: Any) -> bool:
    """Return True when a content block carries image payload for the model."""
    if not isinstance(block_type, str) or block_type not in _IMAGE_CONTENT_BLOCK_TYPES:
        return False
    if block_type != "file_path":
        return True
    if not isinstance(block, dict):
        return False
    # ``file_path`` only counts as an image when the reference points at one;
    # other attachments are ordinary sandbox references.
    suffix = Path(str(block.get("path") or "")).suffix.lower()
    return suffix in VIEWABLE_IMAGE_EXTENSIONS


def _vision_notice(context: Any, *, image_parts: int) -> str | None:
    """Return the in-band capability notice for a vision-less model, if known.

    ``None`` means "not known to lack vision". In that case an undeliverable
    image block is a real defect — the model would answer without ever seeing
    the user's image — so the caller must fail the run instead of degrading it.
    """
    if not hasattr(context, "get") or context.get("supports_vision") is not False:
        return None
    from deerflow.agents.middlewares.vision_capability_middleware import (
        vision_unsupported_notice,
    )

    return vision_unsupported_notice(context.get("model_name"), image_parts)


def _append_vision_notice(messages: list[Any], *, index: int | None, text: str) -> list[Any]:
    """Return *messages* with a text notice appended to the turn at *index*.

    The caller's messages (and the checkpoint they came from) are never mutated.
    """
    if index is None or not 0 <= index < len(messages):
        return messages
    message = messages[index]
    content = getattr(message, "content", None)
    copy = getattr(message, "model_copy", None)
    if not isinstance(content, list) or not callable(copy):
        return messages
    updated = list(messages)
    updated[index] = copy(update={"content": [*content, {"type": "text", "text": text}]})
    return updated


def _usage_value(usage: dict[str, Any], *keys: str) -> Any:
    """Return the first present usage value, preserving a legitimate 0."""
    for key in keys:
        value = usage.get(key)
        if value is not None:
            return value
    return "-"


def _extract_error_code(exc: BaseException) -> Any:
    for attr in ("code", "error_code"):
        value = getattr(exc, attr, None)
        if value not in (None, ""):
            return value

    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            for key in ("code", "type"):
                value = error.get(key)
                if value not in (None, ""):
                    return value
    return None


_PREVIEW_LIMIT = 60


def _message_parts(msg: Any) -> tuple[str, Any]:
    """Return (role/type, content) for either a dict or a BaseMessage."""
    if isinstance(msg, dict):
        return str(msg.get("role") or msg.get("type") or "unknown"), msg.get("content")
    return str(getattr(msg, "type", None) or msg.__class__.__name__), getattr(msg, "content", None)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
    return ""


def _edge_description(msg: Any) -> str:
    if msg is None:
        return "none"
    role, content = _message_parts(msg)
    text = " ".join(_content_text(content).split())
    preview = text[:_PREVIEW_LIMIT] + ("..." if len(text) > _PREVIEW_LIMIT else "")
    return f"{role}(len={len(_content_text(content))}, preview={preview!r})"


def _summarize_messages(messages: Any) -> str:
    """Describe a message list by shape only — counts and lengths, no content."""
    items = list(messages or [])
    roles: dict[str, int] = {}
    total_chars = 0
    tool_call_msgs = 0
    for msg in items:
        role, content = _message_parts(msg)
        roles[role] = roles.get(role, 0) + 1
        total_chars += len(_content_text(content))
        tool_calls = msg.get("tool_calls") if isinstance(msg, dict) else getattr(msg, "tool_calls", None)
        if tool_calls:
            tool_call_msgs += 1
    return (
        f"count={len(items)} roles={roles} chars={total_chars} tool_call_msgs={tool_call_msgs} "
        f"first={_edge_description(items[0] if items else None)} "
        f"last={_edge_description(items[-1] if items else None)}"
    )


def _extract_request_id(exc: BaseException) -> str | None:
    for attr in ("request_id", "requestId"):
        value = getattr(exc, attr, None)
        if isinstance(value, str) and value:
            return value

    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        for container in (body, body.get("error")):
            if isinstance(container, dict):
                for key in ("request_id", "requestId"):
                    value = container.get(key)
                    if isinstance(value, str) and value:
                        return value

    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is not None and hasattr(headers, "get"):
        for key in ("x-request-id", "X-Request-Id", "request-id"):
            value = headers.get(key)
            if value:
                return str(value)
    return None


def _extract_status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def _current_output_cap(request: Any) -> int:
    """Return the max_tokens currently in effect for this request."""
    settings = getattr(request, "model_settings", None)
    value = settings.get("max_tokens") if isinstance(settings, dict) else None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        value = getattr(getattr(request, "model", None), "max_tokens", None)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 0


def _with_max_tokens(request: Any, value: int) -> Any:
    """Return a request whose next model call uses the given output cap."""
    settings = dict(getattr(request, "model_settings", None) or {})
    settings["max_tokens"] = value
    override = getattr(request, "override", None)
    if callable(override):
        return override(model_settings=settings)
    try:
        request.model_settings = settings
    except Exception:
        pass
    return request


def _extract_retry_after_ms(exc: BaseException) -> int | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None

    raw = None
    header_name = ""
    for key in ("retry-after-ms", "Retry-After-Ms", "retry-after", "Retry-After"):
        header_name = key
        if hasattr(headers, "get"):
            raw = headers.get(key)
        if raw:
            break
    if not raw:
        return None

    try:
        multiplier = 1 if "ms" in header_name.lower() else 1000
        return max(0, int(float(raw) * multiplier))
    except (TypeError, ValueError):
        try:
            target = parsedate_to_datetime(str(raw))
            delta = target.timestamp() - time.time()
            return max(0, int(delta * 1000))
        except (TypeError, ValueError, OverflowError):
            return None


def _extract_error_detail(exc: BaseException) -> str:
    detail = str(exc).strip()
    if detail:
        return detail
    message = getattr(exc, "message", None)
    if isinstance(message, str) and message.strip():
        return message.strip()
    return exc.__class__.__name__


def _extract_nested_error_message(exc: BaseException) -> str | None:
    """Try to pull the JSON ``error.message`` out of SDK-wrapped exceptions.

    Kimi / Moonshot SDK often wraps the raw HTTP error (JSON body) inside
    a top-level exception (``PermissionDeniedError``, ``APIError``, …).
    The nested body contains the canonical error message that our
    pattern-matching logic relies on.
    """
    # Walk a common nesting pattern: exc.error is a pydantic model or dict
    error_obj = getattr(exc, "error", None)
    if error_obj is not None:
        # Pydantic model
        msg = getattr(error_obj, "message", None)
        if isinstance(msg, str):
            return msg
        # dict
        if isinstance(error_obj, dict):
            msg = error_obj.get("message")
            if isinstance(msg, str):
                return msg
    # Some SDKs expose the raw response body
    resp = getattr(exc, "response", None)
    if resp is not None:
        try:
            body = resp.json() if hasattr(resp, "json") else None
            if isinstance(body, dict):
                err = body.get("error")
                if isinstance(err, dict):
                    msg = err.get("message")
                    if isinstance(msg, str):
                        return msg
                msg = body.get("message")
                if isinstance(msg, str):
                    return msg
        except Exception:
            pass
    return None
