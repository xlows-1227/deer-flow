from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain.chat_models import BaseChatModel

from deerflow.config.app_config import AppConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.models import factory as factory_module

PROD_MESSAGE = (
    "Error code: 400 - {'error': {'message': 'Unexpected reasoning effort high. "
    "Supported types are xhigh (default), medium, and low.'}}"
)


class _BadRequest(Exception):
    def __init__(self, message: str = PROD_MESSAGE, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@pytest.fixture(autouse=True)
def _reset_effort_learning_state():
    factory_module._learned_effort_allowlists.clear()
    factory_module._effort_learn_locks.clear()
    yield
    factory_module._learned_effort_allowlists.clear()
    factory_module._effort_learn_locks.clear()


class _RecordingModel:
    """Minimal async model whose first N calls fail with a provider 400."""

    def __init__(self, *, failures: int = 1, exc: Exception | None = None, effort: str = "high") -> None:
        self.reasoning_effort = effort
        self.calls: list[Any] = []
        self._failures = failures
        self._exc = exc

    async def _agenerate(self, messages, *args, **kwargs):
        self.calls.append(self.reasoning_effort)
        if self._failures > 0:
            self._failures -= 1
            raise self._exc or _BadRequest()
        return "ok"


# ---------------------------------------------------------------------------
# Error parsing / decisioning
# ---------------------------------------------------------------------------


def test_parse_supported_efforts_from_production_message():
    assert factory_module._parse_supported_efforts_from_error(PROD_MESSAGE) == [
        "xhigh",
        "medium",
        "low",
    ]


def test_parse_supported_efforts_ignores_model_lists():
    """A 400 listing model names must not be mistaken for an effort vocabulary."""
    text = "Error code: 400 - Allowed models: gpt-4o, gpt-4o-mini"
    assert factory_module._parse_supported_efforts_from_error(text) is None


def test_non_effort_400_does_not_trigger_recovery():
    exc = _BadRequest("Error code: 400 - The model `gpt-x` does not exist")
    assert factory_module._plan_effort_recovery(exc) is None


# ---------------------------------------------------------------------------
# Learning + transparent retry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_learns_allowlist_and_retries_with_mapped_value(monkeypatch):
    persisted: list[tuple[str, str, tuple[str, ...]]] = []

    async def fake_persist(user_id: str, name: str, allowed: set[str]):
        persisted.append((user_id, name, tuple(sorted(allowed))))
        return set(allowed), True

    monkeypatch.setattr(factory_module, "_persist_learned_allowlist", fake_persist)
    monkeypatch.setattr(factory_module, "_effective_user_id", lambda: "u1")

    model = _RecordingModel(effort="high")
    factory_module._apply_reasoning_effort_autolearn(model, "strict-model")

    assert await model._agenerate([]) == "ok"
    assert model.calls == ["high", "xhigh"]
    assert persisted == [("u1", "strict-model", ("low", "medium", "xhigh"))]


@pytest.mark.asyncio
async def test_unparseable_rejection_drops_param_and_retries_once(monkeypatch):
    persisted: list[Any] = []

    async def fake_persist(user_id: str, name: str, allowed: set[str]):
        persisted.append((user_id, name, allowed))
        return set(allowed), True

    monkeypatch.setattr(factory_module, "_persist_learned_allowlist", fake_persist)
    monkeypatch.setattr(factory_module, "_effective_user_id", lambda: "u1")

    unparseable = _BadRequest(
        "Error code: 400 - Unexpected reasoning effort high. Supported types are unavailable."
    )
    model = _RecordingModel(exc=unparseable, effort="high")
    factory_module._apply_reasoning_effort_autolearn(model, "strict-model")

    assert await model._agenerate([]) == "ok"
    assert model.calls == ["high", None]
    assert persisted == []


@pytest.mark.asyncio
async def test_non_effort_400_is_not_retried(monkeypatch):
    monkeypatch.setattr(factory_module, "_effective_user_id", lambda: "u1")
    model = _RecordingModel(exc=_BadRequest("Error code: 400 - invalid api key"), effort="high")
    factory_module._apply_reasoning_effort_autolearn(model, "strict-model")

    with pytest.raises(_BadRequest):
        await model._agenerate([])
    assert model.calls == ["high"]


@pytest.mark.asyncio
async def test_autolearn_disabled_keeps_original_error(monkeypatch):
    cfg = AppConfig(
        models=[],
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
        reasoning_effort_autolearn=False,
    )
    monkeypatch.setattr(factory_module, "get_app_config", lambda: cfg)
    monkeypatch.setattr(factory_module, "_effective_user_id", lambda: "u1")

    model = _RecordingModel(effort="high")
    factory_module._apply_reasoning_effort_autolearn(model, "strict-model")

    with pytest.raises(_BadRequest):
        await model._agenerate([])
    assert model.calls == ["high"]


# ---------------------------------------------------------------------------
# Factory integration: learned allow-list is reused, so no second retry
# ---------------------------------------------------------------------------

_strict_calls: list[Any] = []


class _StrictModel(BaseChatModel):
    """Rejects any effort outside low/medium/xhigh, mirroring production."""

    reasoning_effort: str | None = None

    @property
    def _llm_type(self) -> str:
        return "strict"

    def _generate(self, *args, **kwargs):  # type: ignore[override]
        raise NotImplementedError

    async def _agenerate(self, messages, *args, **kwargs):  # type: ignore[override]
        _strict_calls.append(self.reasoning_effort)
        if self.reasoning_effort not in ("low", "medium", "xhigh"):
            raise _BadRequest()
        return "ok"


def _make_app_config() -> AppConfig:
    return AppConfig(
        models=[
            ModelConfig(
                name="strict-model",
                display_name="Strict",
                description=None,
                use="langchain_openai:ChatOpenAI",
                model="strict-model",
                supports_reasoning_effort=True,
                supports_vision=False,
            )
        ],
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
    )


@pytest.mark.asyncio
async def test_learned_allowlist_is_reused_without_relearning(monkeypatch):
    _strict_calls.clear()
    persisted: list[Any] = []

    async def fake_persist(user_id: str, name: str, allowed: set[str]):
        factory_module._learned_effort_allowlists[(user_id, name)] = frozenset(allowed)
        persisted.append((user_id, name, tuple(sorted(allowed))))
        return set(allowed), True

    monkeypatch.setattr(factory_module, "get_app_config", lambda: _make_app_config())
    monkeypatch.setattr(factory_module, "resolve_class", lambda path, base: _StrictModel)
    monkeypatch.setattr(factory_module, "build_tracing_callbacks", lambda: [])
    monkeypatch.setattr(factory_module, "_persist_learned_allowlist", fake_persist)
    monkeypatch.setattr(factory_module, "_effective_user_id", lambda: "u1")

    first = factory_module.create_chat_model(name="strict-model", reasoning_effort="high")
    assert await first._agenerate([]) == "ok"

    second = factory_module.create_chat_model(name="strict-model", reasoning_effort="high")
    assert await second._agenerate([]) == "ok"

    assert _strict_calls == ["high", "xhigh", "xhigh"]
    assert len(persisted) == 1


# ---------------------------------------------------------------------------
# Concurrency: two requests racing on the same 400 persist the list once
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_requests_learn_once(monkeypatch):
    db_writes: list[tuple[str, str, tuple[str, ...]]] = []

    class _FakeService:
        async def learn_supported_reasoning_efforts(self, user_id, name, efforts):
            db_writes.append((user_id, name, tuple(efforts)))
            return list(efforts)

    monkeypatch.setattr("deerflow.user_models.service.make_user_model_service", lambda: _FakeService())
    monkeypatch.setattr(factory_module, "_effective_user_id", lambda: "u1")

    first = _RecordingModel(effort="high")
    second = _RecordingModel(effort="high")
    factory_module._apply_reasoning_effort_autolearn(first, "strict-model")
    factory_module._apply_reasoning_effort_autolearn(second, "strict-model")

    await asyncio.gather(first._agenerate([]), second._agenerate([]))

    assert first.calls == ["high", "xhigh"]
    assert second.calls == ["high", "xhigh"]
    assert len(db_writes) == 1
