"""Middleware to detect and break repetitive tool call loops.

P0 safety: prevents the agent from calling the same tool with the same
arguments indefinitely until the recursion limit kills the run.

Detection strategy:
  1. After each model response, hash the tool calls (name + normalized args).
  2. Track recent hashes in a sliding window scoped to
     ``(thread_id, run_id)``, so every run starts from zero: a previous run
     in the same thread can never push a fresh run straight into a hard
     stop on its first model call.
  3. If the same hash appears >= warn_threshold times **within the run**,
     queue a "you are repeating yourself — wrap up" warning for the current
     thread/run. The warning is **injected at the next model call** (in
     ``wrap_model_call``) as a ``HumanMessage`` appended to the message
     list, *after* all ToolMessage responses to the previous
     AIMessage(tool_calls).
  4. If it appears >= hard_limit times **within the run**, strip all
     tool_calls from the response so the agent is forced to produce a final
     text answer.

Cross-run repetition (the user pressed "continue" and the agent issues the
same call again) is a *soft* signal only: when the first tracked tool call of
a new run equals the last tracked hash of the previous run in the same
thread, a single hint message is injected and the run continues. A new run is
never force-stopped for work done by an earlier run.

Why the warning is injected at ``wrap_model_call`` instead of
``after_model``:

  ``after_model`` fires immediately after the model emits an
  ``AIMessage`` that may carry ``tool_calls``. The tools node has not
  run yet, so no matching ``ToolMessage`` exists in the history. Any
  message we add here lands *between* the assistant's tool_calls and
  their responses. OpenAI/Moonshot reject the next request with
  ``"tool_call_ids did not have response messages"`` because their
  validators require the assistant's tool_calls to be followed
  immediately by tool messages. Anthropic also disallows mid-stream
  ``SystemMessage``. By deferring the warning to ``wrap_model_call``,
  every prior ToolMessage is already present in the request's message
  list and the warning is appended at the end — pairing intact, no
  ``AIMessage`` semantics are mutated.

Queued warnings are intentionally transient. If a run ends before the
next model request drains a queued warning, ``after_agent`` drops it
instead of carrying it into a later invocation for the same thread. The
hard-stop path still forces termination when the configured safety limit
is reached.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import OrderedDict, defaultdict
from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import TYPE_CHECKING, override

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelCallResult, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime

if TYPE_CHECKING:
    from deerflow.config.loop_detection_config import LoopDetectionConfig

logger = logging.getLogger(__name__)

# Defaults — can be overridden via constructor
_DEFAULT_WARN_THRESHOLD = 3  # inject warning after 3 identical calls
_DEFAULT_HARD_LIMIT = 5  # force-stop after 5 identical calls
_DEFAULT_WINDOW_SIZE = 20  # track last N tool calls
_DEFAULT_MAX_TRACKED_THREADS = 100  # LRU eviction limit
_DEFAULT_TOOL_FREQ_WARN = 30  # warn after 30 calls to the same tool type
_DEFAULT_TOOL_FREQ_HARD_LIMIT = 50  # force-stop after 50 calls to the same tool type
_MAX_PENDING_WARNINGS_PER_RUN = 4


def _normalize_tool_call_args(raw_args: object) -> tuple[dict, str | None]:
    """Normalize tool call args to a dict plus an optional fallback key.

    Some providers serialize ``args`` as a JSON string instead of a dict.
    We defensively parse those cases so loop detection does not crash while
    still preserving a stable fallback key for non-dict payloads.
    """
    if isinstance(raw_args, dict):
        return raw_args, None

    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}, raw_args

        if isinstance(parsed, dict):
            return parsed, None
        return {}, json.dumps(parsed, sort_keys=True, default=str)

    if raw_args is None:
        return {}, None

    return {}, json.dumps(raw_args, sort_keys=True, default=str)


def _coerce_line_number(value: object) -> int | None:
    """Best-effort int conversion for optional line-number args."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _read_file_range_label(args: dict) -> str:
    """Describe the line range a ``read_file`` call actually requests.

    ``read_file`` only slices when both ``start_line`` and ``end_line`` are
    present; with one or zero bounds it reads the whole file. Keeping the real
    range in the normalized key means reading distinct ranges of one file is
    not counted as a repetition, while re-reading the exact same range still
    is.
    """
    start_line = _coerce_line_number(args.get("start_line"))
    end_line = _coerce_line_number(args.get("end_line"))
    if start_line is None or end_line is None:
        return "all"

    start_line, end_line = sorted((start_line, end_line))
    return f"{max(start_line, 1)}-{max(end_line, 1)}"


def _stable_tool_key(name: str, args: dict, fallback_key: str | None) -> str:
    """Derive a stable key from salient args without overfitting to noise."""
    if name == "read_file" and fallback_key is None:
        path = args.get("path") or ""
        # The requested range is part of the identity of the call: whole-file
        # reads and reads of different ranges must not collapse into one key.
        return f"path={path}:range={_read_file_range_label(args)}"

    # write_file / str_replace are content-sensitive: same path may be updated
    # with different payloads during iteration. Using only salient fields (path)
    # can collapse distinct calls, so we hash full args to reduce false positives.
    if name in {"write_file", "str_replace"}:
        if fallback_key is not None:
            return fallback_key
        return json.dumps(args, sort_keys=True, default=str)

    salient_fields = ("path", "url", "query", "command", "pattern", "glob", "cmd")
    stable_args = {field: args[field] for field in salient_fields if args.get(field) is not None}
    if stable_args:
        return json.dumps(stable_args, sort_keys=True, default=str)

    if fallback_key is not None:
        return fallback_key

    return json.dumps(args, sort_keys=True, default=str)


def _hash_tool_calls(tool_calls: list[dict]) -> str:
    """Deterministic hash of a set of tool calls (name + stable key).

    This is intended to be order-independent: the same multiset of tool calls
    should always produce the same hash, regardless of their input order.
    """
    # Normalize each tool call to a stable (name, key) structure.
    normalized: list[str] = []
    for tc in tool_calls:
        name = tc.get("name", "")
        args, fallback_key = _normalize_tool_call_args(tc.get("args", {}))
        key = _stable_tool_key(name, args, fallback_key)

        normalized.append(f"{name}:{key}")

    # Sort so permutations of the same multiset of calls yield the same ordering.
    normalized.sort()
    blob = json.dumps(normalized, sort_keys=True, default=str)
    return hashlib.md5(blob.encode()).hexdigest()[:12]


_MAX_LOGGED_KEY_CHARS = 160


def _describe_tool_calls(tool_calls: list[dict]) -> list[str]:
    """Return short, log-safe ``tool:key`` descriptions of the given calls.

    Only normalized keys are emitted — never raw args — so large payloads such
    as file contents cannot flood the logs, and each entry is truncated so one
    log line stays readable.
    """
    described: list[str] = []
    for tc in tool_calls:
        name = tc.get("name", "")
        args, fallback_key = _normalize_tool_call_args(tc.get("args", {}))
        key = _stable_tool_key(name, args, fallback_key)
        text = f"{name}:{key}"
        if len(text) > _MAX_LOGGED_KEY_CHARS:
            text = f"{text[:_MAX_LOGGED_KEY_CHARS]}…"
        described.append(text)
    return described


_WARNING_MSG = "[LOOP DETECTED] You are repeating the same tool calls. Stop calling tools and produce your final answer now. If you cannot complete the task, summarize what you accomplished so far."

_TOOL_FREQ_WARNING_MSG = (
    "[LOOP DETECTED] You have called {tool_name} {count} times without producing a final answer. Stop calling tools and produce your final answer now. If you cannot complete the task, summarize what you accomplished so far."
)

_HARD_STOP_PREFIX = "[FORCED STOP]"

_HARD_STOP_MSG = _HARD_STOP_PREFIX + " 检测到 {tool} 在同一文件/区间重复调用 {count} 次，已停止本轮以避免死循环。已完成的改动不会丢失——请不要重复同一个调用，换一种方式继续：读取其它区间或文件、更换工具，或直接用已有的结果作答。"

_TOOL_FREQ_HARD_STOP_MSG = _HARD_STOP_PREFIX + " 检测到 {tool_name} 本轮已调用 {count} 次，超过单工具安全上限，已停止本轮。已完成的改动不会丢失——请换一种方式继续，或直接用已有的结果作答。"

_CROSS_RUN_HINT_MSG = (
    "[LOOP HINT] This run started by repeating the last tool call of the previous run in this thread "
    "({tool} → {keys}, {consecutive_runs} consecutive runs). Do not keep repeating it: read a different range or file, "
    "switch tools, or answer with what you already have. Nothing was stopped — continue carefully."
)


class LoopDetectionMiddleware(AgentMiddleware[AgentState]):
    """Detects and breaks repetitive tool call loops.

    Threshold parameters are validated upstream by :class:`LoopDetectionConfig`;
    construct via :meth:`from_config` to ensure values pass Pydantic validation.

    Args:
        warn_threshold: Number of identical tool call sets before injecting
            a warning message. Default: 3.
        hard_limit: Number of identical tool call sets before stripping
            tool_calls entirely. Default: 5.
        window_size: Size of the sliding window for tracking calls within a
            single run. Default: 20.
        max_tracked_threads: Maximum number of run-scoped tracking entries to
            keep in memory before evicting the least recently used.
            Default: 100.
        tool_freq_warn: Number of calls to the same tool *type* (regardless
            of arguments) within the current run before injecting a
            frequency warning. Catches cross-file read loops that
            hash-based detection misses. Default: 30.
        tool_freq_hard_limit: Number of calls to the same tool type within
            the current run before forcing a stop. Default: 50.
        tool_freq_overrides: Per-tool overrides for frequency thresholds,
            keyed by tool name. Each value is a ``(warn, hard_limit)`` tuple
            that replaces ``tool_freq_warn`` / ``tool_freq_hard_limit`` for
            that specific tool. Tools not listed here fall back to the global
            thresholds. Useful for raising limits on intentionally
            high-frequency tools (e.g. ``bash`` in batch pipelines) without
            weakening protection on all other tools. Default: ``None``
            (no overrides).
    """

    def __init__(
        self,
        warn_threshold: int = _DEFAULT_WARN_THRESHOLD,
        hard_limit: int = _DEFAULT_HARD_LIMIT,
        window_size: int = _DEFAULT_WINDOW_SIZE,
        max_tracked_threads: int = _DEFAULT_MAX_TRACKED_THREADS,
        tool_freq_warn: int = _DEFAULT_TOOL_FREQ_WARN,
        tool_freq_hard_limit: int = _DEFAULT_TOOL_FREQ_HARD_LIMIT,
        tool_freq_overrides: dict[str, tuple[int, int]] | None = None,
    ):
        super().__init__()
        self.warn_threshold = warn_threshold
        self.hard_limit = hard_limit
        self.window_size = window_size
        self.max_tracked_threads = max_tracked_threads
        self.tool_freq_warn = tool_freq_warn
        self.tool_freq_hard_limit = tool_freq_hard_limit
        self._tool_freq_overrides: dict[str, tuple[int, int]] = tool_freq_overrides or {}
        self._lock = threading.Lock()
        # Hash windows are scoped to (thread_id, run_id) so a new run never
        # inherits the repetition count of earlier runs in the same thread. The
        # cached agent graph reuses this middleware instance across runs, so a
        # thread-only key let historical calls push a fresh run over the limit.
        # OrderedDict is used as a cheap LRU for runs that never reach
        # ``after_agent``.
        self._history: OrderedDict[tuple[str, str], list[str]] = OrderedDict()
        self._warned: dict[tuple[str, str], set[str]] = {}
        # thread_id -> (last tracked hash of the most recent finished run,
        # number of consecutive runs whose last hash matches it). Used for the
        # cross-run *soft* hint only; it can never force a stop.
        self._cross_run: OrderedDict[str, tuple[str, int]] = OrderedDict()
        # Per-tool-type counts are scoped to (thread_id, run_id): the cached
        # agent graph reuses this middleware instance across runs, so a
        # thread-only key would let earlier runs push a fresh run over the
        # limit. OrderedDict is used as a cheap LRU for abnormal runs that
        # never reach ``after_agent``.
        self._tool_freq: OrderedDict[tuple[str, str], dict[str, int]] = OrderedDict()
        self._tool_freq_warned: OrderedDict[tuple[str, str], set[str]] = OrderedDict()
        # Per-thread/run queue of warnings to inject at the next model call.
        # Populated by ``after_model`` (detection) and drained by
        # ``wrap_model_call`` (injection); see module docstring.
        self._pending_warnings: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._pending_warning_touch_order: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._max_pending_warning_keys = max(1, self.max_tracked_threads * 2)
        self._max_tool_freq_keys = max(1, self.max_tracked_threads * 2)

    @classmethod
    def from_config(cls, config: LoopDetectionConfig) -> LoopDetectionMiddleware:
        """Construct from a Pydantic-validated config, trusting its validation."""
        return cls(
            warn_threshold=config.warn_threshold,
            hard_limit=config.hard_limit,
            window_size=config.window_size,
            max_tracked_threads=config.max_tracked_threads,
            tool_freq_warn=config.tool_freq_warn,
            tool_freq_hard_limit=config.tool_freq_hard_limit,
            tool_freq_overrides={name: (o.warn, o.hard_limit) for name, o in config.tool_freq_overrides.items()},
        )

    def _get_thread_id(self, runtime: Runtime) -> str:
        """Extract thread_id from runtime context for per-thread tracking."""
        thread_id = runtime.context.get("thread_id") if runtime.context else None
        if thread_id:
            return str(thread_id)
        return "default"

    def _get_run_id(self, runtime: Runtime) -> str:
        """Extract run_id from runtime context for per-run warning scoping."""
        run_id = runtime.context.get("run_id") if runtime.context else None
        if run_id:
            return str(run_id)
        return "default"

    def _pending_key(self, runtime: Runtime) -> tuple[str, str]:
        """Return the pending-warning key for the current thread/run."""
        return self._get_thread_id(runtime), self._get_run_id(runtime)

    def _evict_if_needed(self, protected_key: tuple[str, str] | None = None) -> None:
        """Evict least recently used thread/run entries if over the limit.

        Must be called while holding self._lock.
        """
        while len(self._history) > self.max_tracked_threads:
            # Iteration order is oldest-first; never drop the entry that is
            # currently being updated.
            evicted_key = next((key for key in self._history if key != protected_key), None)
            if evicted_key is None:
                break
            del self._history[evicted_key]
            self._warned.pop(evicted_key, None)
            self._drop_tool_freq_key_locked(evicted_key)
            self._drop_pending_warning_key_locked(evicted_key)
            logger.debug(
                "Evicted loop tracking (thread_id=%s run_id=%s, LRU)",
                evicted_key[0],
                evicted_key[1],
            )

        while len(self._cross_run) > self.max_tracked_threads:
            evicted_thread, _ = self._cross_run.popitem(last=False)
            logger.debug("Evicted cross-run loop tracking (thread_id=%s, LRU)", evicted_thread)

    def _drop_tool_freq_key_locked(self, key: tuple[str, str]) -> None:
        """Drop per-run tool frequency bookkeeping for one thread/run key.

        Must be called while holding self._lock.
        """
        self._tool_freq.pop(key, None)
        self._tool_freq_warned.pop(key, None)

    def _prune_tool_freq_state_locked(self, protected_key: tuple[str, str]) -> None:
        """Cap run-scoped frequency state for runs that never reach after_agent.

        Must be called while holding self._lock.
        """
        overflow = len(self._tool_freq) - self._max_tool_freq_keys
        if overflow <= 0:
            return

        candidates = [key for key in self._tool_freq if key != protected_key]
        for key in candidates[:overflow]:
            self._drop_tool_freq_key_locked(key)

    def _drop_pending_warning_key_locked(self, key: tuple[str, str]) -> None:
        """Drop all pending-warning bookkeeping for one thread/run key.

        Must be called while holding self._lock.
        """
        self._pending_warnings.pop(key, None)
        self._pending_warning_touch_order.pop(key, None)

    def _touch_pending_warning_key_locked(self, key: tuple[str, str]) -> None:
        """Mark a pending-warning key as recently used.

        Must be called while holding self._lock.
        """
        self._pending_warning_touch_order[key] = None
        self._pending_warning_touch_order.move_to_end(key)

    def _prune_pending_warning_state_locked(self, protected_key: tuple[str, str]) -> None:
        """Cap pending-warning state across abnormal or concurrent runs.

        Must be called while holding self._lock.
        """
        overflow = len(self._pending_warning_touch_order) - self._max_pending_warning_keys
        if overflow <= 0:
            return

        candidates = [key for key in self._pending_warning_touch_order if key != protected_key]
        for key in candidates[:overflow]:
            self._drop_pending_warning_key_locked(key)

    def _queue_pending_warning(self, runtime: Runtime, warning: str) -> None:
        """Queue one transient warning for the current thread/run with caps."""
        pending_key = self._pending_key(runtime)
        with self._lock:
            warnings = self._pending_warnings[pending_key]
            if warning not in warnings:
                warnings.append(warning)
            if len(warnings) > _MAX_PENDING_WARNINGS_PER_RUN:
                del warnings[: len(warnings) - _MAX_PENDING_WARNINGS_PER_RUN]
            self._touch_pending_warning_key_locked(pending_key)
            self._prune_pending_warning_state_locked(protected_key=pending_key)

    def _track_and_check(self, state: AgentState, runtime: Runtime) -> tuple[str | None, bool]:
        """Track tool calls and check for loops.

        Two detection layers, both scoped to the *current run*:
          1. **Hash-based**: catches identical tool call sets repeated inside
             this run. Repeating a call that an earlier run already made only
             produces a soft hint, never a stop.
          2. **Frequency-based**: catches the same *tool type* being called
             many times with varying arguments (e.g. ``read_file`` on 40
             different files).

        Returns:
            (warning_message_or_none, should_hard_stop)
        """
        messages = state.get("messages", [])
        if not messages:
            return None, False

        last_msg = messages[-1]
        if getattr(last_msg, "type", None) != "ai":
            return None, False

        tool_calls = getattr(last_msg, "tool_calls", None)
        if not tool_calls:
            return None, False

        thread_id = self._get_thread_id(runtime)
        run_id = self._get_run_id(runtime)
        run_key = (thread_id, run_id)
        call_hash = _hash_tool_calls(tool_calls)
        tool_names = [tc.get("name", "?") for tc in tool_calls]
        described_keys = _describe_tool_calls(tool_calls)

        warning: str | None = None
        hard_stop_msg: str | None = None
        cross_run_hint: str | None = None

        with self._lock:
            # Touch / create the run-scoped entry (move to end for LRU).
            history = self._history.get(run_key)
            if history is None:
                history = []
                self._history[run_key] = history
            self._history.move_to_end(run_key)

            history.append(call_hash)
            if len(history) > self.window_size:
                history[:] = history[-self.window_size :]
            self._evict_if_needed(protected_key=run_key)

            warned_hashes = self._warned.get(run_key)
            if warned_hashes is not None:
                warned_hashes.intersection_update(history)
                if not warned_hashes:
                    self._warned.pop(run_key, None)

            count = history.count(call_hash)
            is_first_call_of_run = len(history) == 1

            # --- Layer 1: hash-based (identical call sets, this run only) ---
            if count >= self.hard_limit:
                logger.error(
                    "Loop hard limit reached — forcing stop (thread_id=%s run_id=%s count=%s call_hash=%s tools=%s keys=%s)",
                    thread_id,
                    run_id,
                    count,
                    call_hash,
                    tool_names,
                    described_keys,
                    extra={
                        "thread_id": thread_id,
                        "run_id": run_id,
                        "call_hash": call_hash,
                        "count": count,
                        "tools": tool_names,
                        "keys": described_keys,
                    },
                )
                hard_stop_msg = self._build_hard_stop_message(tool_names, count)
            else:
                if count >= self.warn_threshold:
                    warned = self._warned.setdefault(run_key, set())
                    if call_hash not in warned:
                        warned.add(call_hash)
                        logger.warning(
                            "Repetitive tool calls detected — injecting warning (thread_id=%s run_id=%s count=%s call_hash=%s tools=%s keys=%s)",
                            thread_id,
                            run_id,
                            count,
                            call_hash,
                            tool_names,
                            described_keys,
                            extra={
                                "thread_id": thread_id,
                                "run_id": run_id,
                                "call_hash": call_hash,
                                "count": count,
                                "tools": tool_names,
                                "keys": described_keys,
                            },
                        )
                        warning = _WARNING_MSG

                # Cross-run repetition: the run opened with the same call the
                # previous run ended on. Soft hint only — never a stop, and the
                # call is still counted for Layer 2 below.
                if warning is None and is_first_call_of_run:
                    cross_run = self._cross_run.get(thread_id)
                    if cross_run is not None and cross_run[0] == call_hash:
                        consecutive_runs = cross_run[1] + 1
                        cross_run_hint = _CROSS_RUN_HINT_MSG.format(
                            tool=", ".join(dict.fromkeys(tool_names)),
                            keys=", ".join(described_keys),
                            consecutive_runs=consecutive_runs,
                        )
                        logger.warning(
                            "Cross-run repetition detected — injecting soft hint (thread_id=%s run_id=%s call_hash=%s tools=%s keys=%s consecutive_runs=%s)",
                            thread_id,
                            run_id,
                            call_hash,
                            tool_names,
                            described_keys,
                            consecutive_runs,
                            extra={
                                "thread_id": thread_id,
                                "run_id": run_id,
                                "call_hash": call_hash,
                                "tools": tool_names,
                                "keys": described_keys,
                                "consecutive_runs": consecutive_runs,
                            },
                        )

                if warning is None:
                    # --- Layer 2: per-tool-type frequency (scoped to this run) ---
                    freq_key = run_key
                    freq = self._tool_freq.get(freq_key)
                    if freq is None:
                        freq = {}
                        self._tool_freq[freq_key] = freq
                    warned_freq_tools = self._tool_freq_warned.get(freq_key)
                    if warned_freq_tools is None:
                        warned_freq_tools = set()
                        self._tool_freq_warned[freq_key] = warned_freq_tools
                    self._tool_freq.move_to_end(freq_key)
                    self._tool_freq_warned.move_to_end(freq_key)
                    self._prune_tool_freq_state_locked(protected_key=freq_key)

                    for tc in tool_calls:
                        name = tc.get("name", "")
                        if not name:
                            continue
                        freq[name] = freq.get(name, 0) + 1
                        tc_count = freq[name]

                        if name in self._tool_freq_overrides:
                            eff_warn, eff_hard = self._tool_freq_overrides[name]
                        else:
                            eff_warn, eff_hard = self.tool_freq_warn, self.tool_freq_hard_limit

                        if tc_count >= eff_hard:
                            logger.error(
                                "Tool frequency hard limit reached — forcing stop (thread_id=%s run_id=%s tool_name=%s count=%s)",
                                thread_id,
                                run_id,
                                name,
                                tc_count,
                                extra={
                                    "thread_id": thread_id,
                                    "run_id": run_id,
                                    "tool_name": name,
                                    "count": tc_count,
                                },
                            )
                            hard_stop_msg = _TOOL_FREQ_HARD_STOP_MSG.format(tool_name=name, count=tc_count)
                            break

                        if tc_count >= eff_warn:
                            if name not in warned_freq_tools:
                                warned_freq_tools.add(name)
                                logger.warning(
                                    "Tool frequency warning — too many calls to same tool type",
                                    extra={
                                        "thread_id": thread_id,
                                        "run_id": run_id,
                                        "tool_name": name,
                                        "count": tc_count,
                                    },
                                )
                                warning = _TOOL_FREQ_WARNING_MSG.format(tool_name=name, count=tc_count)
                                break

        if cross_run_hint:
            self._queue_pending_warning(runtime, cross_run_hint)

        if hard_stop_msg:
            return hard_stop_msg, True
        return warning, False

    @staticmethod
    def _append_text(content: str | list | None, text: str) -> str | list:
        """Append *text* to AIMessage content, handling str, list, and None.

        When content is a list of content blocks (e.g. Anthropic thinking mode),
        we append a new ``{"type": "text", ...}`` block instead of concatenating
        a string to a list, which would raise ``TypeError``.
        """
        if content is None:
            return text
        if isinstance(content, list):
            return [*content, {"type": "text", "text": f"\n\n{text}"}]
        if isinstance(content, str):
            return content + f"\n\n{text}"
        # Fallback: coerce unexpected types to str to avoid TypeError
        return str(content) + f"\n\n{text}"

    @staticmethod
    def _build_hard_stop_update(last_msg, content: str | list) -> dict:
        """Clear tool-call metadata so forced-stop messages serialize as plain assistant text."""
        update = {
            "tool_calls": [],
            "content": content,
        }

        additional_kwargs = dict(getattr(last_msg, "additional_kwargs", {}) or {})
        for key in ("tool_calls", "function_call"):
            additional_kwargs.pop(key, None)
        update["additional_kwargs"] = additional_kwargs

        response_metadata = deepcopy(getattr(last_msg, "response_metadata", {}) or {})
        if response_metadata.get("finish_reason") == "tool_calls":
            response_metadata["finish_reason"] = "stop"
        update["response_metadata"] = response_metadata

        return update

    @staticmethod
    def _build_hard_stop_message(tool_names: list[str], count: int) -> str:
        """Build the user-facing forced-stop text (never empty)."""
        tools = ", ".join(dict.fromkeys(name for name in tool_names if name)) or "tool"
        return _HARD_STOP_MSG.format(tool=tools, count=count)

    def _apply(self, state: AgentState, runtime: Runtime) -> dict | None:
        warning, hard_stop = self._track_and_check(state, runtime)

        if hard_stop:
            # Strip tool_calls from the last AIMessage to force text output.
            # Once tool_calls are stripped, the AIMessage no longer requires
            # matching ToolMessage responses, so mutating it in place here
            # is safe for OpenAI/Moonshot pairing validators.
            messages = state.get("messages", [])
            last_msg = messages[-1]
            stop_msg = warning or _HARD_STOP_MSG.format(tool="tool", count=self.hard_limit)
            base_content = last_msg.content
            if isinstance(base_content, str) and not base_content.strip():
                # Avoid emitting a message that is only blank lines + the stop
                # notice: the stopped turn must carry readable text.
                content: str | list = stop_msg
            else:
                content = self._append_text(base_content, stop_msg)
            stripped_msg = last_msg.model_copy(update=self._build_hard_stop_update(last_msg, content))
            return {"messages": [stripped_msg]}

        if warning:
            # Defer injection to the next model call. We must NOT alter the
            # AIMessage(tool_calls=...) here (would put framework words in
            # the model's mouth, polluting downstream consumers like
            # MemoryMiddleware), nor insert a separate non-tool message
            # (would break OpenAI/Moonshot tool-call pairing because the
            # tools node has not produced ToolMessage responses yet). The
            # warning is delivered via ``wrap_model_call`` below.
            self._queue_pending_warning(runtime, warning)
            return None

        return None

    def _clear_other_run_pending_warnings(self, runtime: Runtime) -> None:
        """Drop stale pending warnings for previous runs in this thread."""
        thread_id, current_run_id = self._pending_key(runtime)
        with self._lock:
            for key in list(self._pending_warnings):
                if key[0] == thread_id and key[1] != current_run_id:
                    self._drop_pending_warning_key_locked(key)

    def _reset_current_run_tool_freq(self, runtime: Runtime) -> None:
        """Start the current run with a fresh per-tool frequency counter.

        Counters are keyed by ``(thread_id, run_id)`` already, but clearing the
        current key at run boundaries also covers run-id reuse, graph-cache
        hits after a resumed run, and abnormal exits that skip ``after_agent``
        for other runs.
        """
        freq_key = self._pending_key(runtime)
        with self._lock:
            self._drop_tool_freq_key_locked(freq_key)

    def _reset_current_run_hash_state(self, runtime: Runtime) -> None:
        """Start the current run with an empty hash window and warn set.

        The window is already keyed by ``(thread_id, run_id)``; clearing the
        current key at the run boundary also covers run-id reuse and graph
        re-entry so a new run always counts from zero.
        """
        run_key = self._pending_key(runtime)
        with self._lock:
            self._history.pop(run_key, None)
            self._warned.pop(run_key, None)

    def _finish_run(self, runtime: Runtime) -> None:
        """Drop all per-run state and remember the run's trailing hash.

        The trailing hash feeds the cross-run *soft* hint; it is kept per
        thread in an LRU-bounded map so memory cannot grow with the number of
        runs.
        """
        run_key = self._pending_key(runtime)
        thread_id = run_key[0]
        with self._lock:
            history = self._history.pop(run_key, None)
            self._warned.pop(run_key, None)
            self._drop_tool_freq_key_locked(run_key)
            self._drop_pending_warning_key_locked(run_key)

            if not history:
                # No tracked tool calls in this run means no loop to carry over.
                self._cross_run.pop(thread_id, None)
                return

            tail_hash = history[-1]
            previous = self._cross_run.get(thread_id)
            streak = previous[1] + 1 if previous is not None and previous[0] == tail_hash else 1
            self._cross_run[thread_id] = (tail_hash, streak)
            self._cross_run.move_to_end(thread_id)
            while len(self._cross_run) > self.max_tracked_threads:
                self._cross_run.popitem(last=False)

    @staticmethod
    def _format_warning_message(warnings: list[str]) -> str:
        """Merge pending warnings into one prompt message."""
        deduped = list(dict.fromkeys(warnings))
        return "\n\n".join(deduped)

    @override
    def before_agent(self, state: AgentState, runtime: Runtime) -> dict | None:
        # Runs on *every* graph invocation, not once per logical run: a resumed
        # run (checkpoint replay) re-enters here and the hash window is reset
        # again, so repetition counted before the resume is forgotten. That is
        # intentional — the reset only decides where counting restarts, and the
        # ``(thread_id, run_id)`` key still keeps separate runs isolated.
        self._clear_other_run_pending_warnings(runtime)
        self._reset_current_run_tool_freq(runtime)
        self._reset_current_run_hash_state(runtime)
        return None

    @override
    async def abefore_agent(self, state: AgentState, runtime: Runtime) -> dict | None:
        # Same unconditional reset as ``before_agent``, including the loss of
        # the window when a run resumes inside the same run id.
        self._clear_other_run_pending_warnings(runtime)
        self._reset_current_run_tool_freq(runtime)
        self._reset_current_run_hash_state(runtime)
        return None

    @override
    def after_model(self, state: AgentState, runtime: Runtime) -> dict | None:
        return self._apply(state, runtime)

    @override
    async def aafter_model(self, state: AgentState, runtime: Runtime) -> dict | None:
        return self._apply(state, runtime)

    @override
    def after_agent(self, state: AgentState, runtime: Runtime) -> dict | None:
        self._finish_run(runtime)
        return None

    @override
    async def aafter_agent(self, state: AgentState, runtime: Runtime) -> dict | None:
        self._finish_run(runtime)
        return None

    def _drain_pending_warnings(self, runtime: Runtime) -> list[str]:
        """Pop and return all queued warnings for *runtime*'s thread/run."""
        pending_key = self._pending_key(runtime)
        with self._lock:
            warnings = self._pending_warnings.pop(pending_key, [])
            self._pending_warning_touch_order.pop(pending_key, None)
        return warnings

    def _augment_request(self, request: ModelRequest) -> ModelRequest:
        """Append queued loop warnings (if any) to the outgoing message list.

        The warning is placed *after* every existing message, including the
        ToolMessage responses to the previous AIMessage(tool_calls). This
        keeps ``assistant tool_calls -> tool_messages`` pairing intact for
        OpenAI/Moonshot, avoids the Anthropic mid-stream SystemMessage
        restriction (we use HumanMessage), and never mutates an existing
        AIMessage.
        """
        warnings = self._drain_pending_warnings(request.runtime)
        if not warnings:
            return request
        new_messages = [
            *request.messages,
            HumanMessage(content=self._format_warning_message(warnings), name="loop_warning"),
        ]
        return request.override(messages=new_messages)

    @override
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelCallResult:
        return handler(self._augment_request(request))

    @override
    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        return await handler(self._augment_request(request))

    def reset(self, thread_id: str | None = None) -> None:
        """Clear tracking state. If thread_id given, clear only that thread."""
        with self._lock:
            if thread_id:
                for key in [k for k in self._history if k[0] == thread_id]:
                    del self._history[key]
                    self._warned.pop(key, None)
                for key in [k for k in self._tool_freq if k[0] == thread_id]:
                    self._drop_tool_freq_key_locked(key)
                for key in list(self._pending_warnings):
                    if key[0] == thread_id:
                        self._drop_pending_warning_key_locked(key)
                self._cross_run.pop(thread_id, None)
            else:
                self._history.clear()
                self._warned.clear()
                self._tool_freq.clear()
                self._tool_freq_warned.clear()
                self._pending_warnings.clear()
                self._pending_warning_touch_order.clear()
                self._cross_run.clear()
