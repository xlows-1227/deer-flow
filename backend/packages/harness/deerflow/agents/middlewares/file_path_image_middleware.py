"""Materialise current-turn ``file_path`` image parts into ``data:`` URIs.

The gateway validates an uploaded reference once (path containment, symlink,
extension + magic bytes, budgets) and stores only the stable sandbox virtual
path in the conversation history. Inlining base64 there would bloat every
checkpoint and bill the same image again on each later turn.

This middleware bridges the two: right before a model call it rewrites the
*current turn's* ``file_path`` image parts into ``image_url`` data URIs, on a
copy of the request messages only. Persisted state is never touched, and older
turns keep their reference (the model can call ``view_image`` for them).

Only runs when the selected model supports vision, mirroring ``view_image``.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, override

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelCallResult, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage

from deerflow.config.paths import Paths, get_paths
from deerflow.runtime.user_context import get_effective_user_id
from deerflow.tools.builtins.view_image_tool import IMAGE_MIME_BY_EXTENSION, detect_image_mime
from deerflow.uploads.manager import read_upload_file_no_symlink

logger = logging.getLogger(__name__)

MAX_MATERIALIZED_IMAGES_PER_TURN = 8
_MAX_IMAGE_BYTES = 20 * 1024 * 1024


def _upload_name(path_value: str) -> str | None:
    """Return the bare filename of an uploads reference, or ``None``."""
    raw = (path_value or "").strip()
    if not raw or "\x00" in raw:
        return None
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or name in {".", ".."}:
        return None
    return name


class FilePathImageMiddleware(AgentMiddleware[AgentState]):
    """Give the model inline images for this turn's ``file_path`` parts."""

    def __init__(self, base_dir: str | None = None) -> None:
        super().__init__()
        self._paths = Paths(base_dir) if base_dir else get_paths()

    def _thread_id(self, request: ModelRequest) -> str | None:
        runtime = getattr(request, "runtime", None)
        context = getattr(runtime, "context", None)
        if isinstance(context, dict) and context.get("thread_id"):
            return str(context["thread_id"])
        return None

    def _materialize_message(self, message: HumanMessage, *, thread_id: str) -> HumanMessage | None:
        content = message.content
        if not isinstance(content, list):
            return None

        uploads_dir = self._paths.sandbox_uploads_dir(thread_id, user_id=get_effective_user_id())
        materialized = 0
        changed = False
        parts: list[Any] = []
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "file_path":
                parts.append(part)
                continue
            name = _upload_name(str(part.get("path") or ""))
            if name is None or Path(name).suffix.lower() not in IMAGE_MIME_BY_EXTENSION:
                parts.append(part)
                continue
            if materialized >= MAX_MATERIALIZED_IMAGES_PER_TURN:
                parts.append(part)
                continue
            try:
                data = read_upload_file_no_symlink(uploads_dir, name, max_bytes=_MAX_IMAGE_BYTES)
            except Exception as exc:  # noqa: BLE001 - fall back to the reference
                logger.warning("Could not materialise uploaded image %s for the model call: %s", name, exc)
                parts.append(part)
                continue
            mime_type = detect_image_mime(data[:16])
            if mime_type is None or mime_type != IMAGE_MIME_BY_EXTENSION.get(Path(name).suffix.lower()):
                logger.warning("Uploaded image %s failed magic-byte validation; sending the reference only", name)
                parts.append(part)
                continue
            encoded = base64.b64encode(data).decode("ascii")
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                }
            )
            materialized += 1
            changed = True

        if not changed:
            return None
        return message.model_copy(update={"content": parts})

    def _augment_request(self, request: ModelRequest) -> ModelRequest:
        thread_id = self._thread_id(request)
        if not thread_id:
            return request
        messages = list(request.messages)
        target_index = None
        for index in range(len(messages) - 1, -1, -1):
            candidate = messages[index]
            if isinstance(candidate, HumanMessage) and not candidate.additional_kwargs.get("dynamic_context_reminder"):
                target_index = index
                break
        if target_index is None:
            return request
        updated = self._materialize_message(messages[target_index], thread_id=thread_id)
        if updated is None:
            return request
        messages[target_index] = updated
        logger.info("Materialised file_path image parts into data URIs for the model call (thread_id=%s)", thread_id)
        return request.override(messages=messages)

    @override
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelCallResult:
        return handler(self._augment_request(request))

    @override
    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        return await handler(self._augment_request(request))


__all__ = ["FilePathImageMiddleware"]
