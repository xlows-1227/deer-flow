"""Regression tests for the error-path checkpoint patcher.

``_apatch_last_ai_message_in_checkpoint`` runs when a run fails and replaces
the raw provider error leaked into the last AI message with a friendly
sentence. ``aget_tuple`` always returns fresh deserialized copies, so mutating
the in-memory objects without writing the checkpoint back through ``aput``
(which needs the messages channel version bumped in ``new_versions``) used to
lose the patch silently.
"""

import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.memory import MemorySaver

from deerflow.runtime.runs.worker import (
    _aappend_error_message_if_no_ai_output,
    _apatch_last_ai_message_in_checkpoint,
)


def _thread_id() -> str:
    return f"err-patch-{uuid.uuid4().hex[:10]}"


def _seed_thread(saver: MemorySaver, thread_id: str, messages: list) -> str:
    """Write one checkpoint holding ``messages`` and return its version."""
    cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    checkpoint = empty_checkpoint()
    version = saver.get_next_version(None, None)
    checkpoint["channel_values"]["messages"] = messages
    checkpoint["channel_versions"]["messages"] = version
    saver.put(cfg, checkpoint, {"source": "loop", "step": 1, "writes": None, "parents": {}}, {"messages": version})
    return version


def _latest_messages(saver: MemorySaver, thread_id: str) -> tuple[list, dict]:
    cfg = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    ckpt_tuple = saver.get_tuple(cfg)
    assert ckpt_tuple is not None
    return ckpt_tuple.checkpoint["channel_values"]["messages"], ckpt_tuple.checkpoint["channel_versions"]


@pytest.mark.anyio
async def test_apatch_persists_friendly_error_message():
    saver = MemorySaver()
    thread_id = _thread_id()
    seed_version = _seed_thread(
        saver,
        thread_id,
        [
            HumanMessage(content="帮我查一下数据", id="h-1"),
            AIMessage(content="Error code 429: rate limit exceeded, please retry later", id="ai-err"),
        ],
    )

    await _apatch_last_ai_message_in_checkpoint(saver, thread_id, "模型调用失败了，请稍后重试。")

    messages, versions = _latest_messages(saver, thread_id)
    assert messages[-1].content == "模型调用失败了，请稍后重试。"
    assert messages[0].content == "帮我查一下数据"
    # The messages channel version must advance, or the write is lost on savers
    # that key blobs by version (InMemorySaver) or serialize the whole checkpoint.
    assert versions["messages"] != seed_version


@pytest.mark.anyio
async def test_apatch_leaves_clean_history_untouched():
    saver = MemorySaver()
    thread_id = _thread_id()
    _seed_thread(
        saver,
        thread_id,
        [
            HumanMessage(content="你好", id="h-1"),
            AIMessage(content="这是正常的回答", id="ai-ok"),
        ],
    )

    await _apatch_last_ai_message_in_checkpoint(saver, thread_id, "模型调用失败了，请稍后重试。")

    messages, _ = _latest_messages(saver, thread_id)
    assert messages[-1].content == "这是正常的回答"


@pytest.mark.anyio
async def test_apatch_persists_friendly_error_for_dict_messages():
    saver = MemorySaver()
    thread_id = _thread_id()
    _seed_thread(
        saver,
        thread_id,
        [
            {"type": "human", "id": "h-1", "content": "你好"},
            {"type": "ai", "id": "ai-err", "content": "{'error': {'message': 'quota exhausted'}}"},
        ],
    )

    await _apatch_last_ai_message_in_checkpoint(saver, thread_id, "模型调用失败了，请稍后重试。")

    messages, _ = _latest_messages(saver, thread_id)
    assert messages[-1]["content"] == "模型调用失败了，请稍后重试。"


@pytest.mark.anyio
async def test_apatch_is_safe_without_checkpointer_or_thread():
    await _apatch_last_ai_message_in_checkpoint(None, "t-1", "x")
    await _apatch_last_ai_message_in_checkpoint(MemorySaver(), "", "x")
    # Unknown thread: aget_tuple returns None and the helper returns quietly.
    await _apatch_last_ai_message_in_checkpoint(MemorySaver(), _thread_id(), "x")


# ---------------------------------------------------------------------------
# Synthetic error turn for failed runs with no assistant output
# ---------------------------------------------------------------------------

from deerflow.agents.middlewares.empty_assistant_guard import is_error_marked_message


@pytest.mark.anyio
async def test_append_error_message_when_run_has_no_ai_output():
    saver = MemorySaver()
    thread_id = _thread_id()
    _seed_thread(saver, thread_id, [HumanMessage(content="帮我查一下数据", id="h-1")])

    message = await _aappend_error_message_if_no_ai_output(
        saver,
        thread_id,
        run_id="run-1",
        friendly_text="模型认证失败，请联系管理员检查模型配置。",
        pre_run_messages=[],  # pre-run checkpoint had no AI output
    )

    assert message is not None
    messages, _ = _latest_messages(saver, thread_id)
    assert len(messages) == 2
    assert is_error_marked_message(messages[-1])
    assert messages[-1].content == "模型认证失败，请联系管理员检查模型配置。"
    assert messages[-1].additional_kwargs["error_run_id"] == "run-1"


@pytest.mark.anyio
async def test_append_error_message_skipped_when_run_produced_output():
    saver = MemorySaver()
    thread_id = _thread_id()
    _seed_thread(
        saver,
        thread_id,
        [
            HumanMessage(content="你好", id="h-1"),
            AIMessage(content="这是正常的回答", id="ai-ok"),
        ],
    )

    message = await _aappend_error_message_if_no_ai_output(
        saver,
        thread_id,
        run_id="run-1",
        friendly_text="服务暂时繁忙，请稍后重试。",
        pre_run_messages=[HumanMessage(content="你好", id="h-1")],
    )

    assert message is None
    messages, _ = _latest_messages(saver, thread_id)
    assert len(messages) == 2
    assert messages[-1].content == "这是正常的回答"


@pytest.mark.anyio
async def test_append_error_message_is_idempotent_for_same_run():
    saver = MemorySaver()
    thread_id = _thread_id()
    _seed_thread(saver, thread_id, [HumanMessage(content="你好", id="h-1")])

    first = await _aappend_error_message_if_no_ai_output(
        saver,
        thread_id,
        run_id="run-1",
        friendly_text="服务暂时繁忙，请稍后重试。",
        pre_run_messages=[],
    )
    second = await _aappend_error_message_if_no_ai_output(
        saver,
        thread_id,
        run_id="run-1",
        friendly_text="服务暂时繁忙，请稍后重试。",
        pre_run_messages=[],
    )

    assert first is not None
    assert second is None
    messages, _ = _latest_messages(saver, thread_id)
    assert len(messages) == 2


@pytest.mark.anyio
async def test_append_error_message_not_stacked_on_retry_without_new_content():
    saver = MemorySaver()
    thread_id = _thread_id()
    _seed_thread(saver, thread_id, [HumanMessage(content="你好", id="h-1")])

    first = await _aappend_error_message_if_no_ai_output(
        saver,
        thread_id,
        run_id="run-1",
        friendly_text="服务暂时繁忙，请稍后重试。",
        pre_run_messages=[],
    )
    assert first is not None
    # A retry/replay with a different run id but no new conversation content
    # must not stack a second error bubble.
    message = await _aappend_error_message_if_no_ai_output(
        saver,
        thread_id,
        run_id="run-2",
        friendly_text="服务暂时繁忙，请稍后重试。",
        pre_run_messages=[HumanMessage(content="你好", id="h-1"), first],
    )

    assert message is None
    messages, _ = _latest_messages(saver, thread_id)
    assert len(messages) == 2
