"""Shared helpers for the display-only tool-call markers.

The markers (``[工具调用: query_database]`` / ``[工具调用已省略]``) are a
presentation artefact: the frontend and the outbound channel show them, but
the model must never see them — a model that reads them imitates the format
and answers with a fake tool call instead of calling the tool.

Every place that builds a *request* copy of the conversation therefore strips
them.  The helpers live here so the request middleware, the flash direct path
and the summarization middleware all use the same rule.
"""

from __future__ import annotations

import re
from typing import Any

# 展示层占位标记，例如 ``[工具调用: query_database]`` / ``[工具调用已省略]``。
DISPLAY_TOOL_MARKER_RE = re.compile(r"\[工具调用(?::[^\]]*|已省略)\]")


def strip_display_tool_markers(message: Any, *, allow_empty: bool = False) -> Any:
    """Return *message* without the display-only tool-call markers.

    ``allow_empty`` controls what happens when the message carries nothing but
    a marker.  Assistant messages may be stripped down to empty content (the
    caller then treats the turn as an empty assistant turn); every other
    message type keeps its text, because an empty human or tool message is
    worse than a marked one.

    The input message is never mutated: a copy is returned when something was
    actually removed.
    """
    content = getattr(message, "content", None)
    if isinstance(content, str):
        if "[工具调用" not in content:
            return message
        stripped = DISPLAY_TOOL_MARKER_RE.sub("", content).strip()
        if stripped == content:
            return message
        if not stripped and not allow_empty:
            return message
        copy = getattr(message, "model_copy", None)
        return copy(update={"content": stripped}) if callable(copy) else message
    if isinstance(content, list):
        changed = False
        kept: list[Any] = []
        for block in content:
            if isinstance(block, str):
                if "[工具调用" in block:
                    changed = True
                    text_block = DISPLAY_TOOL_MARKER_RE.sub("", block).strip()
                    if text_block:
                        kept.append(text_block)
                    continue
                kept.append(block)
                continue
            if isinstance(block, dict) and block.get("type") == "text":
                text_val = block.get("text")
                if isinstance(text_val, str) and "[工具调用" in text_val:
                    changed = True
                    stripped_text = DISPLAY_TOOL_MARKER_RE.sub("", text_val).strip()
                    if stripped_text:
                        kept.append({**block, "text": stripped_text})
                    continue
            kept.append(block)
        if not changed:
            return message
        if not kept and not allow_empty:
            return message
        copy = getattr(message, "model_copy", None)
        return copy(update={"content": kept}) if callable(copy) else message
    return message


__all__ = ["DISPLAY_TOOL_MARKER_RE", "strip_display_tool_markers"]
