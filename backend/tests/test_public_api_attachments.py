"""Public-API attachments: file_path materialisation validation + four budgets."""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.gateway.external import attachments as attachments_module
from app.gateway.external.attachments import (
    AttachmentBudgetError,
    AttachmentRejectedError,
    MessageUsage,
    count_image_parts,
    prepare_message_content,
    validate_image_url,
)
from app.gateway.routers.agent_public_api import _ensure_model_supports_images, _vision_unsupported_error
from deerflow.config.paths import VIRTUAL_PATH_PREFIX
from deerflow.config.public_api_config import PublicApiConfig

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32


@pytest.fixture()
def uploads_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "uploads"
    directory.mkdir()
    (directory / "photo.png").write_bytes(PNG_BYTES)
    (directory / "photo.jpg").write_bytes(JPEG_BYTES)
    (directory / "clip.mp4").write_bytes(b"\x00" * 64)
    (directory / "notes.txt").write_text("hello", encoding="utf-8")
    return directory


def _budget(**overrides) -> PublicApiConfig:
    defaults = {
        "text_bytes": 100_000,
        "image_bytes": 1_000_000,
        "video_bytes": 10_000,
        "total_bytes": 2_000_000,
    }
    defaults.update(overrides)
    return PublicApiConfig(**defaults)


def _image_part(name: str) -> dict:
    return {"type": "file_path", "path": name}


@pytest.mark.asyncio
async def test_image_file_path_is_canonicalised_to_virtual_path(uploads_dir: Path):
    content = [{"type": "text", "text": "看看这张图"}, _image_part("photo.png")]

    prepared = await prepare_message_content(content, uploads_dir=uploads_dir, budget=_budget())

    image_part = prepared[1]
    assert image_part["path"] == f"{VIRTUAL_PATH_PREFIX}/uploads/photo.png"
    assert image_part["content_type"] == "image/png"
    # History keeps the reference, never an inline data URI.
    assert "data:" not in image_part["path"]


@pytest.mark.asyncio
async def test_absolute_upload_path_inside_uploads_dir_is_accepted(uploads_dir: Path):
    absolute = str(uploads_dir / "photo.jpg")

    prepared = await prepare_message_content(
        [_image_part(absolute)], uploads_dir=uploads_dir, budget=_budget()
    )

    assert prepared[0]["path"] == f"{VIRTUAL_PATH_PREFIX}/uploads/photo.jpg"


@pytest.mark.asyncio
async def test_parent_traversal_is_rejected(uploads_dir: Path):
    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([_image_part("../../etc/passwd")], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "invalid_file_path"


@pytest.mark.asyncio
async def test_absolute_path_outside_uploads_dir_is_rejected(uploads_dir: Path, tmp_path: Path):
    outside = tmp_path / "secret.png"
    outside.write_bytes(PNG_BYTES)

    with pytest.raises(AttachmentRejectedError):
        await prepare_message_content([_image_part(str(outside))], uploads_dir=uploads_dir, budget=_budget())


@pytest.mark.asyncio
async def test_symlink_is_rejected(uploads_dir: Path, tmp_path: Path):
    target = tmp_path / "outside.png"
    target.write_bytes(PNG_BYTES)
    link = uploads_dir / "link.png"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip(f"symlink creation is not permitted on this platform: {sys.platform}")

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([_image_part("link.png")], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "unsafe_file_path"


@pytest.mark.asyncio
async def test_extension_and_magic_bytes_must_agree(uploads_dir: Path):
    (uploads_dir / "fake.png").write_bytes(JPEG_BYTES)

    with pytest.raises(AttachmentRejectedError):
        await prepare_message_content([_image_part("fake.png")], uploads_dir=uploads_dir, budget=_budget())


@pytest.mark.asyncio
async def test_unknown_extension_is_not_treated_as_image(uploads_dir: Path):
    prepared = await prepare_message_content(
        [{"type": "file_path", "path": "notes.txt"}], uploads_dir=uploads_dir, budget=_budget()
    )

    assert prepared[0]["path"] == f"{VIRTUAL_PATH_PREFIX}/uploads/notes.txt"
    assert "content_type" not in prepared[0]


@pytest.mark.asyncio
async def test_missing_upload_reports_file_not_found(uploads_dir: Path):
    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([_image_part("absent.png")], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "file_not_found"


@pytest.mark.asyncio
async def test_video_reference_only_and_budgeted(uploads_dir: Path):
    prepared = await prepare_message_content(
        [{"type": "file_path", "path": "clip.mp4"}], uploads_dir=uploads_dir, budget=_budget()
    )

    assert prepared[0]["path"] == f"{VIRTUAL_PATH_PREFIX}/uploads/clip.mp4"
    assert "content_type" not in prepared[0]


@pytest.mark.asyncio
async def test_inline_video_data_uri_is_rejected(uploads_dir: Path):
    part = {"type": "image_url", "image_url": {"url": "data:video/mp4;base64,AAAA"}}

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([part], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "video_inline_unsupported"


@pytest.mark.asyncio
async def test_public_https_image_url_is_accepted(uploads_dir: Path):
    part = {"type": "image_url", "image_url": {"url": "https://example.test/photo.png"}}

    prepared = await prepare_message_content([part], uploads_dir=uploads_dir, budget=_budget())

    assert prepared == [part]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.test/photo.png",
        "javascript:alert(1)",
        "https:///photo.png",
        "https://user:secret@example.test/photo.png",
        "http://127.0.0.1/photo.png",
        "http://localhost/photo.png",
        "http://169.254.169.254/latest/meta-data",
        "data:text/plain;base64,AAAA",
        "data:image/svg+xml;base64,AAAA",
        "data:image/png,AAAA",
        "data:image/png;base64",
    ],
)
async def test_unsafe_image_urls_are_rejected(uploads_dir: Path, url: str):
    part = {"type": "image_url", "image_url": {"url": url}}

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([part], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "invalid_image_url"


@pytest.mark.asyncio
async def test_image_url_with_control_characters_is_rejected(uploads_dir: Path):
    part = {"type": "image_url", "image_url": {"url": "https://example.test/a.png\nX-Injected: 1"}}

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([part], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "invalid_image_url"


def test_validate_image_url_returns_the_reference_unchanged():
    payload = base64.b64encode(PNG_BYTES).decode("ascii")
    assert validate_image_url("https://example.test/a.png") == "https://example.test/a.png"
    assert validate_image_url(f"data:image/png;base64,{payload}") == f"data:image/png;base64,{payload}"


def test_validate_image_url_rejects_an_invalid_inline_payload():
    """The payload is validated as well: it is what the provider receives."""
    payload = base64.b64encode(PNG_BYTES).decode("ascii") + "=" * 2_000

    with pytest.raises(AttachmentRejectedError) as excinfo:
        validate_image_url(f"data:image/png;base64,{payload}")

    assert excinfo.value.code == "invalid_image_url"


def test_inline_data_uri_above_the_old_five_thousand_char_cap_is_accepted():
    """The schema cap must follow the attachment budget, not a hard-coded 5 000."""
    from app.gateway.routers import agent_public_api as api

    payload = "data:image/png;base64," + ("A" * 6_000)
    body = api.AgentRunCreateRequest(
        message=[
            {"type": "text", "text": "看看这张图"},
            {"type": "image_url", "image_url": {"url": payload}},
        ]
    )

    assert body.message[1].image_url.url == payload


def test_message_byte_cap_follows_the_configured_attachment_budget(monkeypatch):
    from deerflow import config as deerflow_config
    from app.gateway.routers import agent_public_api as api

    monkeypatch.setattr(
        deerflow_config,
        "get_app_config",
        lambda: SimpleNamespace(public_api=SimpleNamespace(total_bytes=64)),
    )

    with pytest.raises(ValueError, match="exceeds 64 bytes"):
        api.AgentRunCreateRequest(message=[{"type": "text", "text": "x" * 200}])


@pytest.mark.asyncio
async def test_single_part_text_limit_reports_which(uploads_dir: Path):
    content = [{"type": "text", "text": "x" * 50}]

    with pytest.raises(AttachmentBudgetError) as excinfo:
        await prepare_message_content(content, uploads_dir=uploads_dir, budget=_budget(text_bytes=10))

    assert excinfo.value.which == "text_bytes"


@pytest.mark.asyncio
async def test_cumulative_image_limit_reports_which(uploads_dir: Path):
    # Each image alone is fine; together they exceed image_bytes.
    image_size = len("data:image/png;base64,") + 4 * ((len(PNG_BYTES) + 2) // 3)
    content = [_image_part("photo.png"), _image_part("photo.png")]

    with pytest.raises(AttachmentBudgetError) as excinfo:
        await prepare_message_content(
            content,
            uploads_dir=uploads_dir,
            budget=_budget(image_bytes=image_size + 1),
        )

    assert excinfo.value.which == "image_bytes"


@pytest.mark.asyncio
async def test_whole_request_limit_reports_total_bytes(uploads_dir: Path):
    content = [{"type": "text", "text": "ok"}, _image_part("photo.png")]

    with pytest.raises(AttachmentBudgetError) as excinfo:
        await prepare_message_content(content, uploads_dir=uploads_dir, budget=_budget(total_bytes=8))

    assert excinfo.value.which == "total_bytes"


@pytest.mark.asyncio
async def test_plain_string_message_is_budgeted(uploads_dir: Path):
    assert await prepare_message_content("hi", uploads_dir=uploads_dir, budget=_budget()) == "hi"

    with pytest.raises(AttachmentBudgetError) as excinfo:
        await prepare_message_content("x" * 20, uploads_dir=uploads_dir, budget=_budget(text_bytes=5))

    assert excinfo.value.which == "text_bytes"


def test_count_image_parts_counts_inline_and_referenced_images():
    content = [
        {"type": "text", "text": "a"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}},
        {"type": "file_path", "path": "photo.png"},
        {"type": "file_path", "path": "notes.txt"},
    ]

    assert count_image_parts(content) == 2


def _app_config_with_vision(value: bool):
    return SimpleNamespace(get_model_config=lambda name: SimpleNamespace(supports_vision=value))


@pytest.mark.asyncio
async def test_vision_supported_model_accepts_images():
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]

    await _ensure_model_supports_images(content, model_name="vision-model", app_config=_app_config_with_vision(True))


@pytest.mark.asyncio
async def test_non_vision_model_rejects_images_with_capability_error():
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]

    with pytest.raises(HTTPException) as excinfo:
        await _ensure_model_supports_images(content, model_name="text-only", app_config=_app_config_with_vision(False))

    detail = excinfo.value.detail
    assert excinfo.value.status_code == 422
    assert detail["code"] == "vision_not_supported"
    assert detail["model"] == "text-only"
    assert detail["image_parts"] == 1
    assert "不支持图片识别" in detail["message"]
    # Must not be confused with a missing-file error.
    assert "不存在" not in detail["message"]


def test_vision_error_helper_is_structured():
    exc = _vision_unsupported_error(model_name="m", image_parts=2)

    assert exc.status_code == 422
    assert exc.detail["code"] == "vision_not_supported"
    assert exc.detail["supports_vision"] is False


@pytest.mark.asyncio
async def test_text_only_message_needs_no_vision():
    await _ensure_model_supports_images(
        [{"type": "text", "text": "hi"}],
        model_name="text-only",
        app_config=_app_config_with_vision(False),
    )


@pytest.mark.asyncio
async def test_a_user_model_is_resolved_through_the_effective_config(monkeypatch):
    """A published Agent on a per-user model must not look "unavailable"."""
    from app.gateway.routers import agent_public_api as api
    from deerflow.config import effective_config

    static_config = SimpleNamespace(get_model_config=lambda name: None)

    async def _fake_effective_config(*, user_id: str | None = None):
        return SimpleNamespace(get_model_config=lambda name: SimpleNamespace(supports_vision=True))

    monkeypatch.setattr(effective_config, "build_effective_app_config", _fake_effective_config)
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]

    await api._ensure_model_supports_images(
        content,
        model_name="user-model",
        app_config=static_config,
        owner_user_id="owner-1",
    )


@pytest.mark.asyncio
async def test_prepare_attachments_resolves_the_conversation_thread_uploads_dir(monkeypatch, tmp_path: Path):
    from app.gateway.routers import agent_public_api as api
    from deerflow.config.paths import Paths

    paths = Paths(base_dir=tmp_path)
    monkeypatch.setattr(api, "get_paths", lambda: paths)
    thread_id = "thread-attach"
    uploads = paths.sandbox_uploads_dir(thread_id, user_id="owner-1")
    uploads.mkdir(parents=True, exist_ok=True)
    (uploads / "photo.png").write_bytes(PNG_BYTES)

    body = api.AgentRunCreateRequest(
        message=[
            {"type": "text", "text": "看看这张图"},
            {"type": "file_path", "path": "photo.png"},
        ]
    )

    content = await api._prepare_attachments(
        body,
        conversation={"thread_id": thread_id},
        owner_user_id="owner-1",
        app_config=None,
    )

    assert content[1]["path"] == f"{VIRTUAL_PATH_PREFIX}/uploads/photo.png"
    assert content[1]["content_type"] == "image/png"


def _inline_image_uri(payload: bytes, media_type: str = "image/png") -> str:
    return f"data:{media_type};base64," + base64.b64encode(payload).decode("ascii")


@pytest.mark.asyncio
async def test_inline_image_data_uri_is_accepted_and_charged_by_its_materialised_size(uploads_dir: Path):
    usage = MessageUsage()
    content = [{"type": "image_url", "image_url": {"url": _inline_image_uri(PNG_BYTES)}}]

    prepared = await prepare_message_content(content, uploads_dir=uploads_dir, budget=_budget(), usage=usage)

    assert prepared[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert usage.image == 4 * ((len(PNG_BYTES) + 2) // 3) + len("data:image/png;base64,")


@pytest.mark.asyncio
async def test_inline_image_data_uri_with_foreign_magic_bytes_is_rejected(uploads_dir: Path):
    url = _inline_image_uri(JPEG_BYTES)

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": url}}], uploads_dir=uploads_dir, budget=_budget()
        )

    assert excinfo.value.code == "invalid_image_url"


@pytest.mark.asyncio
async def test_inline_image_data_uri_that_is_not_an_image_is_rejected(uploads_dir: Path):
    url = _inline_image_uri(b"this is not an image")

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": url}}], uploads_dir=uploads_dir, budget=_budget()
        )

    assert excinfo.value.code == "invalid_image_url"


@pytest.mark.asyncio
async def test_inline_image_data_uri_above_the_inline_ceiling_is_rejected(monkeypatch, uploads_dir: Path):
    monkeypatch.setattr(attachments_module, "MAX_INLINE_IMAGE_BYTES", 8)
    url = _inline_image_uri(PNG_BYTES)

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": url}}], uploads_dir=uploads_dir, budget=_budget()
        )

    assert excinfo.value.code == "attachment_too_large"


@pytest.mark.asyncio
async def test_uploaded_image_above_the_inline_ceiling_is_rejected(monkeypatch, uploads_dir: Path):
    monkeypatch.setattr(attachments_module, "MAX_INLINE_IMAGE_BYTES", 4)

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([_image_part("photo.png")], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "attachment_too_large"


def test_count_image_parts_ignores_a_data_uri_that_is_not_an_image():
    content = [
        {"type": "image_url", "image_url": {"url": "data:text/plain;base64,AAAA"}},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}},
    ]

    assert count_image_parts(content) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "http://localhost./photo.png",
        "http://2130706433/photo.png",
        "http://0x7f000001/photo.png",
        "http://10.0.0.5/photo.png",
        "http://192.168.1.10/photo.png",
        "http://172.16.0.1/photo.png",
        "http://240.0.0.1/photo.png",
        "http://[::ffff:127.0.0.1]/photo.png",
    ],
)
async def test_private_and_aliased_hosts_are_rejected(uploads_dir: Path, url: str):
    """A host that only looks like a name must not reach the provider."""
    part = {"type": "image_url", "image_url": {"url": url}}

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content([part], uploads_dir=uploads_dir, budget=_budget())

    assert excinfo.value.code == "invalid_image_url"


@pytest.mark.asyncio
async def test_inline_payload_with_padding_padding_trick_is_rejected(uploads_dir: Path):
    """Padding is only legal at the very end of the payload."""
    payload = base64.b64encode(PNG_BYTES).decode("ascii") + "=" * 2_000
    url = f"data:image/png;base64,{payload}"

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": url}}], uploads_dir=uploads_dir, budget=_budget()
        )

    assert excinfo.value.code == "invalid_image_url"


@pytest.mark.asyncio
async def test_inline_payload_that_is_not_base64_is_rejected(uploads_dir: Path):
    """A valid header must not smuggle arbitrary bytes to the provider."""
    payload = base64.b64encode(PNG_BYTES).decode("ascii")[:-8] + "!!!!!!!" + "A" * 8
    url = f"data:image/png;base64,{payload}"

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": url}}], uploads_dir=uploads_dir, budget=_budget()
        )

    assert excinfo.value.code == "invalid_image_url"


@pytest.mark.asyncio
async def test_inline_payload_size_is_counted_from_the_real_padding(uploads_dir: Path):
    """The charged size must match the real payload, not a padded estimate."""
    payload = base64.b64encode(PNG_BYTES).decode("ascii")
    url = f"data:image/png;base64,{payload}"
    usage = MessageUsage()

    await prepare_message_content(
        [{"type": "image_url", "image_url": {"url": url}}], uploads_dir=uploads_dir, budget=_budget(), usage=usage
    )

    assert usage.image == len(payload) + len("data:image/png;base64,")


def test_base64_payload_size_bills_the_decoded_bytes_not_the_restored_padding():
    """Restoring stripped ``=`` must not change the size charged against budget."""
    for size in (1, 4, 17):
        padded = base64.b64encode(b"\x00" * size).decode("ascii")
        assert attachments_module._base64_payload_size(padded) == size
        assert attachments_module._base64_payload_size(padded.rstrip("=")) == size


@pytest.mark.asyncio
async def test_inline_image_exactly_at_the_ceiling_is_accepted_with_and_without_padding(monkeypatch, uploads_dir: Path):
    monkeypatch.setattr(attachments_module, "MAX_INLINE_IMAGE_BYTES", len(PNG_BYTES))
    payload = base64.b64encode(PNG_BYTES).decode("ascii")

    for encoded in (payload, payload.rstrip("=")):
        prepared = await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}}],
            uploads_dir=uploads_dir,
            budget=_budget(),
        )
        assert prepared[0]["image_url"]["url"] == f"data:image/png;base64,{payload}"


@pytest.mark.asyncio
async def test_inline_image_one_byte_above_the_ceiling_is_rejected(monkeypatch, uploads_dir: Path):
    monkeypatch.setattr(attachments_module, "MAX_INLINE_IMAGE_BYTES", len(PNG_BYTES))
    payload = base64.b64encode(PNG_BYTES + b"\x00").decode("ascii").rstrip("=")

    with pytest.raises(AttachmentRejectedError) as excinfo:
        await prepare_message_content(
            [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{payload}"}}],
            uploads_dir=uploads_dir,
            budget=_budget(),
        )

    assert excinfo.value.code == "attachment_too_large"


@pytest.mark.asyncio
async def test_line_wrapped_inline_image_is_judged_by_its_decoded_size(monkeypatch, uploads_dir: Path):
    """The fast pre-check must not reject a wrapped payload that fits the ceiling."""
    monkeypatch.setattr(attachments_module, "MAX_INLINE_IMAGE_BYTES", len(PNG_BYTES))
    payload = base64.b64encode(PNG_BYTES).decode("ascii")
    wrapped = "\r\n".join(payload[index : index + 20] for index in range(0, len(payload), 20))

    prepared = await prepare_message_content(
        [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{wrapped}"}}],
        uploads_dir=uploads_dir,
        budget=_budget(),
    )

    assert prepared[0]["image_url"]["url"] == f"data:image/png;base64,{payload}"


@pytest.mark.asyncio
async def test_prepare_message_content_forwards_the_same_bytes_it_bills(uploads_dir: Path):
    """A corrected payload is written back, so forwarded size == ``usage.image``."""
    payload = base64.b64encode(PNG_BYTES).decode("ascii")
    wrapped = "\n".join(payload[index : index + 20] for index in range(0, len(payload), 20))
    usage = MessageUsage()

    prepared = await prepare_message_content(
        [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{wrapped}"}}],
        uploads_dir=uploads_dir,
        budget=_budget(),
        usage=usage,
    )

    forwarded = prepared[0]["image_url"]["url"]
    assert forwarded == f"data:image/png;base64,{payload}"
    assert usage.image == len(forwarded)
