"""Attachment handling for the credential-scoped public Agent API.

Two problems are solved here, both before the graph input is built:

1. ``file_path`` parts must resolve to the *current conversation's* uploads
   directory. The reference is validated (traversal, absolute escape, symlink,
   extension + magic bytes) and canonicalised to the stable sandbox virtual
   path, so the stored history keeps only a reference — never inline base64.
   The actual ``data:`` URI is produced on the model boundary
   (``FilePathImageMiddleware``), which keeps checkpoints small and avoids
   re-billing the same image on every later turn.

2. Inline ``image_url`` references must be a public HTTP(S) URL or a base64
   ``data:`` URI of a supported image type. The reference is handed to the
   model provider, so an unchecked value could point it at an arbitrary
   scheme or at a loopback / link-local address.

3. One run request is bounded by four independent budgets:
   ``text_bytes`` / ``image_bytes`` / ``video_bytes`` / ``total_bytes``.
   Validation order is: single part type ceiling -> cumulative type ceiling ->
   whole-request ceiling. Video is reference-only in this release.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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
# Number of bytes decoded from an inline ``data:`` image URI to prove that the
# payload really is an image of the declared type.
_INLINE_HEAD_PROBE_BYTES = 16

# An inline image reference may only be a public HTTP(S) URL or a base64
# ``data:`` URI carrying a supported image type.
ALLOWED_IMAGE_URL_SCHEMES = frozenset({"http", "https"})
ALLOWED_INLINE_IMAGE_TYPES = frozenset(IMAGE_MIME_BY_EXTENSION.values())
_BLOCKED_REMOTE_HOSTNAMES = frozenset(
    {
        "localhost",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)
# The characters a base64 payload may consist of (the padding is checked
# separately, because it is only legal at the very end of the payload).
_BASE64_ALPHABET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")
# C0 control characters and DEL are never legal in a URL, a data URI or a
# base64 payload.  A compiled pattern scans a multi-megabyte payload at C speed,
# where the equivalent Python loop costs seconds.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
# Whitespace an encoder may legally insert into a base64 payload (RFC 2045
# wraps at 76 characters).  It is removed *before* the control-character scan of
# a data URI, so a line-wrapped payload is accepted while every other C0 control
# character (and DEL) is still rejected.
_INLINE_PAYLOAD_WHITESPACE_CHARACTERS = "\t\n\v\f\r "
_INLINE_PAYLOAD_WHITESPACE = str.maketrans("", "", _INLINE_PAYLOAD_WHITESPACE_CHARACTERS)


def _has_control_characters(text: str) -> bool:
    """Return ``True`` when *text* carries a C0 control character or DEL."""
    return _CONTROL_CHARACTERS.search(text) is not None


def _parse_ip_literal(name: str) -> ipaddress._BaseAddress | None:
    """Parse *name* as an IP address literal.

    Besides the dotted-quad / IPv6 forms, every notation ``inet_aton`` accepts
    is resolved as well: ``2130706433``, ``0x7f000001``, ``127.1``,
    ``0177.0.0.1`` and ``017700000001`` are all ``127.0.0.1``.  A URL host is
    resolved by the *provider*, so a host that only looks like a harmless name
    can still point at the loopback interface.
    """
    try:
        return ipaddress.ip_address(name)
    except ValueError:
        pass
    parts = name.split(".")
    if not 1 <= len(parts) <= 4:
        return None
    values: list[int] = []
    for part in parts:
        if not part:
            return None
        try:
            if part.lower().startswith("0x"):
                values.append(int(part, 16))
            elif len(part) > 1 and part.startswith("0"):
                values.append(int(part, 8))
            else:
                values.append(int(part, 10))
        except ValueError:
            return None
    # ``inet_aton`` semantics: the leading parts are one octet each, the last
    # part fills whatever remains of the 32 bits.
    last_width = {1: 32, 2: 24, 3: 16, 4: 8}[len(values)]
    if any(value > 0xFF for value in values[:-1]) or values[-1] >= (1 << last_width):
        return None
    packed = 0
    for value in values[:-1]:
        packed = (packed << 8) | value
    packed = (packed << last_width) | values[-1]
    return ipaddress.IPv4Address(packed)


def _is_blocked_remote_host(host: str) -> bool:
    """Return ``True`` for hosts that are not publicly reachable.

    Only a globally routable address is forwarded to the provider: loopback,
    link-local (which includes the cloud metadata address), private, carrier
    grade NAT, reserved and multicast ranges are all rejected by requiring
    ``is_global``.  A trailing dot (``localhost.``) and the ``inet_aton``
    notations of an address are resolved to the same host, so they are rejected
    as well — and a numeric-only host that is not a parseable address is
    refused instead of being forwarded as a hopeful DNS name.
    """
    name = (host or "").strip().lower().strip("[]")
    name = name.rstrip(".")  # "localhost." resolves to "localhost"
    if not name:
        return True
    if name in _BLOCKED_REMOTE_HOSTNAMES or name.endswith(".localhost"):
        return True
    address = _parse_ip_literal(name)
    if address is None:
        # libc resolves a numeric-only host (e.g. an octal address the parser
        # above cannot pin down) to some address, so it is never a real name.
        return not any(character.isalpha() for character in name)
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped
        if mapped is not None:
            address = mapped
    # ``is_global`` covers carrier grade NAT and the documentation/benchmark
    # ranges on every supported Python, but only some versions also treat
    # multicast and reserved space as non-global, so both are spelled out.
    if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_private or address.is_reserved or address.is_multicast:
        return True
    return not address.is_global


def _split_inline_data_uri(raw: str) -> tuple[str, str]:
    """Split a ``data:`` image URI into ``(media_type, base64_payload)``.

    The declared media type must be a supported image type and the payload must
    be base64-encoded; anything else is rejected with ``invalid_image_url``.
    """
    # The whitespace an encoder may wrap a payload with is dropped first, so a
    # line-wrapped payload is not mistaken for a control-character injection; a
    # C0 control character that is not whitespace still rejects the URI.
    if _has_control_characters(raw.translate(_INLINE_PAYLOAD_WHITESPACE)):
        raise AttachmentRejectedError("inline image data URI contains control characters", code="invalid_image_url")
    header, separator, payload = raw.partition(",")
    if not separator:
        raise AttachmentRejectedError("inline image data URI is missing its payload", code="invalid_image_url")
    parameters = [item.strip() for item in header[len("data:") :].split(";")]
    media_type = (parameters[0] if parameters else "").lower()
    if media_type not in ALLOWED_INLINE_IMAGE_TYPES:
        raise AttachmentRejectedError(
            f"inline image type {media_type or '(none)'!r} is not supported; "
            f"use one of {sorted(ALLOWED_INLINE_IMAGE_TYPES)}",
            code="invalid_image_url",
        )
    if "base64" not in {item.lower() for item in parameters[1:]}:
        raise AttachmentRejectedError("inline image data URI must be base64-encoded", code="invalid_image_url")
    return media_type, "".join(payload.split())


def _base64_payload_size(payload: str) -> int:
    """Return the exact number of raw bytes carried by a base64 *payload*.

    The whole payload is validated — alphabet, padding and length — and the
    size is derived from the *real* trailing padding only.  A ``=`` in the
    middle of the payload is not padding: counting it as such would let a
    caller hide bytes from the budget, and skipping the alphabet check would
    let arbitrary bytes reach the provider behind a valid-looking header.

    Trailing padding that an SDK stripped is restored before the checks below
    run, so a payload of length ``4n+2`` / ``4n+3`` is accepted and billed for
    exactly the bytes it decodes to.  Only a *missing* ``=`` is restored: a
    length of ``4n+1`` cannot come from valid base64 and a payload that still
    carries ``=`` must already be padded, so both stay rejected.
    """
    if not payload:
        raise AttachmentRejectedError("inline image data URI payload is empty", code="invalid_image_url")
    body = payload.rstrip("=")
    padding = len(payload) - len(body)
    missing = -len(payload) % 4
    if missing:
        if padding or missing == 3:
            raise AttachmentRejectedError(
                "inline image data URI payload is not valid base64",
                code="invalid_image_url",
            )
        payload += "=" * missing
    if padding > 2 or not set(body) <= _BASE64_ALPHABET:
        raise AttachmentRejectedError(
            "inline image data URI payload is not valid base64",
            code="invalid_image_url",
        )
    # ``payload`` now carries every ``=`` it needs, so the padding that was
    # missing in the first place is subtracted as well: restoring it must not
    # change the billed size, which is the bytes the payload really decodes to.
    return (len(payload) // 4) * 3 - padding - missing


def _base64_decode_head(payload: str, count: int) -> bytes:
    """Decode the first *count* bytes of a base64 *payload*.

    Only the head is decoded: the size of an inline image is bounded before
    anything is materialised, so the full payload never has to be held in
    memory twice.
    """
    chunk = payload[: ((count + 2) // 3) * 4]
    padded = chunk + "=" * (-len(chunk) % 4)
    try:
        return base64.b64decode(padded, validate=True)[:count]
    except (binascii.Error, ValueError) as exc:
        raise AttachmentRejectedError(
            "inline image data URI payload is not valid base64",
            code="invalid_image_url",
        ) from exc


def _validate_inline_data_uri(raw: str) -> str:
    """Validate a ``data:`` URI that is meant to carry an image.

    The payload is validated as well (base64, size, magic bytes): the
    reference is forwarded to the model provider, so an unchecked payload
    would let arbitrary bytes reach it behind a valid-looking header.
    """
    _inspect_inline_data_uri(raw)
    return raw


def _inspect_inline_data_uri(raw: str) -> tuple[str, int, str]:
    """Validate an inline ``data:`` image URI and return ``(mime, bytes, payload)``.

    The payload is size-checked *before* it is forwarded to the model
    provider, and its magic bytes must match the declared media type, so a
    caller cannot smuggle arbitrary bytes through an ``image_url`` part.
    ``payload`` is the validated base64 body with encoder whitespace removed;
    callers rebuild the canonical URI from it.
    """
    # Cheap upper bound before any character-level scan: an ``n``-character
    # base64 payload never decodes to more than ``n * 3 // 4`` bytes (the two
    # bytes of slack absorb the final quantum), so an oversized payload is
    # rejected without walking it.  Encoder line wrapping is not payload, so
    # it is removed from the length first: a wrapped payload has to be judged
    # by the bytes it decodes to, not by its line width.
    _, separator, raw_payload = raw.partition(",")
    if separator:
        stripped_length = len(raw_payload) - sum(raw_payload.count(character) for character in _INLINE_PAYLOAD_WHITESPACE_CHARACTERS)
        if stripped_length * 3 // 4 > MAX_INLINE_IMAGE_BYTES + 2:
            raise AttachmentRejectedError(
                f"inline image is above the {MAX_INLINE_IMAGE_BYTES}-byte inline ceiling",
                code="attachment_too_large",
            )
    media_type, payload = _split_inline_data_uri(raw)
    decoded_size = _base64_payload_size(payload)
    if decoded_size > MAX_INLINE_IMAGE_BYTES:
        raise AttachmentRejectedError(
            f"inline image is {decoded_size} bytes, above the {MAX_INLINE_IMAGE_BYTES}-byte inline ceiling",
            code="attachment_too_large",
        )
    detected_mime = detect_image_mime(_base64_decode_head(payload, _INLINE_HEAD_PROBE_BYTES))
    if detected_mime is None:
        raise AttachmentRejectedError(
            "inline image contents are not a supported image format",
            code="invalid_image_url",
        )
    if detected_mime != media_type:
        raise AttachmentRejectedError(
            f"inline image contents are {detected_mime}, but the data URI declares {media_type}",
            code="invalid_image_url",
        )
    return media_type, decoded_size, payload


def validate_image_url(url: str) -> str:
    """Validate an inline image reference and return it unchanged.

    Accepts a public HTTP(S) URL or a base64 ``data:`` URI of a supported image
    type. Every other value is rejected with ``invalid_image_url``: the
    reference is handed to the model provider, so an unchecked value would let
    a caller point the provider at an arbitrary scheme, at a missing host, or
    at a loopback / link-local address.
    """
    raw = (url or "").strip()
    if not raw:
        raise AttachmentRejectedError("image_url is empty", code="invalid_image_url")
    if raw.lower().startswith("data:"):
        # The inline validator scans the very same string for control
        # characters, so scanning here first would walk a multi-megabyte
        # payload twice.
        return _validate_inline_data_uri(raw)
    if _has_control_characters(raw):
        raise AttachmentRejectedError("image_url contains control characters", code="invalid_image_url")

    try:
        parts = urlsplit(raw)
        host = parts.hostname or ""
    except ValueError as exc:
        raise AttachmentRejectedError("image_url is not a valid URL", code="invalid_image_url") from exc

    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_IMAGE_URL_SCHEMES:
        raise AttachmentRejectedError(
            f"image_url scheme {scheme or '(none)'!r} is not supported; use http, https or a data: image URI",
            code="invalid_image_url",
        )
    if not host:
        raise AttachmentRejectedError("image_url must include a host", code="invalid_image_url")
    if parts.username or parts.password:
        raise AttachmentRejectedError("image_url must not embed credentials", code="invalid_image_url")
    if _is_blocked_remote_host(host):
        raise AttachmentRejectedError(
            f"image_url host {host!r} is not a publicly reachable address",
            code="invalid_image_url",
        )
    return raw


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
            nested = part.get("image_url")
            url = str(nested.get("url") or "") if isinstance(nested, dict) else ""
            if url.lower().startswith("data:"):
                # Only a declared image type counts as an image; a ``data:``
                # URI of any other type is rejected by the validation instead
                # of silently counting towards the vision capability check.
                media_type = url[len("data:") :].split(";", 1)[0].split(",", 1)[0].strip().lower()
                if media_type not in ALLOWED_INLINE_IMAGE_TYPES:
                    continue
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
        sandbox virtual path. An inline ``data:`` image is validated and
        canonicalised (encoder whitespace removed, padding restored) so the
        provider receives exactly the bytes that were billed; a ``file_path``
        image materialises its ``data:`` URI only for the model call.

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
            replacement = part
            if url.lower().startswith("data:"):
                # An inline image is charged by its materialised size, and its
                # payload has to be a real image of the declared type.
                mime_type, decoded_size, payload = _inspect_inline_data_uri(url)
                # Forward exactly what was billed: encoder line wrapping removed
                # and the padding restored, so the provider decodes the same
                # bytes ``usage.image`` is charged for.
                canonical_url = f"data:{mime_type};base64,{payload}{'=' * (-len(payload) % 4)}"
                size = _base64_length(decoded_size) + len(f"data:{mime_type};base64,")
                replacement = {**part, "image_url": {**nested, "url": canonical_url}}
            else:
                validate_image_url(url)
                size = len(url.encode("utf-8"))
            usage.image += size
            usage.total += size
            _enforce_budget("image", size, usage.image, usage.total, budget)
            prepared.append(replacement)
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
