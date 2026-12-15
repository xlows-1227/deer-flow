from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.channels.feishu import FEISHU_P2P_WELCOME_TEXT, FeishuChannel, _default_websocket_session_factory
from app.channels.message_bus import MessageBus


class _Deduplicator:
    async def claim(self, binding_id: str, event_id: str, *, system_scope: object) -> bool:
        return True


def _channel(tmp_path) -> FeishuChannel:
    return FeishuChannel(
        MessageBus(),
        app_id="app-id",
        app_secret="app-secret",
        verification_token="verification-token",
        binding_id="binding-1",
        agent_id="agent-1",
        event_deduplicator=_Deduplicator(),
        websocket_session_factory=lambda **_kwargs: SimpleNamespace(),
        welcome_store_path=tmp_path / "welcome.json",
    )


def _event(chat_id: str) -> SimpleNamespace:
    return SimpleNamespace(event=SimpleNamespace(chat_id=chat_id))


@pytest.mark.asyncio
async def test_p2p_welcome_sent_once_per_chat_across_restart(tmp_path, monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    async def fake_create_text(chat_id: str, text: str) -> None:
        calls.append((chat_id, text))

    channel = _channel(tmp_path)
    channel._main_loop = asyncio.get_running_loop()
    monkeypatch.setattr(channel, "_create_text", fake_create_text)

    channel._on_p2p_chat_entered(_event("oc_chat_1"))
    # 同一次进入的重复投递不应再发
    channel._on_p2p_chat_entered(_event("oc_chat_1"))
    await asyncio.sleep(0.05)

    assert calls == [("oc_chat_1", FEISHU_P2P_WELCOME_TEXT)]
    assert channel._welcome_store.is_sent("oc_chat_1") is True

    # 模拟进程重启：同一存储路径的新实例不应重复发送
    restarted = _channel(tmp_path)
    restarted._main_loop = asyncio.get_running_loop()
    monkeypatch.setattr(restarted, "_create_text", fake_create_text)
    restarted._on_p2p_chat_entered(_event("oc_chat_1"))
    await asyncio.sleep(0.05)

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_p2p_welcome_send_failure_is_swallowed_and_retryable(tmp_path, monkeypatch) -> None:
    attempts = 0

    async def failing_create_text(chat_id: str, text: str) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("boom")

    channel = _channel(tmp_path)
    channel._main_loop = asyncio.get_running_loop()
    monkeypatch.setattr(channel, "_create_text", failing_create_text)

    # 不抛异常（否则飞书会认为事件处理失败并重投）
    channel._on_p2p_chat_entered(_event("oc_chat_2"))
    await asyncio.sleep(0.05)

    assert attempts == 1
    assert channel._welcome_store.is_sent("oc_chat_2") is False

    # 失败后释放标记，下一次进入可重试
    channel._on_p2p_chat_entered(_event("oc_chat_2"))
    await asyncio.sleep(0.05)

    assert attempts == 2


@pytest.mark.asyncio
async def test_p2p_welcome_skipped_when_main_loop_not_running(tmp_path) -> None:
    channel = _channel(tmp_path)
    channel._main_loop = None

    channel._on_p2p_chat_entered(_event("oc_chat_3"))

    assert channel._welcome_store.is_sent("oc_chat_3") is False


def test_websocket_factory_registers_p2p_entered_handler() -> None:
    session = _default_websocket_session_factory(
        app_id="app-id",
        app_secret="app-secret",
        domain="https://open.feishu.cn",
        message_handler=lambda event: None,
        encrypt_key="",
        verification_token="",
        p2p_chat_entered_handler=lambda event: None,
    )

    assert "p2.im.chat.access_event.bot_p2p_chat_entered_v1" in session._event_handler._processorMap
