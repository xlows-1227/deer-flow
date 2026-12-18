"""Attachment handling for the credential-scoped public Agent API.

Two problems are solved here, both before the graph input is built:

1. ``file_path`` parts must resolve to the *current conversation's* uploads
   directory. The reference is validated (traversal, absolute escape, symlink,
   extension + magic bytes) and canonicalised to the stable sandbox virtual
   path, so the stored history keeps only a reference — never inline base64.
   The actual ``data:`` URI is produced on the model boundary
   (``FilePathImageMiddleware``), which keeps checkpoints small and avoids
   re-billing the same image on every later turn.

2. One run request is bounded by four independent budgets:
   ``text_bytes`` / ``image_bytes`` / ``video_bytes`` / ``total_bytes``.
   Validation order is: single part type ceiling -> cumulative type ceiling ->
   whole-request ceiling. Video is reference-only in this release.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deerflow.config.paths import VIRTUAL_PATH_PREFIX
from deerflow.config.public_api_config import PublicApiConfig
from deerflow.tools.builtins.view_image_tool import IMAGE_MIME_BY_EXTENSION, detect_image_mime
from deerflow.uploads.manager import (
    UnsafeUploadPathError,
    read_upload_file_no_symlink,
    resolve_upload_file_no_symlink,
)

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"})
# Mirrors the view_image ceiling: a larger image could never be decoded anyway.
MAX_INLINE_IMAGE_BYTES = 20 * 1024 * 1024
_MAGIC_PROBE_BYTES = 16


class AttachmentBudgetError(Exception):
    """One message part exceeded a configured attachment budget."""

    def __init__(self, which: str, message: str) -> None:
        super().__init__(message)
        self.which = which


class AttachmentRejectedError(Exception):
    """A ``file_path`` reference is invalid or unsafe."""

    def __init__(self, message: str, code: str = "invalid_file_path") -> None:
        super().__init__(message)
        self.code = code


@dataclass
class MessageUsage:
    """Effective byte usage of one message, in model-bound representation.

    ``text`` is UTF-8 prompt text, ``image`` / ``video`` are the materialised
    payload sizes (base64 for images) and ``total`` is the sum across every
    part. A ``file_path`` image therefore contributes its real payload size to
    ``image``/``total`` instead of the length of its reference — quota and
    budget decisions must not be made on the reference length.
    """

    text: int = 0
    image: int = 0
    video: int = 0
    total: int = 0

    @property
    def attachments(self) -> int:
        """Bytes contributed by attachments (everything that is not text)."""
        return max(0, self.total - self.text)


_BUDGET_FIELD_BY_KIND = {
    "text": "text_bytes",
    "image": "image_bytes",
    "video": "video_bytes",
}


def _enforce_budget(kind: str, part_bytes: int, cumulative: int, total: int, budget: PublicApiConfig) -> None:
    """Apply single-part -> cumulative-type -> whole-request ceilings."""
    field = _BUDGET_FIELD_BY_KIND.get(kind)
    if field is not None:
        limit = int(getattr(budget, field))
        if part_bytes > limit:
            raise AttachmentBudgetError(field, f"one {kind} part is {part_bytes} bytes, above {field}={limit}")
        if cumulative > limit:
            raise AttachmentBudgetError(field, f"cumulative {kind} bytes {cumulative} exceed {field}={limit}")
    if total > int(budget.total_bytes):
        raise AttachmentBudgetError(
            "total_bytes",
            f"request attachment bytes {total} exceed total_bytes={budget.total_bytes}",
        )


def _upload_filename(value: str, uploads_dir: Path) -> str:
    """Resolve *value* to a bare filename that lives in *uploads_dir*."""
    raw = (value or "").strip()
    if not raw or "\x00" in raw:
        raise AttachmentRejectedError("file_path is empty")
    if ".." in Path(raw).parts:
        raise AttachmentRejectedError("file_path must not contain '..'")
    lowered = raw.lower()
    if lowered.startswith("http://") or lowered.startswith("https://") or lowered.startswith("data:"):
        raise AttachmentRejectedError("file_path must be a server-side upload reference, not a URL")

    if os.path.isabs(raw) or raw.startswith(("/", "\\")) or "/" in raw or "\\" in raw:
        parent = os.path.realpath(str(Path(raw).parent))
        if parent != os.path.realpath(str(uploads_dir)):
            raise AttachmentRejectedError("file_path must reference this conversation's uploads directory")
        return Path(raw).name
    return raw


def _probe_image(uploads_dir: Path, filename: str) -> tuple[str, int]:
    """Validate an uploaded image (regular file, size, extension, magic bytes)."""
    path = resolve_upload_file_no_symlink(uploads_dir, filename)
    size = path.lstat().st_size
    if size <= 0:
        raise AttachmentRejectedError("file_path points at an empty file")
    if size > MAX_INLINE_IMAGE_BYTES:
        raise AttachmentRejectedError(
            f"image is {size} bytes, above the {MAX_INLINE_IMAGE_BYTES}-byte inline ceiling",
            code="attachment_too_large",
        )
    expected_mime = IMAGE_MIME_BY_EXTENSION.get(path.suffix.lower())
    if expected_mime is None:
        raise AttachmentRejectedError(f"unsupported image extension: {path.suffix!r}")
    head = read_upload_file_no_symlink(uploads_dir, filename, read_bytes=_MAGIC_PROBE_BYTES)
    detected_mime = detect_image_mime(head)
    if detected_mime is None:
        raise AttachmentRejectedError("file contents do not match a supported image format")
    if detected_mime != expected_mime:
        raise AttachmentRejectedError(
            f"image contents are {detected_mime}, but the extension indicates {expected_mime}",
        )
    return detected_mime, size


def _base64_length(size: int) -> int:
    """Length of the base64 payload for *size* raw bytes (no data-URI prefix)."""
    return 4 * ((size + 2) // 3)


def count_image_parts(content: Any) -> int:
    """Count image parts (inline ``image_url`` or image ``file_path``)."""
    if not isinstance(content, list):
        return 0
    total = 0
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "image_url":
            total += 1
            continue
        if part.get("type") == "file_path":
            name = str(part.get("path") or "")
            if Path(name).suffix.lower() in IMAGE_MIME_BY_EXTENSION:
                total += 1
    return total


def video_not_inlined_error() -> AttachmentRejectedError:
    """Build the structured error for inline video payloads (unsupported)."""
    return AttachmentRejectedError(
        "inline video is not supported; send video as a file_path reference instead",
        code="video_inline_unsupported",
    )


async def prepare_message_content(
    content: Any,
    *,
    uploads_dir: Path | None,
    budget: PublicApiConfig,
    usage: MessageUsage | None = None,
) -> Any:
    """Validate ``file_path`` references and enforce the attachment budgets.

    Args:
        content: ``message_as_graph_input()`` output (string or part list).
        uploads_dir: Owner-scoped uploads directory of the target thread.
        budget: Per-request attachment budgets.
        usage: Optional out-parameter receiving the real byte usage that was
            charged against ``budget``. Callers that also enforce a separate
            prompt quota need these numbers, because the request schema can
            only estimate a ``file_path`` part by its reference length.

    Returns:
        The content with every ``file_path`` part canonicalised to the stable
        sandbox virtual path. Image parts are *validated* here; the ``data:``
        URI is materialised only for the model call.

    Raises:
        AttachmentBudgetError: a part exceeded its budget.
        AttachmentRejectedError: a reference is unsafe, missing or not an image.
    """
    usage = MessageUsage() if usage is None else usage
    if isinstance(content, str):
        size = len(content.encode("utf-8"))
        usage.text += size
        usage.total += size
        _enforce_budget("text", size, size, size, budget)
        return content
    if not isinstance(content, list):
        return content

    prepared: list[Any] = []
    for part in content:
        if not isinstance(part, dict):
            prepared.append(part)
            continue
        part_type = part.get("type")

        if part_type == "text":
            size = len(str(part.get("text") or "").encode("utf-8"))
            usage.text += size
            usage.total += size
            _enforce_budget("text", size, usage.text, usage.total, budget)
            prepared.append(part)
            continue

        if part_type == "image_url":
            url = ""
            nested = part.get("image_url")
            if isinstance(nested, dict):
                url = str(nested.get("url") or "")
            if url[:6].lower() == "data:v" or url.lower().startswith("data:video/"):
                # Video is reference-only this release: no inline base64.
                raise video_not_inlined_error()
            size = len(url.encode("utf-8"))
            usage.image += size
            usage.total += size
            _enforce_budget("image", size, usage.image, usage.total, budget)
            prepared.append(part)
            continue

        if part_type == "file_path":
            prepared.append(_prepare_file_path_part(part, uploads_dir=uploads_dir, budget=budget, usage=usage))
            continue

        size = len(str(part).encode("utf-8"))
        usage.total += size
        _enforce_budget("other", size, usage.total, usage.total, budget)
        prepared.append(part)

    return prepared


def _prepare_file_path_part(
    part: dict[str, Any],
    *,
    uploads_dir: Path | None,
    budget: PublicApiConfig,
    usage: MessageUsage,
) -> dict[str, Any]:
    raw_path = str(part.get("path") or "")
    if uploads_dir is None:
        raise AttachmentRejectedError("file_path attachments are not available for this conversation")

    try:
        filename = _upload_filename(raw_path, uploads_dir)
    except ValueError as exc:
        raise AttachmentRejectedError(str(exc)) from exc

    try:
        canonical = resolve_upload_file_no_symlink(uploads_dir, filename)
    except FileNotFoundError as exc:
        raise AttachmentRejectedError(f"uploaded file not found: {filename}", code="file_not_found") from exc
    except UnsafeUploadPathError as exc:
        raise AttachmentRejectedError(str(exc), code="unsafe_file_path") from exc

    extension = canonical.suffix.lower()
    virtual_path = f"{VIRTUAL_PATH_PREFIX}/uploads/{filename}"

    if extension in VIDEO_EXTENSIONS:
        # Reference-only: no inline base64, no frame sampling this release.
        size = len(virtual_path.encode("utf-8")) + len(str(part.get("name") or "").encode("utf-8"))
        usage.video += size
        usage.total += size
        _enforce_budget("video", size, usage.video, usage.total, budget)
        return {**part, "path": virtual_path, "name": part.get("name") or filename}

    if extension in IMAGE_MIME_BY_EXTENSION:
        mime_type, image_bytes = _probe_image(uploads_dir, filename)
        size = _base64_length(image_bytes) + len(f"data:{mime_type};base64,")
        usage.image += size
        usage.total += size
        _enforce_budget("image", size, usage.image, usage.total, budget)
        return {
            **part,
            "path": virtual_path,
            "name": part.get("name") or filename,
            "content_type": mime_type,
        }

    # Non-media uploads stay read-only references; the model reads them with
    # the sandbox file tools.
    size = len(virtual_path.encode("utf-8"))
    usage.total += size
    _enforce_budget("other", size, usage.total, usage.total, budget)
    return {**part, "path": virtual_path, "name": part.get("name") or filename}
