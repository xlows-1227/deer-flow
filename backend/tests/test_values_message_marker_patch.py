"""Regression tests for values-stream AI message patching.

Anthropic-compatible providers (e.g. Qwen MaaS) can return the final answer
as content blocks (``[{"type": "thinking", "text": ...}]``) instead of a plain
string. The values-mode publish loop used to treat every non-string content as
empty text and replace it with the generic ``[工具调用已省略]`` marker in place,
which corrupted both the SSE ``values`` event and the persisted checkpoint.
"""

from langchain_core.messages import AIMessage

from deerflow.runtime.runs.worker import (
    _cache_and_patch_values_messages,
    _drop_values_cache,
    _VALUES_AI_TOOL_CACHE,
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
