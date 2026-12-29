"""Explicit handling for "images were sent to a model without vision".

The previous behaviour silently dropped image parts (or let the model guess),
which reads to the user as a platform bug. This middleware inspects the
current turn's human message on every model call:

* model supports vision -> images are kept (optionally materialised by
  :class:`FilePathImageMiddleware`) and a structured log records the decision;
* model lacks vision    -> image parts are replaced with one explicit,
  readable notice that this is an unsupported *capability* (never "file not
  found"), together with the concrete alternatives.

The change lives only on the outbound request (``wrap_model_call``), so the
persisted conversation history keeps the original attachments.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, override

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelCallResult, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage

from deerflow.config.paths import VIEWABLE_IMAGE_EXTENSIONS

logger = logging.getLogger(__name__)

# Shared error code: the public API rejects the request with this code, the
# in-band notice carries it as well, so both surfaces report the same
# condition under the same identifier.
VISION_UNSUPPORTED_CODE = "vision_not_supported"


def _is_image_part(part: Any) -> bool:
    if not isinstance(part, dict):
        return False
    if part.get("type") == "image_url":
        return True
    if part.get("type") == "file_path":
        return Path(str(part.get("path") or "")).suffix.lower() in VIEWABLE_IMAGE_EXTENSIONS
    return False


def vision_unsupported_notice(model_name: str | None, image_parts: int) -> str:
    """Readable, actionable notice for a non-vision model."""
    label = model_name or "当前模型"
    return (
        f"[{VISION_UNSUPPORTED_CODE}] 当前模型「{label}」不支持图片识别（supports_vision=false），"
        f"本轮附加的 {image_parts} 张图片没有发送给模型。"
        "可选做法：切换到支持视觉的模型后重试；或先用工具/脚本把图片内容转成文字描述再提问；"
        "或请提问人直接描述图片内容。"
    )


class VisionCapabilityMiddleware(AgentMiddleware[AgentState]):
    """Fail loudly (in-band) when images meet a model without vision."""

    def __init__(self, *, model_name: str | None, supports_vision: bool) -> None:
        super().__init__()
        self._model_name = model_name
        self._supports_vision = supports_vision

    def _guard(self, request: ModelRequest) -> ModelRequest:
        messages = list(request.messages)
        target_index = None
        for index in range(len(messages) - 1, -1, -1):
            candidate = messages[index]
            if isinstance(candidate, HumanMessage) and not candidate.additional_kwargs.get("dynamic_context_reminder"):
                target_index = index
                break
        if target_index is None:
            return request
        message = messages[target_index]
        if not isinstance(message.content, list):
            return request

        image_parts = sum(1 for part in message.content if _is_image_part(part))
        if image_parts <= 0:
            return request

        logger.info(
            "model vision capability evaluated for attached images",
            extra={
                "model": self._model_name,
                "supports_vision": self._supports_vision,
                "image_parts": image_parts,
            },
        )
        if self._supports_vision:
            return request

        logger.warning(
            "images dropped for a model without vision support",
            extra={
                "model": self._model_name,
                "supports_vision": False,
                "image_parts": image_parts,
                "error_code": "vision_not_supported",
            },
        )
        notice = {"type": "text", "text": vision_unsupported_notice(self._model_name, image_parts)}
        replaced: list[Any] = []
        notice_added = False
        for part in message.content:
            if _is_image_part(part):
                if not notice_added:
                    replaced.append(notice)
                    notice_added = True
                continue
            replaced.append(part)
        messages[target_index] = message.model_copy(update={"content": replaced})
        return request.override(messages=messages)

    @override
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelCallResult:
        return handler(self._guard(request))

    @override
    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        return await handler(self._guard(request))


__all__ = ["VISION_UNSUPPORTED_CODE", "VisionCapabilityMiddleware", "vision_unsupported_notice"]
