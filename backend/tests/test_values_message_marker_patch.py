"""Regression tests for values-stream AI message patching.

Anthropic-compatible providers (e.g. Qwen MaaS) can return the final answer
as content blocks (``[{"type": "thinking", "text": ...}]``) instead of a plain
string. The values-mode publish loop used to treat every non-string content as
empty text and replace it with the generic ``[工具调用已省略]`` marker in place,
which corrupted both the SSE ``values`` event and the persisted checkpoint.

The marker patch is display-only: values snapshots share message objects with
the graph state / checkpoint, so the patch must never mutate them (otherwise
``[工具调用: …]`` is written into persisted history and the model imitates it).
"""

from langchain_core.messages import AIMessage, AIMessageChunk

from deerflow.runtime.runs.worker import (
    _VALUES_AI_TOOL_CACHE,
    _cache_and_patch_values_messages,
    _clean_aimessage_content,
    _display_copy_of_message,
    _drop_values_cache,
)

TOOL_CALLS = [
    {
        "name": "query_database",
        "args": {"sql": "SELECT 1"},
        "id": "call_1",
        "type": "tool_call",
    }
]


def _fresh_run_id() -> str:
    run_id = f"test-values-patch-{id(TOOL_CALLS)}-{len(_VALUES_AI_TOOL_CACHE)}"
    _drop_values_cache(run_id)
    return run_id


def test_block_content_is_not_replaced_with_omission_marker():
    """Anthropic thinking/text blocks must survive values-stream patching."""
    run_id = _fresh_run_id()
    blocks = [{"type": "thinking", "thinking": None, "text": "数据库里共有 42 条记录。"}]
    messages = [AIMessage(content=blocks, id="ai-blocks")]

    _cache_and_patch_values_messages(run_id, messages)

    assert messages[0].content == blocks
    _drop_values_cache(run_id)


def test_block_content_with_tool_calls_keeps_content_and_caches_names():
    """Tool names are still cached for stream enrichment; content stays intact."""
    run_id = _fresh_run_id()
    blocks = [{"type": "text", "text": "hi"}]
    messages = [AIMessage(content=blocks, tool_calls=TOOL_CALLS, id="ai-blocks-tc")]

    _cache_and_patch_values_messages(run_id, messages)

    assert messages[0].content == blocks
    assert _VALUES_AI_TOOL_CACHE[run_id]["ai-blocks-tc"] == ["query_database"]
    _drop_values_cache(run_id)


def test_string_content_tool_calls_still_get_named_marker():
    run_id = _fresh_run_id()
    messages = [AIMessage(content="", tool_calls=TOOL_CALLS, id="ai-tools")]

    _cache_and_patch_values_messages(run_id, messages)

    assert messages[0].content == "[工具调用: query_database]"
    _drop_values_cache(run_id)


def test_generic_marker_still_upgraded_to_named_marker():
    run_id = _fresh_run_id()
    messages = [AIMessage(content="[工具调用已省略]", tool_calls=TOOL_CALLS, id="ai-marker")]

    _cache_and_patch_values_messages(run_id, messages)

    assert messages[0].content == "[工具调用: query_database]"
    _drop_values_cache(run_id)


def test_plain_text_content_untouched():
    run_id = _fresh_run_id()
    messages = [AIMessage(content="最终答案", id="ai-text")]

    _cache_and_patch_values_messages(run_id, messages)

    assert messages[0].content == "最终答案"
    _drop_values_cache(run_id)


def test_dict_message_block_content_untouched():
    run_id = _fresh_run_id()
    blocks = [{"type": "thinking", "text": "answer"}]
    messages = [{"type": "ai", "id": "d-1", "content": blocks, "tool_calls": []}]

    _cache_and_patch_values_messages(run_id, messages)

    assert messages[0]["content"] == blocks
    _drop_values_cache(run_id)


def test_display_patch_does_not_mutate_source_message():
    """The values snapshot shares objects with the checkpoint: never mutate them."""
    run_id = _fresh_run_id()
    persisted = AIMessage(content="", tool_calls=TOOL_CALLS, id="ai-shared")
    display = [persisted]

    _cache_and_patch_values_messages(run_id, display)

    assert display[0].content == "[工具调用: query_database]"
    assert persisted.content == "", "persisted message must stay marker-free"
    _drop_values_cache(run_id)


def test_display_patch_does_not_mutate_source_dict():
    run_id = _fresh_run_id()
    persisted = {"type": "ai", "id": "d-shared", "content": "", "tool_calls": TOOL_CALLS}
    display = [persisted]

    _cache_and_patch_values_messages(run_id, display)

    assert display[0]["content"] == "[工具调用: query_database]"
    assert persisted["content"] == "", "persisted dict must stay marker-free"
    _drop_values_cache(run_id)


def test_clean_without_display_flag_adds_no_marker():
    """Persistence path: cleaning only, tool_calls are the badge source."""
    message = AIMessage(content="", tool_calls=TOOL_CALLS, id="ai-persist")

    cleaned = _clean_aimessage_content(message)

    assert cleaned.content == ""


def test_clean_with_display_flag_adds_marker():
    message = AIMessage(content="", tool_calls=TOOL_CALLS, id="ai-display")

    cleaned = _clean_aimessage_content(message, inject_tool_markers=True)

    assert cleaned.content == "[工具调用: query_database]"


def test_streaming_chunk_display_marker_never_touches_original():
    """``messages`` mode chunks are the objects LangChain aggregates into the
    persisted AIMessage, so the badge must be injected into a copy only."""
    blocks = [{"type": "thinking", "thinking": "plan"}]
    chunk = AIMessageChunk(content=blocks, tool_calls=TOOL_CALLS, id="chunk-1")

    displayed = _clean_aimessage_content(
        _display_copy_of_message(chunk), is_streaming_chunk=True, inject_tool_markers=True
    )

    assert isinstance(displayed.content, list)
    assert any("工具调用" in str(block) for block in displayed.content)
    assert chunk.content == blocks
    assert "工具调用" not in str(chunk.content)


def test_display_copy_does_not_mutate_the_persisted_reasoning_content() -> None:
    """The display copy must not share additional_kwargs with the stored chunk."""
    from deerflow.runtime.runs.worker import _clean_aimessage_content, _display_copy_of_message

    chunk = AIMessageChunk(content="thinking", additional_kwargs={"reasoning_content": "[工具调用: ls]"})

    duplicate = _display_copy_of_message(chunk)
    _clean_aimessage_content(duplicate, is_streaming_chunk=True)

    assert duplicate.additional_kwargs is not chunk.additional_kwargs
    assert duplicate.additional_kwargs["reasoning_content"] == ""
    assert chunk.additional_kwargs["reasoning_content"] == "[工具调用: ls]"
