"""Public-API attachments: file_path materialisation validation + four budgets."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.gateway.external.attachments import (
    AttachmentBudgetError,
    AttachmentRejectedError,
    count_image_parts,
    prepare_message_content,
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


def test_vision_supported_model_accepts_images():
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]

    _ensure_model_supports_images(content, model_name="vision-model", app_config=_app_config_with_vision(True))


def test_non_vision_model_rejects_images_with_capability_error():
    content = [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]

    with pytest.raises(HTTPException) as excinfo:
        _ensure_model_supports_images(content, model_name="text-only", app_config=_app_config_with_vision(False))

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


def test_text_only_message_needs_no_vision():
    _ensure_model_supports_images(
        [{"type": "text", "text": "hi"}],
        model_name="text-only",
        app_config=_app_config_with_vision(False),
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
