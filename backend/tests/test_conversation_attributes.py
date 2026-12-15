"""Conversation attributes: whitelist filtering, runtime injection, read-only tool."""

from __future__ import annotations

import html
import json
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.messages import HumanMessage

from deerflow.agents.middlewares.dynamic_context_middleware import (
    _CONVERSATION_ATTRIBUTES_NOTE,
    DynamicContextMiddleware,
)
from deerflow.runtime.runs.worker import (
    _build_runtime_context,
    _install_runtime_context,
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


def test_sanitize_drops_payload_above_total_ceiling():
    raw = {f"k{i}": "x" * 512 for i in range(32)}

    assert _sanitize_conversation_attributes(raw) == {}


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

    assert payload == {"conversation_attributes": {"biz_no": "B123", "creator_name": "张三"}}


def test_tool_returns_empty_object_with_explanation():
    payload = json.loads(_call_tool({}))

    assert payload["conversation_attributes"] == {}
    assert "note" in payload
