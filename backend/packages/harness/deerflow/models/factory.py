import asyncio
import logging
import re
import threading
import time
from typing import Any

from langchain.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage

from deerflow.config import get_app_config
from deerflow.config.app_config import AppConfig
from deerflow.reflection import resolve_class
from deerflow.tracing import build_tracing_callbacks

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Provider-safe multimodal-message normalisation (applied to every chat model
# instance at the factory boundary).  Fixes Kimi / Moonshot and similar
# providers when user sends:
#   * a pure-image human message (no text part at all) → add "(图片附件)"
#   * a human message whose `content` list contains {"type":"text","text":""}
#     alongside an image → drop the empty text part; otherwise Kimi throws
#     HTTP 400 "text content is empty" even when a valid image_url follows
# ---------------------------------------------------------------------------


def _nmcp_normalize_human_content(message: BaseMessage) -> BaseMessage:
    """Apply provider-safe multimodal normalisation to a SINGLE human message.

    Fixes two classes of Kimi / Moonshot rejection:

    * ``content`` is a JSON list containing an empty ``{"type":"text"}`` block
      alongside image/video/image_url parts → drop the empty text part and
      insert a placeholder text if no non-empty text part remains.
    * ``content`` is a bare **empty string** (``""``) → substitute a short
      placeholder so the provider's "text content is empty" check doesn't
      fire before any other structured part (files, attachments) or
      follow-up turns are even considered.

    Default prompt selection:
    =========================
    When a message has no text part but carries media / file content we
    inject a task-appropriate Chinese prompt so providers (notably Kimi's
    Moonshot API) that require a non-empty text block get a meaningful,
    natural instruction instead of a cryptic placeholder.

    The prompt is chosen by the dominant non-text part:

    * image_url    → "请分析这张图片"
    * file_path    → "请阅读这个文件"
    * video_url    → "请分析这个视频"
    * audio_url    → "请分析这段音频"
    * mixed / other → "请分析附件内容"
    """
    if getattr(message, "type", "") != "human":
        return message
    original = getattr(message, "content", None)

    # --- Empty-string content: treat as missing text. ------------------------
    # The Frontend prompt-input sends content="" when the user only attaches
    # files.  Some backend upload-materialisation paths convert `files` into
    # content *blocks* (image_url, …) later in the pipeline; for those
    # cases the list branch below handles them.  If the message still has a
    # scalar empty string when it reaches the model wrapper, the provider
    # will reject it as "text content is empty" → plug a placeholder.
    if original is None or (isinstance(original, str) and original.strip() == ""):
        placeholder = "请分析附件内容"
        try:
            return message.model_copy(update={"content": placeholder})  # type: ignore[attr-defined]
        except Exception:
            message.content = placeholder  # type: ignore[attr-defined]
            return message

    # Scalar non-empty string: nothing to normalise at this layer.
    if isinstance(original, str):
        return message

    # --- List-content multimodal normalisation. --------------------------------
    if not isinstance(original, list):
        return message

    # 1) Drop empty text parts and gather non-text type hints
    filtered: list = []
    non_text_types: set = set()
    for part in original:
        if not isinstance(part, dict):
            filtered.append(part)
            continue
        part_type = part.get("type")
        if part_type == "text":
            text_val = part.get("text", "") or ""
            if isinstance(text_val, str) and text_val.strip() != "":
                filtered.append(part)
        else:
            non_text_types.add(part_type)
            filtered.append(part)

    # 2) If we have media but no text part → inject a smart default prompt
    if non_text_types and not any(
        isinstance(p, dict) and p.get("type") == "text" for p in filtered
    ):
        dominant = _dominant_media_type(non_text_types)
        default_prompts = {
            "image_url": "请分析这张图片",
            "file_path": "请阅读这个文件",
            "video_url": "请分析这个视频",
            "audio_url": "请分析这段音频",
        }
        prompt = default_prompts.get(dominant, "请分析附件内容")
        filtered.insert(0, {"type": "text", "text": prompt})

    # 3) Safety net: after dropping empty text parts, we might end up with a
    #    zero-length filtered list → fall back to scalar placeholder.
    if not filtered:
        placeholder = "请分析附件内容"
        try:
            return message.model_copy(update={"content": placeholder})  # type: ignore[attr-defined]
        except Exception:
            message.content = placeholder  # type: ignore[attr-defined]
            return message

    if len(filtered) == 1 and isinstance(filtered[0], dict) and filtered[0].get("type") == "text":
        new_content = filtered[0].get("text", "") or ""
    else:
        new_content = filtered
    if new_content == original:
        return message
    try:
        return message.model_copy(update={"content": new_content})  # type: ignore[attr-defined]
    except Exception:
        message.content = new_content  # type: ignore[attr-defined]
        return message


def _dominant_media_type(non_text_types: set) -> str:
    """Pick the most specific media type from a set of non-text part types."""
    # Priority: image > file > video > audio > other
    priority = ["image_url", "image", "file_path", "video_url", "video", "audio_url", "audio"]
    for p in priority:
        if p in non_text_types:
            return p
    return next(iter(non_text_types)) if non_text_types else "other"


def _nmcp_normalize_messages(messages: Any) -> tuple[Any, bool]:
    """Return (normalized_messages, changed) for the three shapes LC accepts."""
    # Single message
    if isinstance(messages, BaseMessage):
        n = _nmcp_normalize_human_content(messages)
        return n, (n is not messages)
    # List[BaseMessage]
    if isinstance(messages, list) and messages:
        normalized = [_nmcp_normalize_human_content(m) for m in messages]
        changed = any(a is not b for a, b in zip(normalized, messages))
        # handle length mismatch — impossible in current impl, but guard it
        if len(normalized) != len(messages):
            changed = True
        return normalized, changed
    # str / list[str] / prompt-value passthrough: skip
    return messages, False


_RETRY_EXHAUSTED_ATTR = "_deerflow_llm_retried"


def _mark_retry_exhausted(exc: BaseException) -> None:
    """Tag an exception whose retries are already exhausted by an inner wrapper.

    The retry wrappers nest (Runnable ``astream`` calls ``_astream``), and
    without this tag each layer multiplies the retry count — a persistent
    provider error then burns up to 25 attempts and keeps the user on a
    'processing' spinner for minutes before the failure surfaces.  Layers
    above the one that already retried must fail fast.
    """
    try:
        setattr(exc, _RETRY_EXHAUSTED_ATTR, True)
    except Exception:
        pass


def _is_retryable_llm_error(exc: BaseException) -> bool:
    """Check if an LLM error is transiently retryable (e.g. Kimi 403 concurrency).

    This is intentionally lightweight — runs on every model call, so no
    heavy introspection.  We look for the key patterns that identify
    retriable provider-side failures.
    """
    if getattr(exc, _RETRY_EXHAUSTED_ATTR, False):
        return False
    name = exc.__class__.__name__.lower()
    detail = str(exc).lower()

    # HTTP status 403 + concurrency keyword → Kimi/Moonshot concurrent limit
    if "concurrent" in detail or "concurrent" in name:
        return True
    if "access_terminated" in detail and "limit" in detail:
        return True

    # Transient network / provider errors
    retryable_classes = {
        "apitimeouterror",
        "apiconnectionerror",
        "internalservererror",
        "readerror",  # httpx
        "remoteprotocolerror",  # httpx
        "permissiondeniederror",  # Kimi wraps concurrency 403 as this
    }
    if name in retryable_classes:
        # PermissionDeniedError: only retry if it's a concurrency limit,
        # NOT an auth failure (key really invalid)
        if name == "permissiondeniederror":
            if "concurrent" in detail or "access_terminated" in detail:
                return True
            if "limit" in detail:
                return True
            return False  # real auth failure → don't retry
        return True

    # 429 (rate limit) → always retry
    if "429" in str(exc) or "rate limit" in detail or "too many requests" in detail:
        return True

    return False


def _model_call_retry_wrapper_sync(
    func,
    max_retries: int = 3,
    base_delay_ms: int = 1000,
):
    """Wrap a synchronous model call with retry logic."""
    import functools

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        last_exc = None
        for attempt in range(max_retries + 1):
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                last_exc = exc
                if not _is_retryable_llm_error(exc) or attempt >= max_retries:
                    _mark_retry_exhausted(exc)
                    raise
                wait_ms = base_delay_ms * (2 ** attempt)
                logger.warning(
                    "Transient LLM error (retry %d/%d); retrying in %dms: %s",
                    attempt + 1,
                    max_retries,
                    wait_ms,
                    str(exc)[:200],
                )
                time.sleep(wait_ms / 1000)
        if last_exc is not None:
            _mark_retry_exhausted(last_exc)
        raise last_exc  # type: ignore[misc]

    return wrapper


def _apply_multimodal_normalization_wrapper(instance: BaseChatModel, resolved_name: str) -> None:
    """Wrap ``{a,}_generate`` / ``{a,}_stream`` on a chat model instance so
    every human message is normalised provider-safely right before hitting the
    underlying SDK transport.  Runs AFTER every higher-level middleware /
    flash-direct pre-processing, guaranteeing no path can escape the fix."""
    orig_agenerate = instance._agenerate
    orig_generate = instance._generate
    orig_astream = getattr(instance, "_astream", None)
    orig_stream = getattr(instance, "_stream", None)
    orig_ainvoke_raw = getattr(instance, "ainvoke_raw", None)
    orig_invoke_raw = getattr(instance, "invoke_raw", None)

    async def wrapped_agenerate(messages, *args, **kwargs):
        nm, _ = _nmcp_normalize_messages(messages)
        last_exc = None
        for attempt in range(5):
            try:
                return await orig_agenerate(nm, *args, **kwargs)
            except Exception as exc:
                last_exc = exc
                if not _is_retryable_llm_error(exc) or attempt >= 4:
                    _mark_retry_exhausted(exc)
                    raise
                wait_ms = 1000 * (2 ** attempt)
                logger.warning(
                    "Transient LLM error in agenerate (retry %d/5); retrying in %dms: %s",
                    attempt + 1, wait_ms, str(exc)[:200],
                )
                await asyncio.sleep(wait_ms / 1000)
        if last_exc is not None:
            _mark_retry_exhausted(last_exc)
        raise last_exc  # type: ignore[misc]

    def wrapped_generate(messages, *args, **kwargs):
        nm, _ = _nmcp_normalize_messages(messages)
        return orig_generate(nm, *args, **kwargs)

    object.__setattr__(instance, "_agenerate", wrapped_agenerate)
    object.__setattr__(instance, "_generate", wrapped_generate)

    if callable(orig_astream):

        async def wrapped_astream(messages, *args, **kwargs):
            nm, _ = _nmcp_normalize_messages(messages)
            last_exc = None
            for attempt in range(5):
                try:
                    async for chunk in orig_astream(nm, *args, **kwargs):
                        yield chunk
                    return  # success — stop retrying
                except Exception as exc:
                    last_exc = exc
                    if not _is_retryable_llm_error(exc) or attempt >= 4:
                        _mark_retry_exhausted(exc)
                        raise
                    wait_ms = 1000 * (2 ** attempt)
                    logger.warning(
                        "Transient LLM error in astream (retry %d/5); retrying in %dms: %s",
                        attempt + 1, wait_ms, str(exc)[:200],
                    )
                    await asyncio.sleep(wait_ms / 1000)
            if last_exc is not None:
                _mark_retry_exhausted(last_exc)
            raise last_exc  # type: ignore[misc]

        object.__setattr__(instance, "_astream", wrapped_astream)

    if callable(orig_stream):

        def wrapped_stream(messages, *args, **kwargs):
            nm, _ = _nmcp_normalize_messages(messages)
            yield from orig_stream(nm, *args, **kwargs)

        object.__setattr__(instance, "_stream", wrapped_stream)

    if callable(orig_ainvoke_raw):

        async def wrapped_ainvoke_raw(input, *args, **kwargs):  # noqa: A002 — matches signature
            if isinstance(input, (list, BaseMessage)):
                nm, _ = _nmcp_normalize_messages(input)
                return await orig_ainvoke_raw(nm, *args, **kwargs)
            return await orig_ainvoke_raw(input, *args, **kwargs)

        object.__setattr__(instance, "ainvoke_raw", wrapped_ainvoke_raw)

    if callable(orig_invoke_raw):

        def wrapped_invoke_raw(input, *args, **kwargs):  # noqa: A002 — matches signature
            if isinstance(input, (list, BaseMessage)):
                nm, _ = _nmcp_normalize_messages(input)
                return orig_invoke_raw(nm, *args, **kwargs)
            return orig_invoke_raw(input, *args, **kwargs)

        object.__setattr__(instance, "invoke_raw", wrapped_invoke_raw)

    # ------------------------------------------------------------------
    # Runnable entrypoints — some vendor ChatModels (e.g. ChatOpenAI
    # subclasses) override ``ainvoke`` / ``astream`` / ``invoke`` /
    # ``stream`` directly and bypass the canonical _generate / _stream
    # helpers entirely.  Wrapping the Runnable surface guarantees the
    # normaliser runs even in those cases.  (Normalisation is a pure
    # function so double-application is harmless / no-op.)
    #
    # NOTE: BaseChatModel implementations are frequently Pydantic models
    # (v1 / v2) that refuse `setattr` for names that aren't declared
    # fields.  Internal helpers like ``_agenerate`` (leading underscore)
    # are usually whitelisted by the ``__private_attributes__`` system,
    # but ``ainvoke`` / ``astream`` (Runnable surface names, no
    # underscore) will raise ``ValueError("… has no field ainvoke")`` on
    # popular third-party ChatModel classes.  We use ``object.__setattr__``
    # to bypass Pydantic's field validation — these are genuine methods
    # defined on the class, so replacing them on the instance is safe.
    try:
        orig_ainvoke_runnable = instance.ainvoke
        orig_astream_runnable = instance.astream
        orig_invoke_runnable = instance.invoke
        orig_stream_runnable = instance.stream

        async def _wrapped_runnable_ainvoke(input, config=None, **kwargs):  # noqa: A002
            if isinstance(input, (list, BaseMessage)):
                nm, _ = _nmcp_normalize_messages(input)
                last_exc = None
                for attempt in range(5):
                    try:
                        return await orig_ainvoke_runnable(nm, config=config, **kwargs)
                    except Exception as exc:
                        last_exc = exc
                        if not _is_retryable_llm_error(exc) or attempt >= 4:
                            _mark_retry_exhausted(exc)
                            raise
                        wait_ms = 1000 * (2 ** attempt)
                        logger.warning(
                            "Transient LLM error in ainvoke (retry %d/5); retrying in %dms: %s",
                            attempt + 1, wait_ms, str(exc)[:200],
                        )
                        await asyncio.sleep(wait_ms / 1000)
                if last_exc is not None:
                    _mark_retry_exhausted(last_exc)
                raise last_exc  # type: ignore[misc]
            return await orig_ainvoke_runnable(input, config=config, **kwargs)

        def _wrapped_runnable_invoke(input, config=None, **kwargs):  # noqa: A002
            if isinstance(input, (list, BaseMessage)):
                nm, _ = _nmcp_normalize_messages(input)
                return orig_invoke_runnable(nm, config=config, **kwargs)
            return orig_invoke_runnable(input, config=config, **kwargs)

        async def _wrapped_runnable_astream(input, config=None, **kwargs):  # noqa: A002
            if isinstance(input, (list, BaseMessage)):
                nm, _ = _nmcp_normalize_messages(input)
                last_exc = None
                for attempt in range(5):
                    try:
                        async for chunk in orig_astream_runnable(nm, config=config, **kwargs):
                            yield chunk
                        return
                    except Exception as exc:
                        last_exc = exc
                        if not _is_retryable_llm_error(exc) or attempt >= 4:
                            _mark_retry_exhausted(exc)
                            raise
                        wait_ms = 1000 * (2 ** attempt)
                        logger.warning(
                            "Transient LLM error in astream-runnable (retry %d/5); retrying in %dms: %s",
                            attempt + 1, wait_ms, str(exc)[:200],
                        )
                        await asyncio.sleep(wait_ms / 1000)
                if last_exc is not None:
                    _mark_retry_exhausted(last_exc)
                raise last_exc  # type: ignore[misc]
            else:
                async for chunk in orig_astream_runnable(input, config=config, **kwargs):
                    yield chunk

        def _wrapped_runnable_stream(input, config=None, **kwargs):  # noqa: A002
            if isinstance(input, (list, BaseMessage)):
                nm, _ = _nmcp_normalize_messages(input)
                yield from orig_stream_runnable(nm, config=config, **kwargs)
            else:
                yield from orig_stream_runnable(input, config=config, **kwargs)

        object.__setattr__(instance, "ainvoke", _wrapped_runnable_ainvoke)
        object.__setattr__(instance, "invoke", _wrapped_runnable_invoke)
        object.__setattr__(instance, "astream", _wrapped_runnable_astream)
        object.__setattr__(instance, "stream", _wrapped_runnable_stream)
        runnable_apply_status = "ok"
    except (AttributeError, ValueError, TypeError) as _runnable_patch_err:
        # Pydantic setattr protection or vendor class surface mismatch.
        # Internal helper wrapping applied above still covers BaseChatModel
        # default transport.
        runnable_apply_status = f"skipped ({type(_runnable_patch_err).__name__}: {_runnable_patch_err})"

    # One-time informational log so operator can confirm wrapper is active
    logger.info(
        "Multimodal normalisation wrapper attached to model=%s (agenerate=%s astream=%s runnable=%s) [instance_id=%d type=%s]",
        resolved_name,
        "ok",
        "ok" if callable(orig_astream) else "n/a",
        runnable_apply_status,
        id(instance),
        type(instance).__name__,
    )


def _deep_merge_dicts(base: dict | None, override: dict) -> dict:
    """Recursively merge two dictionaries without mutating the inputs."""
    merged = dict(base or {})
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge_dicts(merged[key], value)
        else:
            merged[key] = value
    return merged


def _vllm_disable_chat_template_kwargs(chat_template_kwargs: dict) -> dict:
    """Build the disable payload for vLLM/Qwen chat template kwargs."""
    disable_kwargs: dict[str, bool] = {}
    if "thinking" in chat_template_kwargs:
        disable_kwargs["thinking"] = False
    if "enable_thinking" in chat_template_kwargs:
        disable_kwargs["enable_thinking"] = False
    return disable_kwargs


def _enable_stream_usage_by_default(model_use_path: str, model_settings_from_config: dict) -> None:
    """Enable stream usage for OpenAI-compatible models unless explicitly configured.

    LangChain only auto-enables ``stream_usage`` for OpenAI models when no custom
    base URL or client is configured. DeerFlow frequently uses OpenAI-compatible
    gateways, so token usage tracking would otherwise stay empty and the
    TokenUsageMiddleware would have nothing to log.
    """
    if model_use_path != "langchain_openai:ChatOpenAI":
        return
    if "stream_usage" in model_settings_from_config:
        return
    if "base_url" in model_settings_from_config or "openai_api_base" in model_settings_from_config:
        model_settings_from_config["stream_usage"] = True


# ---------------------------------------------------------------------------
# Reasoning-effort allow-list mapping
#
# DeerFlow's internal effort labels are minimal/low/medium/high, but provider
# gateways may expose a narrower or differently named vocabulary (for example
# ``low/medium/xhigh``).  Before an effort value reaches the final model kwargs
# we map it onto the model's allowed set so an unsupported label can never be
# sent (the provider would reject it with HTTP 400).
# ---------------------------------------------------------------------------

_EFFORT_STRENGTH_ORDER: tuple[str, ...] = ("minimal", "low", "medium", "high", "xhigh", "max")
_EFFORT_RANK: dict[str, int] = {value: index for index, value in enumerate(_EFFORT_STRENGTH_ORDER)}

# Protocol defaults used when a model does not declare an explicit allow-list.
# DeepSeek accepts low/medium/high plus the stronger max/xhigh labels and has no
# ``minimal``.
_PROTOCOL_DEFAULT_REASONING_EFFORTS: dict[str, frozenset[str]] = {
    "langchain_deepseek:ChatDeepSeek": frozenset({"low", "medium", "high", "max", "xhigh"}),
    "deerflow.models.patched_deepseek:PatchedChatDeepSeek": frozenset({"low", "medium", "high", "max", "xhigh"}),
}

# Mapping happens on every model creation; log each distinct mapping only once
# so a scheduled task firing every minute does not flood the log.
_logged_effort_mappings: set[tuple[str, str, str]] = set()


def _resolve_reasoning_effort_allowlist(
    model_config: Any,
    model_use_path: str,
    *,
    model_name: str | None = None,
) -> tuple[set[str] | None, str]:
    """Return (allowed values, source) with explicit config beating protocol defaults."""
    explicit = getattr(model_config, "supported_reasoning_efforts", None) or []
    explicit_values = {str(value).strip().lower() for value in explicit if str(value).strip()}
    if explicit_values:
        return explicit_values, "model_config"

    if model_name:
        learned = _learned_effort_allowlists.get((_effective_user_id(), model_name))
        if learned:
            return set(learned), "learned_cache"

    protocol_values = _PROTOCOL_DEFAULT_REASONING_EFFORTS.get(model_use_path)
    if protocol_values:
        return set(protocol_values), "protocol_default"

    return None, "unrestricted"


def _map_reasoning_effort(value: Any, allowed: set[str]) -> str:
    """Map an effort value onto ``allowed``.

    Exact matches win; otherwise the nearest stronger value is used, falling
    back to the nearest weaker value when nothing stronger exists.
    """
    normalized = str(value).strip().lower()
    if normalized in allowed:
        return normalized

    requested_rank = _EFFORT_RANK.get(normalized)
    ranked_allowed = sorted(
        (_EFFORT_RANK[item], item) for item in allowed if item in _EFFORT_RANK
    )
    if requested_rank is None or not ranked_allowed:
        # Unknown vocabulary on one side: pick deterministically so a value
        # outside the allow-list is never sent.
        return sorted(allowed)[0]

    stronger = [(rank, item) for rank, item in ranked_allowed if rank > requested_rank]
    if stronger:
        return min(stronger, key=lambda pair: (pair[0] - requested_rank, pair[0]))[1]

    weaker = [(rank, item) for rank, item in ranked_allowed if rank < requested_rank]
    if weaker:
        return min(weaker, key=lambda pair: (requested_rank - pair[0], -pair[0]))[1]

    return sorted(allowed)[0]


def _apply_reasoning_effort_allowlist(
    model_name: str,
    model_config: Any,
    model_use_path: str,
    model_settings_from_config: dict,
    kwargs: dict,
) -> None:
    """Rewrite any outgoing reasoning_effort to a value the model accepts."""
    allowed, source = _resolve_reasoning_effort_allowlist(
        model_config,
        model_use_path,
        model_name=model_name,
    )
    if allowed is None:
        return

    for settings in (model_settings_from_config, kwargs):
        if "reasoning_effort" not in settings:
            continue
        original = settings["reasoning_effort"]
        if original is None:
            continue
        mapped = _map_reasoning_effort(original, allowed)
        settings["reasoning_effort"] = mapped
        if mapped == original:
            continue

        log_key = (str(model_name), str(original), mapped)
        if log_key in _logged_effort_mappings:
            continue
        _logged_effort_mappings.add(log_key)
        logger.info(
            "Mapped reasoning_effort for model %r: %r -> %r (allowed=%s, source=%s)",
            model_name,
            original,
            mapped,
            sorted(allowed),
            source,
        )


# ---------------------------------------------------------------------------
# Reasoning-effort auto-learning
#
# Some gateways reject an effort label that is not in their vocabulary, e.g.
# ``Unexpected reasoning effort high. Supported types are xhigh (default),
# medium, and low.``  Instead of asking operators to hand-maintain the
# allow-list, we learn it from the provider's 400 response, persist it on the
# user model row, and retry the rejected call once with a mapped value.  The
# retry is transparent to the caller and never repeats more than once.
# ---------------------------------------------------------------------------

_EFFORT_LEARN_KEYWORD_RE = re.compile(r"\b(?:supported|expected|valid|allowed)\b")
_EFFORT_TOKEN_RE = re.compile(r"[a-z][a-z0-9_\-]{0,24}")
_EFFORT_LEARN_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "be",
        "default",
        "following",
        "for",
        "is",
        "must",
        "of",
        "one",
        "only",
        "option",
        "options",
        "or",
        "please",
        "should",
        "the",
        "these",
        "those",
        "to",
        "type",
        "types",
        "use",
        "value",
        "values",
        "with",
    }
)
# Candidates must include a label we already understand; this keeps a 400 that
# merely lists *models* (e.g. "Allowed models: gpt-4o, gpt-4o-mini") from being
# mistaken for an effort vocabulary.
_KNOWN_EFFORT_LABELS = frozenset(_EFFORT_RANK) | {"none", "auto"}

# Per-(user, model) allow-lists learned at runtime, plus a lock per key so
# concurrent requests racing on the same 400 persist the list only once.
_learned_effort_allowlists: dict[tuple[str, str], frozenset[str]] = {}
_effort_learn_locks: dict[tuple[str, str], asyncio.Lock] = {}
_effort_learn_locks_guard = threading.Lock()


def _effective_user_id() -> str:
    try:
        from deerflow.runtime.user_context import get_effective_user_id

        return get_effective_user_id()
    except Exception:
        return "default"


def _reasoning_effort_autolearn_enabled() -> bool:
    try:
        return bool(getattr(get_app_config(), "reasoning_effort_autolearn", True))
    except Exception:
        return True


def _extract_error_status(exc: BaseException) -> int | None:
    """Best-effort HTTP status extraction from provider SDK exceptions."""
    for candidate in (exc, getattr(exc, "response", None)):
        if candidate is None:
            continue
        status = getattr(candidate, "status_code", None)
        if isinstance(status, int):
            return status
        if isinstance(status, str) and status.isdigit():
            return int(status)
    match = re.search(r"(?:error code|status(?: code)?)[:\s]*(\d{3})", str(exc), re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _parse_supported_efforts_from_error(text: str) -> list[str] | None:
    """Extract the accepted effort values from a provider error message."""
    if not text:
        return None
    lowered = text.lower()
    for keyword in _EFFORT_LEARN_KEYWORD_RE.finditer(lowered):
        tail = lowered[keyword.start():]
        segment_match = re.search(
            r"[^.;\n]{0,80}?(?:are|is|one\s+of|[:=])\s*([^.;\n]+)",
            tail,
        )
        if segment_match is None:
            continue
        candidates: list[str] = []
        for token in _EFFORT_TOKEN_RE.findall(segment_match.group(1)):
            if token in _EFFORT_LEARN_STOPWORDS or token in candidates:
                continue
            candidates.append(token)
        if len(candidates) >= 2 and _KNOWN_EFFORT_LABELS.intersection(candidates):
            return candidates
    return None


def _plan_effort_recovery(exc: BaseException) -> tuple[bool, list[str] | None] | None:
    """Decide whether an exception is an effort-vocabulary rejection.

    Returns ``(True, candidates)`` when a supported list was parsed,
    ``(False, None)`` when the rejection is effort-related but unparseable, and
    ``None`` when the exception is unrelated (auth, missing model, …).
    """
    if _extract_error_status(exc) != 400:
        return None
    text = str(exc)
    lowered = text.lower()
    if not _EFFORT_LEARN_KEYWORD_RE.search(lowered):
        return None
    candidates = _parse_supported_efforts_from_error(text)
    if candidates:
        return True, candidates
    if "reasoning" in lowered or "effort" in lowered:
        return False, None
    return None


def _get_instance_effort(instance: Any) -> str | None:
    value = getattr(instance, "reasoning_effort", None)
    if value is None:
        model_kwargs = getattr(instance, "model_kwargs", None)
        if isinstance(model_kwargs, dict):
            value = model_kwargs.get("reasoning_effort")
    return None if value is None else str(value)


def _set_instance_effort(instance: Any, value: str | None) -> None:
    try:
        setattr(instance, "reasoning_effort", value)
        return
    except Exception:
        pass
    model_kwargs = getattr(instance, "model_kwargs", None)
    if isinstance(model_kwargs, dict):
        if value is None:
            model_kwargs.pop("reasoning_effort", None)
        else:
            model_kwargs["reasoning_effort"] = value


def _effort_learn_lock(key: tuple[str, str]) -> asyncio.Lock:
    with _effort_learn_locks_guard:
        lock = _effort_learn_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            _effort_learn_locks[key] = lock
        return lock


async def _write_learned_allowlist(user_id: str, model_name: str, allowed: set[str]) -> None:
    try:
        from deerflow.user_models.service import make_user_model_service

        service = make_user_model_service()
        await service.learn_supported_reasoning_efforts(user_id, model_name, sorted(allowed))
    except Exception as exc:  # persistence is best-effort; in-memory cache still applies
        logger.warning(
            "Could not persist learned reasoning_effort allow-list for model %r: %s",
            model_name,
            exc,
        )


async def _persist_learned_allowlist(
    user_id: str,
    model_name: str,
    allowed: set[str],
) -> tuple[set[str], bool]:
    """Cache + persist the learned allow-list once per (user, model)."""
    key = (user_id, model_name)
    async with _effort_learn_lock(key):
        existing = _learned_effort_allowlists.get(key)
        if existing is not None:
            return set(existing), False
        _learned_effort_allowlists[key] = frozenset(allowed)
        await _write_learned_allowlist(user_id, model_name, allowed)
        return set(allowed), True


def _persist_learned_allowlist_sync(
    user_id: str,
    model_name: str,
    allowed: set[str],
) -> tuple[set[str], bool]:
    """Synchronous wrapper used by blocking model entrypoints."""
    key = (user_id, model_name)
    existing = _learned_effort_allowlists.get(key)
    if existing is not None:
        return set(existing), False
    _learned_effort_allowlists[key] = frozenset(allowed)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        loop.create_task(_write_learned_allowlist(user_id, model_name, allowed))
    else:
        asyncio.run(_write_learned_allowlist(user_id, model_name, allowed))
    return set(allowed), True


def _prepare_effort_recovery(
    exc: BaseException,
    instance: Any,
) -> tuple[str, bool, list[str] | None] | None:
    """Return ``(current_effort, learned, candidates)`` when recovery applies."""
    plan = _plan_effort_recovery(exc)
    if plan is None:
        return None
    current = _get_instance_effort(instance)
    if current is None:
        return None
    learned, candidates = plan
    return current, learned, candidates


async def _recover_from_effort_rejection(exc: BaseException, instance: Any, model_name: str) -> bool:
    prepared = _prepare_effort_recovery(exc, instance)
    if prepared is None:
        return False
    current, learned, candidates = prepared
    if learned and candidates:
        allowed, newly_learned = await _persist_learned_allowlist(
            _effective_user_id(), model_name, set(candidates)
        )
        target = _map_reasoning_effort(current, allowed)
        _set_instance_effort(instance, target)
        if newly_learned:
            logger.info(
                "Learned reasoning_effort values from provider error for model %r: "
                "%r -> %r (allowed=%s, source=provider_error)",
                model_name,
                current,
                target,
                sorted(allowed),
            )
        return True

    _set_instance_effort(instance, None)
    logger.info(
        "Provider rejected reasoning_effort for model %r but no supported values were "
        "parseable; retrying once without reasoning_effort (original=%r, source=provider_error)",
        model_name,
        current,
    )
    return True


def _recover_from_effort_rejection_sync(exc: BaseException, instance: Any, model_name: str) -> bool:
    prepared = _prepare_effort_recovery(exc, instance)
    if prepared is None:
        return False
    current, learned, candidates = prepared
    if learned and candidates:
        allowed, newly_learned = _persist_learned_allowlist_sync(
            _effective_user_id(), model_name, set(candidates)
        )
        target = _map_reasoning_effort(current, allowed)
        _set_instance_effort(instance, target)
        if newly_learned:
            logger.info(
                "Learned reasoning_effort values from provider error for model %r: "
                "%r -> %r (allowed=%s, source=provider_error)",
                model_name,
                current,
                target,
                sorted(allowed),
            )
        return True

    _set_instance_effort(instance, None)
    logger.info(
        "Provider rejected reasoning_effort for model %r but no supported values were "
        "parseable; retrying once without reasoning_effort (original=%r, source=provider_error)",
        model_name,
        current,
    )
    return True


def _apply_reasoning_effort_autolearn(instance: BaseChatModel, model_name: str) -> None:
    """Retry a rejected call once after learning the provider's effort vocabulary."""
    if getattr(instance, "_deerflow_effort_autolearn", False):
        return
    object.__setattr__(instance, "_deerflow_effort_autolearn", True)

    orig_agenerate = getattr(instance, "_agenerate", None)
    orig_generate = getattr(instance, "_generate", None)
    orig_astream = getattr(instance, "_astream", None)
    orig_stream = getattr(instance, "_stream", None)

    if callable(orig_agenerate):

        async def wrapped_agenerate(messages, *args, **kwargs):
            try:
                return await orig_agenerate(messages, *args, **kwargs)
            except Exception as exc:
                if not _reasoning_effort_autolearn_enabled() or not await _recover_from_effort_rejection(
                    exc, instance, model_name
                ):
                    raise
            return await orig_agenerate(messages, *args, **kwargs)

        object.__setattr__(instance, "_agenerate", wrapped_agenerate)

    if callable(orig_generate):

        def wrapped_generate(messages, *args, **kwargs):
            try:
                return orig_generate(messages, *args, **kwargs)
            except Exception as exc:
                if not _reasoning_effort_autolearn_enabled() or not _recover_from_effort_rejection_sync(
                    exc, instance, model_name
                ):
                    raise
            return orig_generate(messages, *args, **kwargs)

        object.__setattr__(instance, "_generate", wrapped_generate)

    if callable(orig_astream):

        async def wrapped_astream(messages, *args, **kwargs):
            yielded = False
            try:
                async for chunk in orig_astream(messages, *args, **kwargs):
                    yielded = True
                    yield chunk
                return
            except Exception as exc:
                if yielded or not _reasoning_effort_autolearn_enabled() or not await _recover_from_effort_rejection(
                    exc, instance, model_name
                ):
                    raise
            async for chunk in orig_astream(messages, *args, **kwargs):
                yield chunk

        object.__setattr__(instance, "_astream", wrapped_astream)

    if callable(orig_stream):

        def wrapped_stream(messages, *args, **kwargs):
            yielded = False
            try:
                for chunk in orig_stream(messages, *args, **kwargs):
                    yielded = True
                    yield chunk
                return
            except Exception as exc:
                if yielded or not _reasoning_effort_autolearn_enabled() or not _recover_from_effort_rejection_sync(
                    exc, instance, model_name
                ):
                    raise
            yield from orig_stream(messages, *args, **kwargs)

        object.__setattr__(instance, "_stream", wrapped_stream)


_ANTHROPIC_MODEL_USE_PREFIXES = (
    "langchain_anthropic:",
    "deerflow.models.claude_provider:",
)


def _is_anthropic_family_model(model_use_path: str, model_class: type) -> bool:
    """Return True when the model speaks the Anthropic protocol.

    ``reasoning_effort`` is an OpenAI-style parameter. ``langchain_anthropic``
    declares no such field, so ``build_extra`` forwards it into ``model_kwargs``
    and finally into ``messages.create(...)``, which raises ``TypeError``.

    The class check covers built-in ``ChatAnthropic`` as well as user-defined
    subclasses (e.g. ``deerflow.models.claude_provider:ClaudeChatModel``). The
    ``use`` path fallback keeps the check effective when callers/tests substitute
    a stand-in class for the real provider class. ``langchain_anthropic`` is an
    optional dependency, hence the lazy import.
    """
    try:
        from langchain_anthropic import ChatAnthropic
    except ImportError:
        ChatAnthropic = None  # type: ignore[assignment]

    if ChatAnthropic is not None and isinstance(model_class, type) and issubclass(model_class, ChatAnthropic):
        return True
    return model_use_path.startswith(_ANTHROPIC_MODEL_USE_PREFIXES)


def create_chat_model(name: str | None = None, thinking_enabled: bool = False, *, app_config: AppConfig | None = None, attach_tracing: bool = True, **kwargs) -> BaseChatModel:
    """Create a chat model instance from the config.

    Args:
        name: The name of the model to create. If None, the first model in the config will be used.
        thinking_enabled: Enable the model's extended-thinking mode when supported.
        app_config: Explicit application config; falls back to the cached global if omitted.
        attach_tracing: When True (default), attach tracing callbacks (Langfuse,
            LangSmith) directly to the model instance. Standalone callers — anything
            that invokes the model outside a LangGraph run that already wires tracing
            at the invocation root (``MemoryUpdater``, ad-hoc utilities, etc.) — keep
            this default so the model-level callback still produces traces. Callers
            that already attach tracing at the graph root (``make_lead_agent``, the
            in-graph ``TitleMiddleware``) MUST pass ``attach_tracing=False``; otherwise
            the same LLM call emits duplicate spans (one rooted at the graph, one at
            the model) and ``session_id`` / ``user_id`` metadata never reach the trace
            because the model becomes a nested observation whose ``langfuse_*`` keys
            get stripped.

    Returns:
        A chat model instance.
    """
    config = app_config or get_app_config()
    if name is None:
        name = config.models[0].name
    model_config = config.get_model_config(name)
    if model_config is None:
        raise ValueError(f"Model {name} not found in config") from None
    model_class = resolve_class(model_config.use, BaseChatModel)

    # Auto-patch ChatDeepSeek to preserve reasoning_content in multi-turn conversations.
    # The DeepSeek API requires reasoning_content to be passed back on all assistant
    # messages when thinking mode is enabled; the stock ChatDeepSeek drops it.
    if model_config.use == "langchain_deepseek:ChatDeepSeek":
        try:
            from langchain_deepseek import ChatDeepSeek

            from deerflow.models.patched_deepseek import PatchedChatDeepSeek

            if model_class is ChatDeepSeek:
                model_class = PatchedChatDeepSeek
        except ImportError:
            pass

    model_settings_from_config = model_config.model_dump(
        exclude_none=True,
        exclude={
            "use",
            "name",
            "display_name",
            "description",
            "supports_thinking",
            "supports_reasoning_effort",
            "supported_reasoning_efforts",
            "when_thinking_enabled",
            "when_thinking_disabled",
            "thinking",
            "supports_vision",
        },
    )
    # Compute effective when_thinking_enabled by merging in the `thinking` shortcut field.
    # The `thinking` shortcut is equivalent to setting when_thinking_enabled["thinking"].
    has_thinking_settings = (model_config.when_thinking_enabled is not None) or (model_config.thinking is not None)
    effective_wte: dict = dict(model_config.when_thinking_enabled) if model_config.when_thinking_enabled else {}
    if model_config.thinking is not None:
        merged_thinking = {**(effective_wte.get("thinking") or {}), **model_config.thinking}
        effective_wte = {**effective_wte, "thinking": merged_thinking}
    if thinking_enabled and not has_thinking_settings:
        # User-defined models only carry a thinking protocol when one is
        # explicitly configured; without it pro/ultra mode silently degrades
        # to a plain request (no enable_thinking / thinking flags).
        logger.warning(
            "Model %r is in thinking mode but has no thinking settings "
            "(when_thinking_enabled/thinking); no thinking parameters will be sent.",
            name,
        )
    if thinking_enabled and has_thinking_settings:
        if not model_config.supports_thinking:
            raise ValueError(f"Model {name} does not support thinking. Set `supports_thinking` to true in the `config.yaml` to enable thinking.") from None
        if effective_wte:
            model_settings_from_config.update(effective_wte)
    if not thinking_enabled:
        if model_config.when_thinking_disabled is not None:
            # User-provided disable settings take full precedence
            model_settings_from_config.update(model_config.when_thinking_disabled)
        elif has_thinking_settings and effective_wte.get("extra_body", {}).get("thinking", {}).get("type"):
            # OpenAI-compatible gateway: thinking is nested under extra_body
            model_settings_from_config["extra_body"] = _deep_merge_dicts(
                model_settings_from_config.get("extra_body"),
                {"thinking": {"type": "disabled"}},
            )
            model_settings_from_config["reasoning_effort"] = "minimal"
            kwargs.pop("reasoning_effort", None)
        elif has_thinking_settings and (disable_chat_template_kwargs := _vllm_disable_chat_template_kwargs(effective_wte.get("extra_body", {}).get("chat_template_kwargs") or {})):
            # vLLM uses chat template kwargs to switch thinking on/off.
            model_settings_from_config["extra_body"] = _deep_merge_dicts(
                model_settings_from_config.get("extra_body"),
                {"chat_template_kwargs": disable_chat_template_kwargs},
            )
        elif has_thinking_settings and effective_wte.get("thinking", {}).get("type"):
            # Native langchain_anthropic: thinking is a direct constructor parameter
            model_settings_from_config["thinking"] = {"type": "disabled"}
    apply_effort_autolearn = False
    if not model_config.supports_reasoning_effort:
        kwargs.pop("reasoning_effort", None)
        model_settings_from_config.pop("reasoning_effort", None)
    elif _is_anthropic_family_model(model_config.use, model_class):
        # Anthropic's messages.create() has no reasoning_effort parameter; passing
        # it through model_kwargs raises TypeError at call time. Drop it here so
        # one request cannot take down every run handled by this model.
        dropped_effort = kwargs.pop("reasoning_effort", None)
        if dropped_effort is None:
            dropped_effort = model_settings_from_config.pop("reasoning_effort", None)
        else:
            model_settings_from_config.pop("reasoning_effort", None)
        if dropped_effort is not None:
            logger.warning(
                "Model %r uses the Anthropic protocol (%s), which does not accept "
                "`reasoning_effort`; dropping effort=%r instead of forwarding it to "
                "messages.create().",
                name,
                model_config.use,
                dropped_effort,
            )
    else:
        _apply_reasoning_effort_allowlist(
            name,
            model_config,
            model_config.use,
            model_settings_from_config,
            kwargs,
        )
        apply_effort_autolearn = True

    _enable_stream_usage_by_default(model_config.use, model_settings_from_config)

    # For Codex Responses API models: map thinking mode to reasoning_effort
    from deerflow.models.openai_codex_provider import CodexChatModel

    if issubclass(model_class, CodexChatModel):
        # The ChatGPT Codex endpoint currently rejects max_tokens/max_output_tokens.
        model_settings_from_config.pop("max_tokens", None)

        # Use explicit reasoning_effort from frontend if provided (low/medium/high)
        explicit_effort = kwargs.pop("reasoning_effort", None)
        if not thinking_enabled:
            model_settings_from_config["reasoning_effort"] = "none"
        elif explicit_effort and explicit_effort in ("low", "medium", "high", "xhigh"):
            model_settings_from_config["reasoning_effort"] = explicit_effort
        elif "reasoning_effort" not in model_settings_from_config:
            model_settings_from_config["reasoning_effort"] = "medium"

    # For MindIE models: enforce conservative retry defaults.
    # Timeout normalization is handled inside MindIEChatModel itself.
    if getattr(model_class, "__name__", "") == "MindIEChatModel":
        # Enforce max_retries constraint to prevent cascading timeouts.
        model_settings_from_config["max_retries"] = model_settings_from_config.get("max_retries", 1)

    # Ensure stream_usage is enabled so that token usage metadata is available
    # in streaming responses.  LangChain's BaseChatOpenAI only defaults
    # stream_usage=True when no custom base_url/api_base is set, so models
    # hitting third-party endpoints (e.g. doubao, deepseek) silently lose
    # usage data.  We default it to True unless explicitly configured.
    if "stream_usage" not in model_settings_from_config and "stream_usage" not in kwargs:
        if "stream_usage" in getattr(model_class, "model_fields", {}):
            model_settings_from_config["stream_usage"] = True

    # Merge config defaults with explicit kwargs.  Explicit kwargs take precedence
    # so that callers can override configuration values, and the merge avoids
    # TypeError when both dicts contain the same key.
    final_kwargs = {**model_settings_from_config, **kwargs}
    model_instance = model_class(**final_kwargs)

    # Models that fall back to the heuristic token estimate must use the same
    # scale as the token-usage middleware, otherwise quota preflight and the
    # reported usage disagree.
    if "heuristic_scale" in getattr(model_class, "model_fields", {}):
        token_usage = getattr(config, "token_usage", None)
        model_instance.heuristic_scale = getattr(token_usage, "heuristic_scale", 1.0)

    if apply_effort_autolearn:
        _apply_reasoning_effort_autolearn(model_instance, name)

    if attach_tracing:
        callbacks = build_tracing_callbacks()
        if callbacks:
            existing_callbacks = model_instance.callbacks or []
            model_instance.callbacks = [*existing_callbacks, *callbacks]
            logger.debug(f"Tracing attached to model '{name}' with providers={len(callbacks)}")
    return model_instance


# ---------------------------------------------------------------------------
# Cached model instance factory — avoids the ~2 s penalty of repeatedly
# instantiating ChatOpenAI (which recreates httpx.AsyncClient and re-detects
# system proxies on every call).
# ---------------------------------------------------------------------------

_chat_model_instance_cache: dict[tuple, BaseChatModel] = {}


def get_cached_chat_model(
    name: str | None = None,
    thinking_enabled: bool = False,
    *,
    app_config: AppConfig | None = None,
    **kwargs,
) -> BaseChatModel:
    """Return a cached chat model instance, creating only on cache miss.

    The cache key is derived from the resolved model name, ``thinking_enabled``,
    ``reasoning_effort``, and the model config identity.  This is safe because
    ``BaseChatModel`` instances are stateless w.r.t. inference — the underlying
    HTTP client can be reused across concurrent calls.

    Callers that need distinct ``.with_config()`` or callback overrides should
    apply those *after* retrieving the cached instance so the overrides do not
    pollute the cached object.
    """
    config = app_config or get_app_config()
    resolved_name = name or (config.models[0].name if config.models else None)
    if resolved_name is None:
        raise ValueError("No chat model is configured.")

    model_config = config.get_model_config(resolved_name)
    if model_config is None:
        raise ValueError(f"Model {resolved_name!r} not found in config") from None

    reasoning_effort = kwargs.get("reasoning_effort")
    cache_key = (
        resolved_name,
        thinking_enabled,
        reasoning_effort,
        model_config.use,
        id(model_config),
    )

    cached = _chat_model_instance_cache.get(cache_key)
    if cached is not None:
        logger.debug("Chat model cache hit: %s (thinking=%s, effort=%s)", resolved_name, thinking_enabled, reasoning_effort)
        return cached

    logger.info("Chat model cache miss: %s (thinking=%s, effort=%s)", resolved_name, thinking_enabled, reasoning_effort)
    instance = create_chat_model(
        name=resolved_name,
        thinking_enabled=thinking_enabled,
        app_config=config,
        attach_tracing=False,
        **kwargs,
    )
    # Attach provider-safe multimodal wrapper before caching — normalisation
    # runs immediately before the httpx transport call, so there is no way
    # for a graph middle, flash-direct prep, or tool node to bypass it.
    _apply_multimodal_normalization_wrapper(instance, resolved_name)
    _chat_model_instance_cache[cache_key] = instance
    return instance
