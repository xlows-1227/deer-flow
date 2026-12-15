"""Read-only tool exposing the caller's conversation attributes.

The authoritative copy lives in thread metadata (``client_metadata``) and is
filtered by the worker into ``runtime.context["conversation_attributes"]``.
Skills that need an exact field (for example a ``biz_no``) can call this tool
instead of guessing from the reminder block.
"""

import json

from langchain.tools import tool

from deerflow.tools.types import Runtime


@tool("get_conversation_attributes", parse_docstring=True)
def get_conversation_attributes_tool(runtime: Runtime) -> str:
    """Return the caller/initiator attributes of this conversation as raw JSON.

    Use this when you need an exact attribute of the person who initiated the
    request (for example an order number or a creator name). The attributes
    describe only the request initiator: other people mentioned in the
    conversation are different entities and must not receive these values.

    Args:
        runtime: Injected tool runtime carrying the conversation context.

    Returns:
        Raw JSON object under ``conversation_attributes``. When the
        conversation has no attributes, the object is empty and a ``note``
        explains that.
    """
    context = runtime.context if isinstance(runtime.context, dict) else {}
    attributes = context.get("conversation_attributes")
    if not isinstance(attributes, dict) or not attributes:
        return json.dumps(
            {
                "conversation_attributes": {},
                "note": "当前会话没有任何调用方属性（未在会话创建时写入 client_metadata）。",
            },
            ensure_ascii=False,
        )
    return json.dumps(
        {"conversation_attributes": attributes},
        ensure_ascii=False,
        sort_keys=True,
    )
