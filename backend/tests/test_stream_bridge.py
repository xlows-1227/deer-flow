"""Tests for the in-memory StreamBridge implementation."""

import asyncio
import json
import logging
import re

import anyio
import pytest

from deerflow.runtime import END_SENTINEL, HEARTBEAT_SENTINEL, MemoryStreamBridge, make_stream_bridge
from deerflow.runtime.stream_bridge import memory as memory_module

# ---------------------------------------------------------------------------
# Unit tests for MemoryStreamBridge
# ---------------------------------------------------------------------------


@pytest.fixture
def bridge() -> MemoryStreamBridge:
    return MemoryStreamBridge(queue_maxsize=256)


@pytest.mark.anyio
async def test_publish_subscribe(bridge: MemoryStreamBridge):
    """Three events followed by end should be received in order."""
    run_id = "run-1"

    await bridge.publish(run_id, "metadata", {"run_id": run_id})
    await bridge.publish(run_id, "values", {"messages": []})
    await bridge.publish(run_id, "updates", {"step": 1})
    await bridge.publish_end(run_id)

    received = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=1.0):
        received.append(entry)
        if entry is END_SENTINEL:
            break

    assert len(received) == 4
    assert received[0].event == "metadata"
    assert received[1].event == "values"
    assert received[2].event == "updates"
    assert received[3] is END_SENTINEL


@pytest.mark.anyio
async def test_heartbeat(bridge: MemoryStreamBridge):
    """When no events arrive within the heartbeat interval, yield a heartbeat."""
    run_id = "run-heartbeat"
    bridge._get_or_create_stream(run_id)  # ensure stream exists

    received = []

    async def consumer():
        async for entry in bridge.subscribe(run_id, heartbeat_interval=0.1):
            received.append(entry)
            if entry is HEARTBEAT_SENTINEL:
                break

    await asyncio.wait_for(consumer(), timeout=2.0)
    assert len(received) == 1
    assert received[0] is HEARTBEAT_SENTINEL


@pytest.mark.anyio
async def test_cleanup(bridge: MemoryStreamBridge):
    """After cleanup, the run's stream/event log is removed."""
    run_id = "run-cleanup"
    await bridge.publish(run_id, "test", {})
    assert run_id in bridge._streams

    await bridge.cleanup(run_id)
    assert run_id not in bridge._streams
    assert run_id not in bridge._counters


@pytest.mark.anyio
async def test_history_is_bounded():
    """Retained history should be bounded by queue_maxsize."""
    bridge = MemoryStreamBridge(queue_maxsize=1)
    run_id = "run-bp"

    await bridge.publish(run_id, "first", {})
    await bridge.publish(run_id, "second", {})
    await bridge.publish_end(run_id)

    received = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=1.0):
        received.append(entry)
        if entry is END_SENTINEL:
            break

    assert len(received) == 2
    assert received[0].event == "second"
    assert received[1] is END_SENTINEL


@pytest.mark.anyio
async def test_multiple_runs(bridge: MemoryStreamBridge):
    """Two different run_ids should not interfere with each other."""
    await bridge.publish("run-a", "event-a", {"a": 1})
    await bridge.publish("run-b", "event-b", {"b": 2})
    await bridge.publish_end("run-a")
    await bridge.publish_end("run-b")

    events_a = []
    async for entry in bridge.subscribe("run-a", heartbeat_interval=1.0):
        events_a.append(entry)
        if entry is END_SENTINEL:
            break

    events_b = []
    async for entry in bridge.subscribe("run-b", heartbeat_interval=1.0):
        events_b.append(entry)
        if entry is END_SENTINEL:
            break

    assert len(events_a) == 2
    assert events_a[0].event == "event-a"
    assert events_a[0].data == {"a": 1}

    assert len(events_b) == 2
    assert events_b[0].event == "event-b"
    assert events_b[0].data == {"b": 2}


@pytest.mark.anyio
async def test_event_id_format(bridge: MemoryStreamBridge):
    """Event IDs should use timestamp-sequence format."""
    run_id = "run-id-format"
    await bridge.publish(run_id, "test", {"key": "value"})
    await bridge.publish_end(run_id)

    received = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=1.0):
        received.append(entry)
        if entry is END_SENTINEL:
            break

    event = received[0]
    assert re.match(r"^\d+-\d+$", event.id), f"Expected timestamp-seq format, got {event.id}"


@pytest.mark.anyio
async def test_subscribe_replays_after_last_event_id(bridge: MemoryStreamBridge):
    """Reconnect should replay buffered events after the provided Last-Event-ID."""
    run_id = "run-replay"
    await bridge.publish(run_id, "metadata", {"run_id": run_id})
    await bridge.publish(run_id, "values", {"step": 1})
    await bridge.publish(run_id, "updates", {"step": 2})
    await bridge.publish_end(run_id)

    first_pass = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=1.0):
        first_pass.append(entry)
        if entry is END_SENTINEL:
            break

    received = []
    async for entry in bridge.subscribe(
        run_id,
        last_event_id=first_pass[0].id,
        heartbeat_interval=1.0,
    ):
        received.append(entry)
        if entry is END_SENTINEL:
            break

    assert [entry.event for entry in received[:-1]] == ["values", "updates"]
    assert received[-1] is END_SENTINEL


@pytest.mark.anyio
async def test_slow_subscriber_does_not_skip_after_buffer_trim():
    """A slow subscriber should continue from the correct absolute offset."""
    bridge = MemoryStreamBridge(queue_maxsize=2)
    run_id = "run-slow-subscriber"
    await bridge.publish(run_id, "e1", {"step": 1})
    await bridge.publish(run_id, "e2", {"step": 2})

    stream = bridge._streams[run_id]
    e1_id = stream.events[0].id
    assert stream.start_offset == 0

    await bridge.publish(run_id, "e3", {"step": 3})  # trims e1
    assert stream.start_offset == 1
    assert [entry.event for entry in stream.events] == ["e2", "e3"]

    resumed_after_e1 = []
    async for entry in bridge.subscribe(
        run_id,
        last_event_id=e1_id,
        heartbeat_interval=1.0,
    ):
        resumed_after_e1.append(entry)
        if len(resumed_after_e1) == 2:
            break

    assert [entry.event for entry in resumed_after_e1] == ["e2", "e3"]
    e2_id = resumed_after_e1[0].id

    await bridge.publish_end(run_id)

    received = []
    async for entry in bridge.subscribe(
        run_id,
        last_event_id=e2_id,
        heartbeat_interval=1.0,
    ):
        received.append(entry)
        if entry is END_SENTINEL:
            break

    assert [entry.event for entry in received[:-1]] == ["e3"]
    assert received[-1] is END_SENTINEL


# ---------------------------------------------------------------------------
# Stream termination tests
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_publish_end_terminates_even_when_history_is_full():
    """publish_end() should terminate subscribers without mutating retained history."""
    bridge = MemoryStreamBridge(queue_maxsize=2)
    run_id = "run-end-history-full"

    await bridge.publish(run_id, "event-1", {"n": 1})
    await bridge.publish(run_id, "event-2", {"n": 2})
    stream = bridge._streams[run_id]
    assert [entry.event for entry in stream.events] == ["event-1", "event-2"]

    await bridge.publish_end(run_id)
    assert [entry.event for entry in stream.events] == ["event-1", "event-2"]

    events = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=0.1):
        events.append(entry)
        if entry is END_SENTINEL:
            break

    assert [entry.event for entry in events[:-1]] == ["event-1", "event-2"]
    assert events[-1] is END_SENTINEL


@pytest.mark.anyio
async def test_publish_end_without_history_yields_end_immediately():
    """Subscribers should still receive END when a run completes without events."""
    bridge = MemoryStreamBridge(queue_maxsize=2)
    run_id = "run-end-empty"
    await bridge.publish_end(run_id)

    events = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=0.1):
        events.append(entry)
        if entry is END_SENTINEL:
            break

    assert len(events) == 1
    assert events[0] is END_SENTINEL


@pytest.mark.anyio
async def test_publish_end_preserves_history_when_space_available():
    """When history has spare capacity, publish_end should preserve prior events."""
    bridge = MemoryStreamBridge(queue_maxsize=10)
    run_id = "run-no-evict"

    await bridge.publish(run_id, "event-1", {"n": 1})
    await bridge.publish(run_id, "event-2", {"n": 2})
    await bridge.publish_end(run_id)

    events = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=0.1):
        events.append(entry)
        if entry is END_SENTINEL:
            break

    # All events plus END should be present
    assert len(events) == 3
    assert events[0].event == "event-1"
    assert events[1].event == "event-2"
    assert events[2] is END_SENTINEL


@pytest.mark.anyio
async def test_concurrent_tasks_end_sentinel():
    """Multiple concurrent producer/consumer pairs should all terminate properly.

    Simulates the production scenario where multiple runs share a single
    bridge instance — each must receive its own END sentinel.
    """
    bridge = MemoryStreamBridge(queue_maxsize=4)
    num_runs = 4

    async def producer(run_id: str):
        for i in range(10):  # More events than queue capacity
            await bridge.publish(run_id, f"event-{i}", {"i": i})
        await bridge.publish_end(run_id)

    async def consumer(run_id: str) -> list:
        events = []
        async for entry in bridge.subscribe(run_id, heartbeat_interval=0.1):
            events.append(entry)
            if entry is END_SENTINEL:
                return events
        return events  # pragma: no cover

    run_ids = [f"concurrent-{i}" for i in range(num_runs)]
    results: dict[str, list] = {}

    async def consume_into(run_id: str) -> None:
        results[run_id] = await consumer(run_id)

    with anyio.fail_after(10):
        async with anyio.create_task_group() as task_group:
            for run_id in run_ids:
                task_group.start_soon(consume_into, run_id)
            await anyio.sleep(0)
            for run_id in run_ids:
                task_group.start_soon(producer, run_id)

    for run_id in run_ids:
        events = results[run_id]
        assert events[-1] is END_SENTINEL, f"Run {run_id} did not receive END sentinel"


# ---------------------------------------------------------------------------
# Factory tests
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_make_stream_bridge_defaults():
    """make_stream_bridge() with no config yields a MemoryStreamBridge."""
    async with make_stream_bridge() as bridge:
        assert isinstance(bridge, MemoryStreamBridge)


# ---------------------------------------------------------------------------
# Configurable heartbeat interval
# ---------------------------------------------------------------------------


def _app_config_with_heartbeat(value: float | None):
    """Build a minimal AppConfig stand-in exposing ``stream_bridge``."""
    from types import SimpleNamespace

    from deerflow.config.stream_bridge_config import StreamBridgeConfig

    if value is None:
        return SimpleNamespace(stream_bridge=None)
    return SimpleNamespace(stream_bridge=StreamBridgeConfig(heartbeat_interval_seconds=value))


def test_heartbeat_interval_explicit_argument_wins(monkeypatch):
    """An explicit argument overrides the configured value."""
    monkeypatch.setattr("deerflow.config.app_config.get_app_config", lambda: _app_config_with_heartbeat(30.0))

    assert memory_module._resolve_heartbeat_interval(7.5) == 7.5


def test_heartbeat_interval_defaults_to_15_without_config(monkeypatch):
    """No ``stream_bridge`` section falls back to the 15s default."""
    monkeypatch.setattr("deerflow.config.app_config.get_app_config", lambda: _app_config_with_heartbeat(None))

    assert memory_module._resolve_heartbeat_interval(None) == 15.0


def test_heartbeat_interval_defaults_to_15_when_config_load_fails(monkeypatch):
    """A broken config must never break streaming."""

    def _boom():
        raise RuntimeError("config exploded")

    monkeypatch.setattr("deerflow.config.app_config.get_app_config", _boom)

    assert memory_module._resolve_heartbeat_interval(None) == 15.0


def test_heartbeat_interval_uses_configured_value(monkeypatch):
    """The configured value is used when no explicit argument is given."""
    monkeypatch.setattr("deerflow.config.app_config.get_app_config", lambda: _app_config_with_heartbeat(42.0))

    assert memory_module._resolve_heartbeat_interval(None) == 42.0


@pytest.mark.parametrize("bad_value", [0, -1, 4, 61])
def test_stream_bridge_config_rejects_out_of_range_heartbeat(bad_value):
    """Values outside 5-60 seconds are rejected at config load time."""
    from pydantic import ValidationError

    from deerflow.config.stream_bridge_config import StreamBridgeConfig

    with pytest.raises(ValidationError):
        StreamBridgeConfig(heartbeat_interval_seconds=bad_value)


@pytest.mark.parametrize("ok_value", [5, 60])
def test_stream_bridge_config_accepts_heartbeat_range_bounds(ok_value):
    from deerflow.config.stream_bridge_config import StreamBridgeConfig

    assert StreamBridgeConfig(heartbeat_interval_seconds=ok_value).heartbeat_interval_seconds == ok_value


@pytest.mark.anyio
async def test_subscribe_uses_resolved_interval(bridge: MemoryStreamBridge, monkeypatch):
    """subscribe() without an explicit interval must use the resolved value."""
    run_id = "run-resolved"
    bridge._get_or_create_stream(run_id)
    monkeypatch.setattr(memory_module, "_resolve_heartbeat_interval", lambda _: 0.05)

    async def consumer() -> bool:
        async for entry in bridge.subscribe(run_id):
            if entry is HEARTBEAT_SENTINEL:
                return True
        return False  # pragma: no cover

    assert await asyncio.wait_for(consumer(), timeout=2.0) is True


# ---------------------------------------------------------------------------
# Overflow warning rate limiting
# ---------------------------------------------------------------------------

_OVERFLOW_LOGGER = "deerflow.runtime.stream_bridge.memory"
_OVERFLOW_WINDOW_SECONDS = 0.2


def _overflow_messages(caplog, level: int) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == _OVERFLOW_LOGGER and record.levelno == level
    ]


@pytest.mark.anyio
async def test_overflow_warning_is_rate_limited_per_run(caplog):
    """100 overflows in one window yield one WARN plus one counted summary."""
    limiter = memory_module._OverflowWarningLimiter(window_seconds=_OVERFLOW_WINDOW_SECONDS)
    caplog.set_level(logging.INFO, logger=_OVERFLOW_LOGGER)

    for offset in range(100):
        limiter.record("run-1", offset)

    warnings = _overflow_messages(caplog, logging.WARNING)
    assert len(warnings) == 1
    assert "resuming from offset 0" in warnings[0]
    assert "overflow count=1" in warnings[0]

    await asyncio.sleep(_OVERFLOW_WINDOW_SECONDS * 3)

    summaries = _overflow_messages(caplog, logging.INFO)
    assert len(summaries) == 1
    assert "100 overflow(s)" in summaries[0]
    assert "latest offset 99" in summaries[0]


@pytest.mark.anyio
async def test_overflow_warning_counts_runs_independently(caplog):
    """Each run gets its own window, warning, and summary counts."""
    limiter = memory_module._OverflowWarningLimiter(window_seconds=_OVERFLOW_WINDOW_SECONDS)
    caplog.set_level(logging.INFO, logger=_OVERFLOW_LOGGER)

    for offset in range(5):
        limiter.record("run-a", offset)
    for offset in range(3):
        limiter.record("run-b", 100 + offset)

    assert len(_overflow_messages(caplog, logging.WARNING)) == 2

    await asyncio.sleep(_OVERFLOW_WINDOW_SECONDS * 3)

    summaries = _overflow_messages(caplog, logging.INFO)
    assert len(summaries) == 2
    assert any("run-a overflow summary: 5 overflow(s)" in message and "latest offset 4" in message for message in summaries)
    assert any("run-b overflow summary: 3 overflow(s)" in message and "latest offset 102" in message for message in summaries)


@pytest.mark.anyio
async def test_overflow_warning_reenabled_after_window(caplog):
    """After a window closes, the next overflow is allowed to warn again."""
    limiter = memory_module._OverflowWarningLimiter(window_seconds=_OVERFLOW_WINDOW_SECONDS)
    caplog.set_level(logging.INFO, logger=_OVERFLOW_LOGGER)

    limiter.record("run-1", 1)
    limiter.record("run-1", 2)
    assert len(_overflow_messages(caplog, logging.WARNING)) == 1

    await asyncio.sleep(_OVERFLOW_WINDOW_SECONDS * 3)
    assert len(_overflow_messages(caplog, logging.INFO)) == 1

    limiter.record("run-1", 3)
    assert len(_overflow_messages(caplog, logging.WARNING)) == 2

    await asyncio.sleep(_OVERFLOW_WINDOW_SECONDS * 3)
    summaries = _overflow_messages(caplog, logging.INFO)
    assert len(summaries) == 2
    assert "1 overflow(s)" in summaries[-1]
    assert "latest offset 3" in summaries[-1]


# ---------------------------------------------------------------------------
# Finished-run tombstones
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_cleanup_writes_tombstone_before_dropping_stream(bridge: MemoryStreamBridge):
    """cleanup() must record the tombstone and release the buffer."""
    run_id = "run-tombstone-written"
    await bridge.publish(run_id, "values", {"step": 1})

    await bridge.cleanup(run_id)

    assert run_id not in bridge._streams
    assert run_id not in bridge._counters
    assert bridge._is_finished(run_id) is True


@pytest.mark.anyio
async def test_subscribe_after_cleanup_yields_end_immediately(bridge: MemoryStreamBridge):
    """A joiner arriving after cleanup gets one END frame instead of hanging."""
    run_id = "run-ended-and-released"
    await bridge.publish(run_id, "values", {"step": 1})
    await bridge.publish_end(run_id)
    await bridge.cleanup(run_id)

    received = []

    async def consume() -> None:
        async for entry in bridge.subscribe(run_id, heartbeat_interval=30.0):
            received.append(entry)

    await asyncio.wait_for(consume(), timeout=1.0)

    assert received == [END_SENTINEL]


@pytest.mark.anyio
async def test_subscribe_unknown_run_still_waits_for_producer(bridge: MemoryStreamBridge):
    """A run that never existed on this worker must keep waiting, not END."""
    run_id = "run-never-seen"
    received = []

    async def consume() -> None:
        async for entry in bridge.subscribe(run_id, heartbeat_interval=0.05):
            received.append(entry)
            if entry is END_SENTINEL:
                return

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.12)
    assert task.done() is False, "unknown run must wait for a producer"
    assert all(entry is HEARTBEAT_SENTINEL for entry in received)

    await bridge.publish(run_id, "values", {"step": 1})
    await bridge.publish_end(run_id)
    await asyncio.wait_for(task, timeout=2.0)

    assert received[-1] is END_SENTINEL
    assert [entry.event for entry in received[:-1] if entry is not HEARTBEAT_SENTINEL] == ["values"]


@pytest.mark.anyio
async def test_retained_stream_replays_before_end_then_tombstone_ends(bridge: MemoryStreamBridge):
    """The 60s retention window still replays; only cleanup switches to END."""
    run_id = "run-retained-then-tombstoned"
    await bridge.publish(run_id, "metadata", {"run_id": run_id})
    await bridge.publish(run_id, "values", {"step": 1})
    await bridge.publish_end(run_id)

    retained = []
    async for entry in bridge.subscribe(run_id, heartbeat_interval=1.0):
        retained.append(entry)
    assert [entry.event for entry in retained[:-1]] == ["metadata", "values"]
    assert retained[-1] is END_SENTINEL

    await bridge.cleanup(run_id)

    assert [entry async for entry in bridge.subscribe(run_id, heartbeat_interval=30.0)] == [END_SENTINEL]


@pytest.mark.anyio
async def test_cleanup_without_publish_end_still_writes_tombstone(bridge: MemoryStreamBridge):
    """cleanup() alone (worker died mid-run) must still terminate late joiners."""
    run_id = "run-cleanup-without-end"
    await bridge.publish(run_id, "values", {"step": 1})

    await bridge.cleanup(run_id)

    assert [entry async for entry in bridge.subscribe(run_id, heartbeat_interval=30.0)] == [END_SENTINEL]


@pytest.mark.anyio
async def test_tombstone_capacity_is_fifo_bounded():
    """At most ``finished_capacity`` tombstones are retained, oldest first out."""
    bridge = MemoryStreamBridge(finished_capacity=2)

    for run_id in ("run-1", "run-2", "run-3"):
        await bridge.cleanup(run_id)

    assert len(bridge._finished) == 2
    assert bridge._is_finished("run-1") is False
    assert bridge._is_finished("run-2") is True
    assert bridge._is_finished("run-3") is True


@pytest.mark.anyio
async def test_tombstone_expires_after_ttl():
    """A tombstone older than the TTL no longer short-circuits subscribe()."""
    bridge = MemoryStreamBridge(finished_ttl_seconds=0.05)
    run_id = "run-tombstone-ttl"

    await bridge.cleanup(run_id)
    assert bridge._is_finished(run_id) is True

    await asyncio.sleep(0.1)

    assert bridge._is_finished(run_id) is False
    assert run_id not in bridge._finished

    async def consume() -> None:
        async for entry in bridge.subscribe(run_id, heartbeat_interval=0.05):
            if entry is END_SENTINEL:
                return

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(consume(), timeout=0.3)


# ---------------------------------------------------------------------------
# SSE frames produced by the gateway for a finished run
# ---------------------------------------------------------------------------

_END_FRAME_KEYS = {"run_id", "thread_id", "status"}


class _FakeRequest:
    """Minimal ``Request`` stand-in for ``sse_consumer``."""

    def __init__(self, headers: dict[str, str] | None = None) -> None:
        self.headers = dict(headers or {})

    async def is_disconnected(self) -> bool:
        return False


def _parse_frame(frame: str) -> tuple[str | None, object, str | None]:
    event = data = event_id = None
    for line in frame.splitlines():
        if line.startswith("event: "):
            event = line[len("event: ") :]
        elif line.startswith("data: "):
            data = json.loads(line[len("data: ") :])
        elif line.startswith("id: "):
            event_id = line[len("id: ") :]
    return event, data, event_id


async def _collect_frames(consumer) -> list[str]:
    return [frame async for frame in consumer]


async def _released_run(bridge, run_manager, *, thread_id: str = "thread-sse-end"):
    """Create a run that already ended and whose bridge buffer was released."""
    from deerflow.runtime import RunStatus

    record = await run_manager.create(thread_id)
    await run_manager.set_status(record.run_id, RunStatus.success)
    await bridge.publish(record.run_id, "values", {"step": 1})
    await bridge.publish_end(record.run_id)
    await bridge.cleanup(record.run_id)
    return record


@pytest.mark.anyio
async def test_sse_consumer_emits_single_end_frame_for_released_run():
    """Joining a cleaned-up run closes the stream with exactly one end frame."""
    from app.gateway.services import sse_consumer
    from deerflow.runtime import MemoryStreamBridge, RunManager

    bridge = MemoryStreamBridge()
    run_manager = RunManager()
    record = await _released_run(bridge, run_manager)

    frames = await asyncio.wait_for(
        _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
        timeout=2.0,
    )

    assert len(frames) == 1
    assert frames[0].startswith("event: end")
    assert "heartbeat" not in frames[0]


@pytest.mark.anyio
async def test_sse_consumer_end_frame_carries_diagnostics():
    """The end payload is diagnostic metadata, not a routing signal."""
    from app.gateway.services import sse_consumer
    from deerflow.runtime import MemoryStreamBridge, RunManager

    bridge = MemoryStreamBridge()
    run_manager = RunManager()
    record = await _released_run(bridge, run_manager, thread_id="thread-diag")

    frames = await asyncio.wait_for(
        _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
        timeout=2.0,
    )

    event, data, _event_id = _parse_frame(frames[0])
    assert event == "end"
    assert set(data) == _END_FRAME_KEYS
    assert data["run_id"] == record.run_id
    assert data["thread_id"] == "thread-diag"
    assert data["status"] == "success"


@pytest.mark.anyio
async def test_sse_consumer_replays_frames_and_resumes_from_last_event_id():
    """Retained buffers replay fully; Last-Event-ID resumes without gaps or dupes."""
    from app.gateway.services import sse_consumer
    from deerflow.runtime import MemoryStreamBridge, RunManager, RunStatus

    bridge = MemoryStreamBridge()
    run_manager = RunManager()
    record = await run_manager.create("thread-replay")
    await run_manager.set_status(record.run_id, RunStatus.success)
    await bridge.publish(record.run_id, "metadata", {"run_id": record.run_id})
    await bridge.publish(record.run_id, "values", {"step": 1})
    await bridge.publish(record.run_id, "updates", {"step": 2})
    await bridge.publish_end(record.run_id)

    frames = await asyncio.wait_for(
        _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
        timeout=2.0,
    )
    parsed = [_parse_frame(frame) for frame in frames]

    assert [event for event, _data, _id in parsed] == ["metadata", "values", "updates", "end"]
    assert all(event_id for _event, _data, event_id in parsed[:3])
    assert parsed[3][2] is None

    resumed = await asyncio.wait_for(
        _collect_frames(sse_consumer(bridge, record, _FakeRequest({"Last-Event-ID": parsed[1][2]}), run_manager)),
        timeout=2.0,
    )
    resumed_parsed = [_parse_frame(frame) for frame in resumed]

    assert [event for event, _data, _id in resumed_parsed] == ["updates", "end"]
    assert resumed_parsed[0][2] == parsed[2][2]


@pytest.mark.anyio
async def test_sse_consumer_two_subscribers_receive_identical_frames():
    """Two joiners on the same finished run must observe the same frames."""
    from app.gateway.services import sse_consumer
    from deerflow.runtime import MemoryStreamBridge, RunManager, RunStatus

    bridge = MemoryStreamBridge()
    run_manager = RunManager()
    record = await run_manager.create("thread-concurrent")
    await run_manager.set_status(record.run_id, RunStatus.success)
    await bridge.publish(record.run_id, "metadata", {"run_id": record.run_id})
    await bridge.publish(record.run_id, "values", {"step": 1})
    await bridge.publish_end(record.run_id)

    first, second = await asyncio.wait_for(
        asyncio.gather(
            _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
            _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
        ),
        timeout=2.0,
    )

    assert len(first) == 3
    assert first == second


@pytest.mark.anyio
async def test_sse_consumer_never_ends_stream_based_on_record_status():
    """A terminal status alone must not close the stream while the run is live."""
    from app.gateway.services import sse_consumer
    from deerflow.runtime import MemoryStreamBridge, RunManager, RunStatus

    bridge = MemoryStreamBridge()
    run_manager = RunManager()
    record = await run_manager.create("thread-status-only")
    await run_manager.set_status(record.run_id, RunStatus.success)

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(
            _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
            timeout=0.3,
        )

    assert record.abort_event.is_set() is False


@pytest.mark.anyio
async def test_sse_consumer_does_not_cancel_run_that_already_finished():
    """on_disconnect=cancel must not abort a run whose status is already terminal."""
    from app.gateway.services import sse_consumer
    from deerflow.runtime import DisconnectMode, MemoryStreamBridge, RunManager, RunStatus

    bridge = MemoryStreamBridge()
    run_manager = RunManager()
    record = await run_manager.create("thread-no-cancel", on_disconnect=DisconnectMode.cancel)
    await run_manager.set_status(record.run_id, RunStatus.success)
    record.task = asyncio.create_task(asyncio.Event().wait())
    await bridge.publish(record.run_id, "values", {"step": 1})
    await bridge.publish_end(record.run_id)
    await bridge.cleanup(record.run_id)

    try:
        frames = await asyncio.wait_for(
            _collect_frames(sse_consumer(bridge, record, _FakeRequest(), run_manager)),
            timeout=2.0,
        )

        assert len(frames) == 1
        assert record.abort_event.is_set() is False
        assert record.task.cancelled() is False
    finally:
        if not record.task.done():
            record.task.cancel()


