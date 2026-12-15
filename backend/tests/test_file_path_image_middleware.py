"""Model-boundary materialisation of file_path images + vision capability guard."""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

from deerflow.agents.middlewares.file_path_image_middleware import FilePathImageMiddleware
from deerflow.agents.middlewares.vision_capability_middleware import (
    VisionCapabilityMiddleware,
    vision_unsupported_notice,
)
from deerflow.config.paths import Paths
from deerflow.runtime.user_context import get_effective_user_id

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x01\x02\x03\x04"


class _Request:
    def __init__(self, messages, thread_id: str | None = "thread-1"):
        self.messages = messages
        self.runtime = SimpleNamespace(context={"thread_id": thread_id} if thread_id else {})

    def override(self, **kwargs):
        clone = _Request(self.messages, self.runtime.context.get("thread_id"))
        for key, value in kwargs.items():
            setattr(clone, key, value)
        return clone


def _prepare_upload(tmp_path, filename: str = "photo.png") -> tuple[Paths, str]:
    paths = Paths(base_dir=tmp_path)
    thread_id = "thread-1"
    uploads = paths.sandbox_uploads_dir(thread_id, user_id=get_effective_user_id())
    uploads.mkdir(parents=True, exist_ok=True)
    (uploads / filename).write_bytes(PNG_BYTES)
    return paths, thread_id


def test_current_turn_image_is_materialised_for_the_model_only(tmp_path):
    paths, thread_id = _prepare_upload(tmp_path)
    middleware = FilePathImageMiddleware(base_dir=str(tmp_path))
    message = HumanMessage(
        content=[
            {"type": "text", "text": "这是什么"},
            {"type": "file_path", "path": "/mnt/user-data/uploads/photo.png"},
        ]
    )
    request = _Request([message], thread_id=thread_id)

    augmented = middleware._augment_request(request)

    sent = augmented.messages[0].content
    assert sent[0] == {"type": "text", "text": "这是什么"}
    assert sent[1]["type"] == "image_url"
    expected = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii")
    assert sent[1]["image_url"]["url"] == expected
    # Persisted history is untouched: the original message keeps the reference.
    assert message.content[1]["type"] == "file_path"


def test_non_image_reference_is_left_alone(tmp_path):
    paths, thread_id = _prepare_upload(tmp_path)
    middleware = FilePathImageMiddleware(base_dir=str(tmp_path))
    request = _Request([HumanMessage(content=[{"type": "file_path", "path": "notes.txt"}])], thread_id=thread_id)

    assert middleware._augment_request(request) is request


def test_missing_upload_falls_back_to_the_reference(tmp_path):
    paths, thread_id = _prepare_upload(tmp_path)
    middleware = FilePathImageMiddleware(base_dir=str(tmp_path))
    request = _Request([HumanMessage(content=[{"type": "file_path", "path": "absent.png"}])], thread_id=thread_id)

    assert middleware._augment_request(request) is request


def test_non_vision_model_receives_explicit_capability_notice():
    middleware = VisionCapabilityMiddleware(model_name="text-only", supports_vision=False)
    message = HumanMessage(
        content=[
            {"type": "text", "text": "看图"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}},
            {"type": "file_path", "path": "/mnt/user-data/uploads/photo.png"},
        ]
    )
    request = _Request([message])

    guarded = middleware._guard(request)

    sent = guarded.messages[0].content
    assert [part["type"] for part in sent] == ["text", "text"]
    notice = sent[1]["text"]
    assert "vision_not_supported" in notice
    assert "text-only" in notice
    assert "不支持图片识别" in notice
    assert "切换到支持视觉的模型" in notice
    # History is untouched.
    assert message.content[1]["type"] == "image_url"


def test_vision_model_keeps_images():
    middleware = VisionCapabilityMiddleware(model_name="vision-model", supports_vision=True)
    message = HumanMessage(
        content=[
            {"type": "text", "text": "看图"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}},
        ]
    )
    request = _Request([message])

    assert middleware._guard(request) is request


def test_text_only_turn_is_untouched_for_non_vision_models():
    middleware = VisionCapabilityMiddleware(model_name="text-only", supports_vision=False)
    request = _Request([HumanMessage(content="纯文本")])

    assert middleware._guard(request) is request


def test_notice_is_readable_and_mentions_alternatives():
    notice = vision_unsupported_notice("m", 3)

    assert "3 张图片" in notice
    assert "转成文字描述" in notice


@pytest.mark.parametrize("supports_vision", [True, False])
@pytest.mark.asyncio
async def test_async_wrapper_delegates_the_guarded_request(supports_vision: bool):
    middleware = VisionCapabilityMiddleware(model_name="m", supports_vision=supports_vision)
    request = _Request([HumanMessage(content="hi")])
    seen = {}

    async def handler(req):
        seen["messages"] = req.messages
        return "ok"

    assert await middleware.awrap_model_call(request, handler) == "ok"
    assert seen["messages"] == request.messages
