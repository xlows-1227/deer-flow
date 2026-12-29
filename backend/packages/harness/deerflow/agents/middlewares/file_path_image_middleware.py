"""Materialise current-turn ``file_path`` image parts into ``data:`` URIs.

The gateway validates an uploaded reference once (path containment, symlink,
extension + magic bytes, budgets) and stores only the stable sandbox virtual
path in the conversation history. Inlining base64 there would bloat every
checkpoint and bill the same image again on each later turn.

This middleware bridges the two: right before a model call it rewrites the
*current turn's* ``file_path`` image parts into ``image_url`` data URIs, on a
copy of the request messages only. Persisted state is never touched. Older
turns are instead replaced with a text pointer to ``view_image`` — their
``file_path`` reference is preserved in the checkpoint but replayed as text,
because a provider rejects the raw reference with HTTP 400.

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
from deerflow.runtime.user_context import resolve_runtime_user_id
from deerflow.tools.builtins.view_image_tool import IMAGE_MIME_BY_EXTENSION, detect_image_mime
from deerflow.uploads.manager import read_upload_file_no_symlink

logger = logging.getLogger(__name__)

MAX_MATERIALIZED_IMAGES_PER_TURN = 8
# How many dropped image names the notice lists before it only counts them.
_MAX_NOTICE_NAMES = 10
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


def _unavailable_part(name: str, reason: str) -> dict[str, Any]:
    """Build the content part that replaces an image the model cannot see.

    A ``file_path`` part is a local reference the model provider cannot
    resolve, so keeping it would silently drop the image.  The notice keeps
    the file name visible and tells the model what went wrong.
    """
    return {"type": "text", "text": f"[image {name} is not available for this turn: {reason}]"}


def historical_image_reference(path_value: str) -> dict[str, Any] | None:
    """Build the text part that replaces an *older* turn's image reference.

    Historical turns keep their ``file_path`` in the checkpoint by design, but
    no provider can resolve a bare sandbox path — replaying it fails the whole
    request (HTTP 400 ``invalid part type: file_path``).  The reference keeps
    the path visible and points the model at ``view_image`` instead.
    """
    name = _upload_name(path_value)
    if name is None or Path(name).suffix.lower() not in IMAGE_MIME_BY_EXTENSION:
        return None
    return {
        "type": "text",
        "text": f'[image {name} uploaded earlier, call view_image("{path_value.strip()}") to view]',
    }


def replace_historical_image_parts(message: Any) -> Any | None:
    """Return *message* with its image ``file_path`` parts turned into text.

    ``None`` means nothing changed.  Only image references are rewritten;
    other attachments stay ordinary sandbox references.
    """
    content = getattr(message, "content", None)
    copy = getattr(message, "model_copy", None)
    if not isinstance(content, list) or not callable(copy):
        return None
    parts: list[Any] = []
    changed = False
    for part in content:
        if isinstance(part, dict) and part.get("type") == "file_path":
            reference = historical_image_reference(str(part.get("path") or ""))
            if reference is not None:
                parts.append(reference)
                changed = True
                continue
        parts.append(part)
    if not changed:
        return None
    return copy(update={"content": parts})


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

    def _user_id(self, request: ModelRequest) -> str:
        """Resolve the owner of the upload bucket.

        The runtime context is the authoritative channel (it survives the
        boundaries where the request contextvar is lost, e.g. the background
        run worker); the contextvar and the default bucket are the fallbacks.
        """
        return resolve_runtime_user_id(getattr(request, "runtime", None))

    def _materialize_message(self, message: HumanMessage, *, thread_id: str, user_id: str) -> HumanMessage | None:
        content = message.content
        if not isinstance(content, list):
            return None

        uploads_dir = self._paths.sandbox_uploads_dir(thread_id, user_id=user_id)
        materialized = 0
        changed = False
        parts: list[Any] = []
        # Images past the per-turn cap: the provider never sees them, so the
        # turn gets one explicit notice instead of silently keeping a
        # ``file_path`` reference the model cannot resolve.
        not_sent: list[str] = []
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "file_path":
                parts.append(part)
                continue
            name = _upload_name(str(part.get("path") or ""))
            if name is None or Path(name).suffix.lower() not in IMAGE_MIME_BY_EXTENSION:
                parts.append(part)
                continue
            if materialized >= MAX_MATERIALIZED_IMAGES_PER_TURN:
                not_sent.append(name)
                continue
            try:
                data = read_upload_file_no_symlink(uploads_dir, name, max_bytes=_MAX_IMAGE_BYTES)
            except Exception as exc:  # noqa: BLE001 - report it to the model
                logger.warning("Could not materialise uploaded image %s for the model call: %s", name, exc)
                parts.append(_unavailable_part(name, f"the upload could not be read ({type(exc).__name__})"))
                changed = True
                continue
            mime_type = detect_image_mime(data[:16])
            if mime_type is None or mime_type != IMAGE_MIME_BY_EXTENSION.get(Path(name).suffix.lower()):
                logger.warning("Uploaded image %s failed magic-byte validation; sending a notice instead", name)
                parts.append(_unavailable_part(name, "the file is not a readable image"))
                changed = True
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

        if not_sent:
            listed = "、".join(not_sent[:_MAX_NOTICE_NAMES])
            if len(not_sent) > _MAX_NOTICE_NAMES:
                listed += f" 等 {len(not_sent)} 个文件"
            parts.append(
                _unavailable_part(
                    not_sent[0],
                    f"本轮仅发送前 {MAX_MATERIALIZED_IMAGES_PER_TURN} 张图片，其余 {len(not_sent)} 张未发送（{listed}），请减少图片数量或分轮发送",
                )
            )
            changed = True
            logger.warning(
                "Only the first %d images are sent this turn; %d more were not sent (thread_id=%s): %s",
                MAX_MATERIALIZED_IMAGES_PER_TURN,
                len(not_sent),
                thread_id,
                ", ".join(not_sent),
            )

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
        materialised = False
        if target_index is not None:
            updated = self._materialize_message(messages[target_index], thread_id=thread_id, user_id=self._user_id(request))
            if updated is not None:
                messages[target_index] = updated
                materialised = True
        # Earlier turns are replayed on every call; their ``file_path`` cannot
        # be resolved by any provider, so the reference is swapped for a text
        # pointer the model can follow with ``view_image``.
        rewritten = 0
        for index, message in enumerate(messages):
            if index == target_index or not isinstance(message, HumanMessage):
                continue
            replaced = replace_historical_image_parts(message)
            if replaced is not None:
                messages[index] = replaced
                rewritten += 1
        if not materialised and not rewritten:
            return request
        if materialised:
            logger.info("Materialised file_path image parts into data URIs for the model call (thread_id=%s)", thread_id)
        if rewritten:
            logger.info(
                "Rewrote historical file_path image reference(s) into view_image pointers for the model call "
                "(thread_id=%s messages=%d)",
                thread_id,
                rewritten,
            )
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


__all__ = ["FilePathImageMiddleware", "historical_image_reference", "replace_historical_image_parts"]
