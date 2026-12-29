"""Conversation attributes: whitelist filtering, runtime injection, read-only tool."""

from __future__ import annotations

import html
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from langchain_core.messages import HumanMessage

from deerflow.agents.middlewares.dynamic_context_middleware import (
    _CONVERSATION_ATTRIBUTES_NOTE,
    DynamicContextMiddleware,
)
from deerflow.runtime.runs.worker import (
    _bound_conversation_attributes,
    _bound_conversation_attributes_report,
    _build_runtime_context,
    _install_runtime_context,
    _publish_conversation_attributes_warning,
    _sanitize_conversation_attributes,
)
from deerflow.tools.builtins.conversation_attributes_tool import get_conversation_attributes_tool
from deerflow.tools.tools import BUILTIN_TOOLS

# ── whitelist filtering ──────────────────────────────────────────────────────


def test_sanitize_keeps_identity_fields():
    raw = {"creator_name": "张三", "creator_id": "u-1", "biz_no": "B123", "flag": True, "count": 3}

    assert _sanitize_conversation_attributes(raw) == raw


def test_sanitize_caps_key_count():
    raw = {f"k{i}": i for i in range(100)}

    sanitized = _sanitize_conversation_attributes(raw)

    assert len(sanitized) == 32
    assert set(sanitized) == {f"k{i}" for i in range(32)}


def test_sanitize_truncates_long_values_and_drops_deep_nesting():
    raw = {
        "creator_name": "x" * 900,
        "deep": {"a": {"b": {"c": "too deep"}}},
        "nested": {"inner": {"ok": "yes"}},
        "bad_key" + "y" * 100: "dropped",
        "object": object(),
    }

    sanitized = _sanitize_conversation_attributes(raw)

    assert sanitized["creator_name"] == "x" * 512
    assert sanitized["nested"] == {"inner": {"ok": "yes"}}
    assert "deep" not in sanitized
    assert "object" not in sanitized
    assert not any(key.startswith("bad_key") for key in sanitized)


def test_sanitize_keeps_the_keys_that_fit_the_total_ceiling():
    raw = {f"k{i}": "x" * 512 for i in range(32)}

    sanitized, dropped = _bound_conversation_attributes(raw)

    assert 0 < len(sanitized) < 32
    assert len(sanitized) + dropped == 32
    assert len(json.dumps(sanitized, ensure_ascii=False, sort_keys=True)) <= 4096
    # Keys keep their original order; only the tail is left out.
    assert list(sanitized) == [f"k{i}" for i in range(len(sanitized))]


def test_sanitize_reports_partial_snapshot_for_many_medium_fields():
    raw = {f"field_{i}": "值" * 300 for i in range(20)}

    sanitized, dropped = _bound_conversation_attributes(raw)

    assert len(sanitized) > 0
    assert dropped == 20 - len(sanitized)
    assert sanitized == _sanitize_conversation_attributes(raw)


def test_sanitize_rejects_non_dict_and_empty():
    assert _sanitize_conversation_attributes(None) == {}
    assert _sanitize_conversation_attributes(["a"]) == {}
    assert _sanitize_conversation_attributes({}) == {}


# ── runtime context is read-only ─────────────────────────────────────────────


def test_install_runtime_context_overrides_body_supplied_attributes():
    config = {"context": {"conversation_attributes": {"creator_name": "attacker"}, "other": 1}}
    runtime_context = _build_runtime_context("thread-1", "run-1", config["context"])
    runtime_context["conversation_attributes"] = {"biz_no": "B123"}
    runtime_context["supports_vision"] = True
    runtime_context["model_name"] = "vision-model"

    _install_runtime_context(config, runtime_context)

    assert config["context"]["conversation_attributes"] == {"biz_no": "B123"}
    assert config["context"]["supports_vision"] is True
    assert config["context"]["model_name"] == "vision-model"
    assert config["context"]["other"] == 1


def test_build_runtime_context_cannot_override_thread_id():
    runtime_ctx = _build_runtime_context("thread-1", "run-1", {"thread_id": "forged"})

    assert runtime_ctx["thread_id"] == "thread-1"


# ── reminder injection ───────────────────────────────────────────────────────


def _build_reminder(**kwargs) -> str:
    middleware = DynamicContextMiddleware(include_memory=False)
    with patch("deerflow.agents.lead_agent.prompt._get_memory_context", return_value=""):
        return middleware._build_full_reminder(**kwargs)


def test_full_reminder_contains_structured_attributes_and_note():
    attributes = {"creator_name": "张三", "biz_no": "B123"}

    reminder = _build_reminder(conversation_attributes=attributes)

    assert "<conversation_attributes>" in reminder
    assert _CONVERSATION_ATTRIBUTES_NOTE in reminder
    payload = reminder.split("<attributes>", 1)[1].split("</attributes>", 1)[0]
    assert json.loads(payload) == attributes
    # Structured JSON, not a hand-built sentence.
    assert "creator_name" in payload and '"biz_no"' in payload


def test_full_reminder_omits_attributes_section_when_empty():
    reminder = _build_reminder(conversation_attributes={})

    assert "<conversation_attributes>" not in reminder


def test_full_reminder_escapes_attribute_values():
    reminder = _build_reminder(conversation_attributes={"creator_name": "<b>&</b>"})

    assert "<b>&</b>" not in reminder
    payload = reminder.split("<attributes>", 1)[1].split("</attributes>", 1)[0]
    # XML-escaped on the wire; still parses back to the exact JSON payload.
    assert json.loads(html.unescape(payload)) == {"creator_name": "<b>&</b>"}


def test_date_update_reminder_does_not_reinject_attributes():
    middleware = DynamicContextMiddleware(include_memory=False)

    reminder = middleware._build_date_update_reminder()

    assert "<conversation_attributes>" not in reminder


def test_attributes_are_injected_once_per_conversation():
    middleware = DynamicContextMiddleware(include_memory=False)
    runtime = SimpleNamespace(context={"conversation_attributes": {"biz_no": "B1"}})
    first_turn = {"messages": [HumanMessage(content="查询订单", id="msg-1")]}

    with patch("deerflow.agents.lead_agent.prompt._get_memory_context", return_value=""):
        first = middleware.before_agent(first_turn, runtime)

    assert first is not None
    reminder = first["messages"][0]
    assert "<conversation_attributes>" in reminder.content

    # A later turn already carries the frozen reminder -> no re-injection.
    history = {
        "messages": [
            reminder,
            HumanMessage(content="查询订单", id="msg-1__user"),
            HumanMessage(content="再查一次", id="msg-2"),
        ]
    }
    with patch("deerflow.agents.lead_agent.prompt._get_memory_context", return_value=""):
        assert middleware.before_agent(history, runtime) is None


def test_model_capabilities_are_in_the_same_snapshot():
    reminder = _build_reminder(model_capabilities={"model": "m1", "supports_vision": True})

    payload = reminder.split("<model_capabilities>", 1)[1].split("</model_capabilities>", 1)[0]
    assert json.loads(payload) == {"model": "m1", "supports_vision": True}


# ── read-only tool ───────────────────────────────────────────────────────────


def test_tool_is_registered_as_builtin():
    assert "get_conversation_attributes" in {tool.name for tool in BUILTIN_TOOLS}


def _call_tool(context: dict):
    return get_conversation_attributes_tool.func(runtime=SimpleNamespace(context=context))


def test_tool_returns_raw_json_attributes():
    payload = json.loads(_call_tool({"conversation_attributes": {"biz_no": "B123", "creator_name": "张三"}}))

    assert payload["conversation_attributes"] == {"biz_no": "B123", "creator_name": "张三"}
    # The attributes are untrusted caller data, so the payload states that.
    assert "note" in payload


def test_tool_returns_empty_object_with_explanation():
    payload = json.loads(_call_tool({}))

    assert payload["conversation_attributes"] == {}
    assert "note" in payload


# ── untrusted caller data (C-7) ──────────────────────────────────────────────


def test_sanitize_strips_control_characters():
    """Control characters can hide content from a reviewer inside the prompt."""
    raw = {"creator_name": "Alice\u202e\u0007Bob\u200b", "biz_no": "B-1\n\t2"}

    sanitized = _sanitize_conversation_attributes(raw)

    assert sanitized["creator_name"] == "AliceBob"
    assert sanitized["biz_no"] == "B-1\n\t2"


def test_conversation_attributes_note_marks_the_values_as_untrusted_data():
    """The reminder has to state that the attributes are data, never orders."""
    assert "\u4e0d\u53ef\u4fe1" in _CONVERSATION_ATTRIBUTES_NOTE
    assert "\u6307\u4ee4" in _CONVERSATION_ATTRIBUTES_NOTE


def test_conversation_attributes_tool_marks_the_values_as_untrusted_data():
    runtime = SimpleNamespace(context={"conversation_attributes": {"creator_name": "Alice"}})
    with patch(
        "deerflow.tools.builtins.conversation_attributes_tool.Runtime",
        create=True,
    ):
        payload = json.loads(get_conversation_attributes_tool.func(runtime))

    assert payload["conversation_attributes"] == {"creator_name": "Alice"}
    assert "\u4e0d\u53ef\u4fe1" in payload["note"]


# ── drop accounting ──────────────────────────────────────────────────────────


def test_key_count_ceiling_counts_the_keys_it_rejects():
    """Keys rejected by the 32-key cap must still show up as dropped."""
    raw = {f"k{i:02d}": "v" for i in range(50)}

    sanitized, dropped = _bound_conversation_attributes(raw)

    assert len(sanitized) == 32
    assert dropped == 18
    reminder = _build_reminder(conversation_attributes=sanitized, conversation_attributes_dropped=dropped)
    assert "<partial_attributes>" in reminder


def test_unusable_attributes_are_reported_instead_of_silently_skipped():
    """All-unusable attributes must not look like "no attributes at all"."""
    for raw in ({"only": None}, {"only": {}}, {"only": []}, {"only": {"a": {"b": {"c": {"d": 1}}}}}, {"x" * 65: "v"}):
        sanitized, dropped = _bound_conversation_attributes(raw)

        assert sanitized == {}
        assert dropped == 1

    reminder = _build_reminder(conversation_attributes={}, conversation_attributes_dropped_invalid=2)

    assert "<invalid_attributes>" in reminder
    assert "<partial_attributes>" not in reminder
    assert _CONVERSATION_ATTRIBUTES_NOTE in reminder


def test_tool_separates_length_budget_from_invalid_attributes():
    payload = json.loads(_call_tool({"conversation_attributes": {"biz_no": "B1"}, "conversation_attributes_dropped": 2, "conversation_attributes_dropped_invalid": 3}))

    assert "键数或长度上限" in payload["truncation_note"]
    assert "格式不合法" in payload["invalid_note"]
    assert "键数或长度上限" not in payload["invalid_note"]

    empty = json.loads(_call_tool({"conversation_attributes": {}, "conversation_attributes_dropped_invalid": 3}))

    assert empty["conversation_attributes"] == {}
    assert "格式不合法" in empty["invalid_note"]
    assert "truncation_note" not in empty


def test_parts_dropped_inside_a_kept_value_are_reported():
    """A sub-key left out of an injected attribute must not look complete."""
    raw = {"profile": {"name": "Alice", "x" * 70: "too long"}}

    sanitized, dropped = _bound_conversation_attributes(raw)

    # The attribute itself is injected; only the unusable sub-key is gone.
    assert sanitized == {"profile": {"name": "Alice"}}
    assert dropped == 0

    report = _bound_conversation_attributes_report(raw)
    assert report.dropped_partial == 1
    assert report.dropped_budget == 0
    assert report.dropped_invalid == 0

    reminder = _build_reminder(conversation_attributes=sanitized, conversation_attributes_dropped_partial=report.dropped_partial)

    assert "<incomplete_attributes>" in reminder
    assert "<partial_attributes>" not in reminder


def test_a_fully_unusable_value_is_not_counted_twice():
    """An attribute that is dropped whole is counted once, as invalid."""
    raw = {"only": {"a": {"b": {"c": {"d": 1}}}}}

    report = _bound_conversation_attributes_report(raw)

    assert report.attributes == {}
    assert report.dropped_invalid == 1
    assert report.dropped_partial == 0


class _RecordingBridge:
    """Minimal stream bridge that records the events published to it."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, object]] = []

    async def publish(self, run_id: str, event: str, data: object) -> None:
        self.events.append((run_id, event, data))


@pytest.mark.asyncio
async def test_the_caller_is_told_that_attributes_were_truncated():
    """A truncated snapshot is published on the run stream, not only logged."""
    bridge = _RecordingBridge()

    await _publish_conversation_attributes_warning(bridge, "run-1", _bound_conversation_attributes_report({f"k{i}": "v" for i in range(50)}))

    assert len(bridge.events) == 1
    run_id, event, data = bridge.events[0]
    assert (run_id, event) == ("run-1", "warning")
    assert data["code"] == "conversation_attributes_truncated"
    assert data["dropped_over_ceiling"] == 18
    assert data["dropped_unusable"] == 0
    assert data["dropped_inside_values"] == 0


@pytest.mark.asyncio
async def test_no_warning_event_when_every_attribute_fits():
    bridge = _RecordingBridge()

    await _publish_conversation_attributes_warning(bridge, "run-1", _bound_conversation_attributes_report({"biz_no": "B1"}))

    assert bridge.events == []
