"""In-memory stream bridge backed by an in-process event log."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from .base import END_SENTINEL, HEARTBEAT_SENTINEL, StreamBridge, StreamEvent

logger = logging.getLogger(__name__)

_DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 15.0
_DEFAULT_OVERFLOW_WARNING_WINDOW_SECONDS = 60.0
_DEFAULT_FINISHED_CAPACITY = 2000
_DEFAULT_FINISHED_TTL_SECONDS = 3600.0


def _resolve_heartbeat_interval(heartbeat_interval: float | None) -> float:
    """Resolve the heartbeat interval for a single subscription.

    An explicit ``heartbeat_interval`` always wins.  Otherwise the value comes
    from ``stream_bridge.heartbeat_interval_seconds`` in config.yaml (read via
    ``get_app_config()`` so a YAML edit is picked up on the next subscribe),
    falling back to 15s when the section or value is unavailable.  Imports are
    local to avoid a config <-> runtime import cycle.
    """
    if heartbeat_interval is not None:
        return float(heartbeat_interval)
    try:
        from deerflow.config.app_config import get_app_config

        config = get_app_config().stream_bridge
    except Exception:  # noqa: BLE001 - config problems must not break streaming
        return _DEFAULT_HEARTBEAT_INTERVAL_SECONDS
    if config is None:
        return _DEFAULT_HEARTBEAT_INTERVAL_SECONDS
    return float(config.heartbeat_interval_seconds)


@dataclass
class _RunStream:
    events: list[StreamEvent] = field(default_factory=list)
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)
    ended: bool = False
    start_offset: int = 0


@dataclass
class _OverflowWindow:
    started_at: float
    count: int
    latest_offset: int
    generation: int


class _OverflowWarningLimiter:
    """Rate-limit the per-run "fell behind retained buffer" warning.

    The first overflow in a window is logged immediately (WARN) so operators
    see the problem without waiting. Further overflows in the same window only
    update the counters. A timer closes the window and emits exactly one INFO
    summary with the total overflow count and latest offset, so suppressed
    occurrences are never silently lost.
    """

    def __init__(self, *, window_seconds: float = _DEFAULT_OVERFLOW_WARNING_WINDOW_SECONDS) -> None:
        self._window_seconds = max(0.001, float(window_seconds))
        self._windows: dict[str, _OverflowWindow] = {}
        self._generations: dict[str, int] = {}

    def record(self, run_id: str, offset: int) -> None:
        now = time.monotonic()
        window = self._windows.get(run_id)
        if window is None or now - window.started_at >= self._window_seconds:
            if window is not None:
                # The window timer has not fired yet (busy loop); flush it now
                # so its count is not lost before starting a new window.
                self._close_window(run_id, window)
            generation = self._generations.get(run_id, 0) + 1
            self._generations[run_id] = generation
            window = _OverflowWindow(
                started_at=now,
                count=0,
                latest_offset=offset,
                generation=generation,
            )
            self._windows[run_id] = window
            self._schedule_close(run_id, generation)
            logger.warning(
                "subscriber for run %s fell behind retained buffer; resuming from offset %s "
                "(overflow count=1 in %.0fs window; further overflows are summarized)",
                run_id,
                offset,
                self._window_seconds,
            )

        window.count += 1
        window.latest_offset = offset

    def _schedule_close(self, run_id: str, generation: int) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.call_later(self._window_seconds, self._close_if_current, run_id, generation)

    def _close_if_current(self, run_id: str, generation: int) -> None:
        window = self._windows.get(run_id)
        if window is None or window.generation != generation:
            return
        self._close_window(run_id, window)

    def _close_window(self, run_id: str, window: _OverflowWindow) -> None:
        if self._windows.get(run_id) is window:
            self._windows.pop(run_id, None)
        logger.info(
            "subscriber for run %s overflow summary: %d overflow(s) in %.0fs window, latest offset %s",
            run_id,
            window.count,
            self._window_seconds,
            window.latest_offset,
        )


class MemoryStreamBridge(StreamBridge):
    """Per-run in-memory event log implementation.

    Events are retained for a bounded time window per run so late subscribers
    and reconnecting clients can replay buffered events from ``Last-Event-ID``.
    """

    def __init__(
        self,
        *,
        queue_maxsize: int = 256,
        overflow_warning_window_seconds: float = _DEFAULT_OVERFLOW_WARNING_WINDOW_SECONDS,
        finished_capacity: int = _DEFAULT_FINISHED_CAPACITY,
        finished_ttl_seconds: float = _DEFAULT_FINISHED_TTL_SECONDS,
    ) -> None:
        self._maxsize = queue_maxsize
        self._streams: dict[str, _RunStream] = {}
        self._counters: dict[str, int] = {}
        self._overflow_limiter = _OverflowWarningLimiter(window_seconds=overflow_warning_window_seconds)
        self._finished_capacity = max(1, int(finished_capacity))
        self._finished_ttl_seconds = max(0.0, float(finished_ttl_seconds))
        # Tombstones for runs whose buffer has been released.  A late joiner
        # must be able to distinguish "already finished, nothing left to
        # replay" (immediate END) from "never started on this worker, wait for
        # a producer".  ``RunManager`` status cannot answer that: the worker
        # writes the terminal status *before* ``publish_end`` and ``cleanup``,
        # so status and event visibility are not atomic.
        self._finished: OrderedDict[str, float] = OrderedDict()

    # -- helpers ---------------------------------------------------------------

    def _mark_finished(self, run_id: str) -> None:
        now = time.monotonic()
        self._finished[run_id] = now
        self._finished.move_to_end(run_id)
        self._prune_finished(now)

    def _prune_finished(self, now: float) -> None:
        ttl = self._finished_ttl_seconds
        while self._finished:
            oldest_run_id, finished_at = next(iter(self._finished.items()))
            if ttl <= 0 or now - finished_at <= ttl:
                break
            self._finished.popitem(last=False)
        while len(self._finished) > self._finished_capacity:
            self._finished.popitem(last=False)

    def _is_finished(self, run_id: str) -> bool:
        finished_at = self._finished.get(run_id)
        if finished_at is None:
            return False
        if self._finished_ttl_seconds > 0 and time.monotonic() - finished_at > self._finished_ttl_seconds:
            self._finished.pop(run_id, None)
            return False
        return True

    def _get_or_create_stream(self, run_id: str) -> _RunStream:
        if run_id not in self._streams:
            self._streams[run_id] = _RunStream()
            self._counters[run_id] = 0
        return self._streams[run_id]

    def _next_id(self, run_id: str) -> str:
        self._counters[run_id] = self._counters.get(run_id, 0) + 1
        ts = int(time.time() * 1000)
        seq = self._counters[run_id] - 1
        return f"{ts}-{seq}"

    def _resolve_start_offset(self, stream: _RunStream, last_event_id: str | None) -> int:
        if last_event_id is None:
            return stream.start_offset

        for index, entry in enumerate(stream.events):
            if entry.id == last_event_id:
                return stream.start_offset + index + 1

        if stream.events:
            logger.warning(
                "last_event_id=%s not found in retained buffer; replaying from earliest retained event",
                last_event_id,
            )
        return stream.start_offset

    # -- StreamBridge API ------------------------------------------------------

    async def publish(self, run_id: str, event: str, data: Any) -> None:
        stream = self._get_or_create_stream(run_id)
        entry = StreamEvent(id=self._next_id(run_id), event=event, data=data)
        async with stream.condition:
            stream.events.append(entry)
            if len(stream.events) > self._maxsize:
                overflow = len(stream.events) - self._maxsize
                del stream.events[:overflow]
                stream.start_offset += overflow
            stream.condition.notify_all()

    async def publish_end(self, run_id: str) -> None:
        stream = self._get_or_create_stream(run_id)
        async with stream.condition:
            stream.ended = True
            stream.condition.notify_all()

    async def subscribe(
        self,
        run_id: str,
        *,
        last_event_id: str | None = None,
        heartbeat_interval: float | None = None,
    ) -> AsyncIterator[StreamEvent]:
        interval = _resolve_heartbeat_interval(heartbeat_interval)
        # Both facts are sampled without an ``await`` in between; ``cleanup``
        # likewise writes the tombstone before dropping the buffer, so a
        # subscriber can never observe "neither live nor finished".
        stream = self._streams.get(run_id)
        if stream is None and self._is_finished(run_id):
            # The run already ended and its buffer is gone: nothing can be
            # replayed, so close the stream instead of waiting forever.
            yield END_SENTINEL
            return
        if stream is None:
            # Unknown run (producer not started yet, or created on another
            # worker): keep waiting for events as before.
            stream = self._get_or_create_stream(run_id)
        async with stream.condition:
            next_offset = self._resolve_start_offset(stream, last_event_id)

        while True:
            async with stream.condition:
                if next_offset < stream.start_offset:
                    self._overflow_limiter.record(run_id, stream.start_offset)
                    next_offset = stream.start_offset

                local_index = next_offset - stream.start_offset
                if 0 <= local_index < len(stream.events):
                    entry = stream.events[local_index]
                    next_offset += 1
                elif stream.ended:
                    entry = END_SENTINEL
                else:
                    try:
                        await asyncio.wait_for(stream.condition.wait(), timeout=interval)
                    except TimeoutError:
                        entry = HEARTBEAT_SENTINEL
                    else:
                        continue

            if entry is END_SENTINEL:
                yield END_SENTINEL
                return
            yield entry

    async def cleanup(self, run_id: str, *, delay: float = 0) -> None:
        if delay > 0:
            await asyncio.sleep(delay)
        # Tombstone first, then drop the buffer, with no await in between: the
        # pair must be atomic with respect to ``subscribe``'s existence check.
        self._mark_finished(run_id)
        self._streams.pop(run_id, None)
        self._counters.pop(run_id, None)

    async def close(self) -> None:
        self._streams.clear()
        self._counters.clear()
        self._finished.clear()
