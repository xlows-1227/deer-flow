"""The run worker must read the vision flag from the owner's model record.

A published agent runs on a model that belongs to its owner.  Resolving the
capability in the caller's configuration would answer a different question,
so the worker and the public API have to share one source.
"""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import anyio

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deerflow.config import effective_config
from deerflow.runtime.runs import worker as worker_module


class _PublishedContext:
    model_name = "owner-model"
    owner_user_id = "owner-1"


def test_published_run_resolves_the_vision_flag_from_the_owner_config(monkeypatch):
    seen: dict[str, object] = {}

    async def _fake_resolve(model_name: str, *, owner_user_id: str | None):
        seen["model_name"] = model_name
        seen["owner_user_id"] = owner_user_id
        return SimpleNamespace(supports_vision=True)

    monkeypatch.setattr(effective_config, "resolve_owner_model_config", _fake_resolve)

    runtime_ctx = {"published_agent_context": _PublishedContext()}
    record = SimpleNamespace(model_name="caller-model")

    model_name, supports_vision = anyio.run(
        worker_module._resolve_vision_capability,
        runtime_ctx,
        None,
        record,
    )

    assert seen == {"model_name": "owner-model", "owner_user_id": "owner-1"}
    assert model_name == "owner-model"
    assert supports_vision is True


def test_published_run_reports_a_model_without_vision_support(monkeypatch):
    async def _fake_resolve(model_name: str, *, owner_user_id: str | None):
        return SimpleNamespace(supports_vision=False)

    monkeypatch.setattr(effective_config, "resolve_owner_model_config", _fake_resolve)

    runtime_ctx = {"published_agent_context": _PublishedContext()}
    record = SimpleNamespace(model_name="caller-model")

    model_name, supports_vision = anyio.run(
        worker_module._resolve_vision_capability,
        runtime_ctx,
        None,
        record,
    )

    assert model_name == "owner-model"
    assert supports_vision is False


def test_a_regular_run_falls_back_to_the_request_configuration(monkeypatch):
    async def _fake_resolve(model_name: str, *, owner_user_id: str | None):
        raise AssertionError("a regular run must not resolve an owner model")

    monkeypatch.setattr(effective_config, "resolve_owner_model_config", _fake_resolve)

    app_config = SimpleNamespace(get_model_config=lambda name: SimpleNamespace(supports_vision=True))
    runtime_ctx = {"model_name": "request-model"}
    record = SimpleNamespace(model_name="request-model")

    model_name, supports_vision = anyio.run(
        worker_module._resolve_vision_capability,
        runtime_ctx,
        app_config,
        record,
    )

    assert model_name == "request-model"
    assert supports_vision is True
