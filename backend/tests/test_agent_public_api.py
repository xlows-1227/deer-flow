from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.gateway.deps import (
    get_config,
    get_external_conversation_repo,
    get_external_idempotency_repo,
    get_published_agent_repo,
    get_published_agent_resolver,
    get_quota_ledger,
)
from app.gateway.external.agent_auth import AgentAPIAuthMiddleware
from app.gateway.external.agent_serialization import (
    assert_public_payload_safe,
    sanitize_stream_payload,
)
from app.gateway.routers import agent_public_api
from deerflow.publishing.context import PublishedAgentContext, PublishedSkillMetadata
from deerflow.publishing.quota import (
    EffectiveQuota,
    QuotaExceededError,
    Reservation,
)
from deerflow.publishing.resolver import AgentNotAvailableError, AgentSuspendedError
from deerflow.runtime import END_SENTINEL, DisconnectMode, RunStatus, StreamEvent


def _context(agent_id: str = "pa_1", credential_id: str = "key_1") -> PublishedAgentContext:
    quota = EffectiveQuota(
        agent_max_concurrent_runs=4,
        agent_daily_runs=100,
        agent_daily_tokens=100_000,
        agent_inbound_rps=20,
        max_concurrent_runs=4,
        daily_runs=100,
        daily_tokens=100_000,
        max_run_seconds=60,
        max_tokens_per_run=1_000,
        max_input_bytes=32_000,
        inbound_rps=20,
    )
    return PublishedAgentContext(
        owner_user_id="owner-1",
        agent_id=agent_id,
        release_id="rel_1",
        source="api",
        credential_id=credential_id,
        external_actor=f"agent-key:{credential_id}",
        conversation_scope="conv_1",
        skill_revision_ids=(),
        connector_capabilities=(),
        tool_groups=(),
        model_name="test-model",
        instructions="trusted",
        effective_quota=quota,
        correlation_id="req_12345678",
        idempotency_key=None,
    )


class _KeyRepo:
    def __init__(self, row):
        self.row = row
        self.touched = []

    async def verify(self, credential):
        return self.row if credential == "valid" else None

    async def touch_last_used(self, key_id):
        self.touched.append(key_id)


class _AgentRepo:
    async def get_owner(self, agent_id):
        return "owner-1" if agent_id in {"pa_1", "pa_2"} else None


def test_agent_key_auth_rejects_cross_agent_as_not_found_and_touches_valid_key():
    app = FastAPI()
    app.add_middleware(AgentAPIAuthMiddleware)
    app.state.agent_api_key_repo = _KeyRepo({"id": "key_1", "agent_id": "pa_1"})
    app.state.published_agent_repo = _AgentRepo()

    @app.get("/api/v1/agents/{agent_id}")
    async def endpoint(agent_id: str, request: Request):
        return {"agent_id": agent_id, "owner": request.state.owner_user_id}

    client = TestClient(app)
    assert client.get("/api/v1/agents/pa_1").status_code == 401
    mismatch = client.get(
        "/api/v1/agents/pa_2",
        headers={"Authorization": "Bearer valid"},
    )
    assert mismatch.status_code == 404
    response = client.get(
        "/api/v1/agents/pa_1",
        headers={"Authorization": "Bearer valid"},
    )
    assert response.status_code == 200
    assert response.json() == {"agent_id": "pa_1", "owner": "owner-1"}
    assert app.state.agent_api_key_repo.touched == ["key_1"]


class _AllowLedger:
    async def reserve(self, context, *, request_key, run_id=None):
        return Reservation(
            id=f"qres_{request_key[:8]}",
            request_key=request_key,
            agent_id=context.agent_id,
            credential_id=context.credential_id,
            reserved_tokens=context.effective_quota.max_tokens_per_run,
            status="pending",
        )

    async def settle(self, *args, **kwargs):
        return True

    async def release(self, *args, **kwargs):
        return True


def _router_app(
    *,
    resolver,
    conversations,
    agents=None,
    config=None,
    idempotency=None,
    quota_ledger=None,
) -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def trusted_state(request: Request, call_next):
        request.state.agent_key_id = request.headers.get("X-Credential", "key_1")
        request.state.owner_user_id = "owner-1"
        request.state.request_id = "req_12345678"
        return await call_next(request)

    app.include_router(agent_public_api.router)
    app.dependency_overrides[get_published_agent_resolver] = lambda: resolver
    app.dependency_overrides[get_external_conversation_repo] = lambda: conversations
    app.dependency_overrides[get_published_agent_repo] = lambda: agents or AsyncMock()
    app.dependency_overrides[get_config] = lambda: config or SimpleNamespace(get_model_config=lambda _name: None)
    app.dependency_overrides[get_external_idempotency_repo] = lambda: idempotency or AsyncMock()
    app.dependency_overrides[get_quota_ledger] = lambda: quota_ledger or _AllowLedger()
    app.state.thread_store = object()
    app.state.checkpointer = object()
    return app


def _conversation() -> dict:
    now = datetime.now(UTC)
    return {
        "conversation_id": "conv_1",
        "agent_id": "pa_1",
        "credential_id": "key_1",
        "thread_id": "thread_1",
        "status": "active",
        "created_at": now,
        "updated_at": now,
    }


def _run_record(*, status: RunStatus = RunStatus.pending, task=None):
    now = datetime.now(UTC)
    return SimpleNamespace(
        run_id="run_1",
        thread_id="thread_1",
        status=status,
        metadata={
            "published_agent_id": "pa_1",
            "published_credential_id": "key_1",
            "published_conversation_id": "conv_1",
        },
        last_ai_message=None,
        created_at=now,
        updated_at=now,
        task=task,
        on_disconnect=DisconnectMode.continue_,
    )


def test_metadata_is_explicitly_whitelisted_and_lifecycle_is_fail_closed():
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    agents = AsyncMock()
    agents.get.return_value = {
        "id": "pa_1",
        "display_name": "Public Agent",
        "description": "Safe",
        "avatar_ref": "avatar.png",
        "owner_user_id": "owner-1",
        "current_release_id": "rel_secret",
    }
    app = _router_app(resolver=resolver, conversations=AsyncMock(), agents=agents)
    response = TestClient(app).get("/api/v1/agents/pa_1")
    assert response.status_code == 200
    assert response.json() == {
        "agent_id": "pa_1",
        "display_name": "Public Agent",
        "description": "Safe",
        "avatar": "avatar.png",
    }
    assert_public_payload_safe(response.json())
    assert resolver.resolve.await_args.kwargs["source"] == "api"

    resolver.resolve.side_effect = AgentSuspendedError("pa_1")
    assert TestClient(app).get("/api/v1/agents/pa_1").status_code == 410
    resolver.resolve.side_effect = AgentNotAvailableError("pa_1")
    assert TestClient(app).get("/api/v1/agents/pa_1").status_code == 404


def test_capabilities_exposes_only_frozen_skill_names_and_active_model_metadata():
    resolver = AsyncMock()
    resolver.resolve.return_value = replace(
        _context(),
        skill_metadata=(
            PublishedSkillMetadata(
                name="zeta-skill",
                display_name="Zeta 技能",
                description="处理 Zeta 数据",
            ),
            PublishedSkillMetadata(
                name="alpha-skill",
                display_name="Alpha 技能",
                description="处理 Alpha 数据",
            ),
        ),
        model_name="kimi-for-coding",
    )
    model = SimpleNamespace(
        display_name="Kimi for Coding",
        supports_thinking=True,
        supports_reasoning_effort=False,
        supports_vision=False,
    )
    config = SimpleNamespace(get_model_config=lambda name: model if name == "kimi-for-coding" else None)
    app = _router_app(resolver=resolver, conversations=AsyncMock(), config=config)

    response = TestClient(app).get("/api/v1/agents/pa_1/capabilities")

    assert response.status_code == 200
    assert response.json() == {
        "agent_id": "pa_1",
        "skills": [
            {
                "name": "alpha-skill",
                "display_name": "Alpha 技能",
                "description": "处理 Alpha 数据",
            },
            {
                "name": "zeta-skill",
                "display_name": "Zeta 技能",
                "description": "处理 Zeta 数据",
            },
        ],
        "models": [
            {
                "name": "kimi-for-coding",
                "display_name": "Kimi for Coding",
                "supports_thinking": True,
                "supports_reasoning_effort": False,
                "supports_vision": False,
            }
        ],
    }
    assert_public_payload_safe(response.json())
    assert resolver.resolve.await_args.kwargs["conversation_scope"] == "capabilities"


def test_capabilities_omits_a_published_model_that_is_no_longer_available():
    resolver = AsyncMock()
    resolver.resolve.return_value = replace(_context(), model_name="removed-model")
    app = _router_app(resolver=resolver, conversations=AsyncMock())

    response = TestClient(app).get("/api/v1/agents/pa_1/capabilities")

    assert response.status_code == 200
    assert response.json()["models"] == []
    assert_public_payload_safe(response.json())


def test_conversation_lookup_is_scoped_by_agent_and_credential():
    now = datetime.now(UTC)
    conversations = AsyncMock()

    async def get_for_agent(conversation_id, *, owner_user_id, agent_id, credential_id):
        if (conversation_id, owner_user_id, agent_id, credential_id) != ("conv_1", "owner-1", "pa_1", "key_1"):
            return None
        return {
            "conversation_id": "conv_1",
            "status": "active",
            "created_at": now,
            "updated_at": now,
        }

    conversations.get_for_agent.side_effect = get_for_agent
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    app = _router_app(resolver=resolver, conversations=conversations)
    client = TestClient(app)
    assert client.get("/api/v1/agents/pa_1/conversations/conv_1").status_code == 200
    assert (
        client.get(
            "/api/v1/agents/pa_1/conversations/conv_1",
            headers={"X-Credential": "key_2"},
        ).status_code
        == 404
    )


def test_conversation_creation_encodes_credential_in_legacy_mapping_source(monkeypatch):
    captured = {}

    class ConversationService:
        def __init__(self, *args, **kwargs):
            pass

        async def create(self, **values):
            captured.update(values)
            return _conversation()

    monkeypatch.setattr(agent_public_api, "ExternalConversationService", ConversationService)
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    app = _router_app(resolver=resolver, conversations=AsyncMock())
    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations",
        json={"external_conversation_id": "shared-id"},
    )
    assert response.status_code == 201
    assert captured["source"] == "agent-api:key_1"
    assert captured["credential_id"] == "key_1"


def test_conversation_creation_reports_attributes_that_will_not_reach_the_model(monkeypatch):
    class ConversationService:
        def __init__(self, *args, **kwargs):
            pass

        async def create(self, **values):
            return _conversation()

    monkeypatch.setattr(agent_public_api, "ExternalConversationService", ConversationService)
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    app = _router_app(resolver=resolver, conversations=AsyncMock())
    client = TestClient(app)

    crowded = {f"attr_{index}": index for index in range(40)}
    response = client.post(
        "/api/v1/agents/pa_1/conversations",
        json={"external_conversation_id": "shared-id", "metadata": crowded},
    )
    assert response.status_code == 201
    assert response.json()["attributes_dropped"] == {
        "over_ceiling": 8,
        "unusable": 0,
        "inside_values": 0,
    }

    fitting = client.post(
        "/api/v1/agents/pa_1/conversations",
        json={"external_conversation_id": "other-id", "metadata": {"tier": "gold"}},
    )
    assert fitting.status_code == 201
    assert "attributes_dropped" not in fitting.json()


def test_public_run_body_cannot_select_model_release_skill_or_context():
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    app = _router_app(resolver=resolver, conversations=AsyncMock())
    client = TestClient(app)
    path = "/api/v1/agents/pa_1/conversations/conv_1/runs"
    for injected in (
        {"model_name": "attacker-model"},
        {"release_id": "rel_attacker"},
        {"skill": "admin"},
        {"context": {"memory_enabled": True}},
    ):
        response = client.post(path, json={"message": "hello", **injected})
        assert response.status_code == 422


def test_run_idempotency_replays_one_internal_run(monkeypatch):
    conversation = _conversation()
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = conversation
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    record = _run_record()
    start = AsyncMock(return_value=record)
    monkeypatch.setattr(agent_public_api, "start_run", start)

    class Idempotency:
        def __init__(self):
            self.response = None

        async def claim(self, values):
            if self.response is None:
                return {**values, "response_json": None}, True
            return {"response_json": self.response}, False

        async def complete(self, **values):
            self.response = values["response_json"]

        async def release(self, **values):
            raise AssertionError(values)

    idempotency = Idempotency()
    app = _router_app(
        resolver=resolver,
        conversations=conversations,
        idempotency=idempotency,
    )
    app.state.run_manager = SimpleNamespace(get=AsyncMock(return_value=record))
    client = TestClient(app)
    path = "/api/v1/agents/pa_1/conversations/conv_1/runs"
    headers = {"Idempotency-Key": "same-request"}
    first = client.post(path, json={"message": "hello"}, headers=headers)
    second = client.post(path, json={"message": "hello"}, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["run_id"] == second.json()["run_id"] == "run_1"
    start.assert_awaited_once()


def test_resolver_failure_does_not_leave_an_idempotency_claim():
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.side_effect = AgentNotAvailableError("pa_1")
    idempotency = AsyncMock()
    app = _router_app(resolver=resolver, conversations=conversations, idempotency=idempotency)

    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/conv_1/runs",
        json={"message": "hello"},
        headers={"Idempotency-Key": "retryable"},
    )

    assert response.status_code == 404
    idempotency.claim.assert_not_awaited()


def test_started_run_is_scheduled_for_settlement_before_serialization(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    idempotency = AsyncMock()
    idempotency.claim.return_value = ({"response_json": None}, True)
    ledger = AsyncMock()
    ledger.reserve.return_value = Reservation(
        id="qres_1",
        request_key="request-1",
        agent_id="pa_1",
        credential_id="key_1",
        reserved_tokens=1000,
        status="pending",
    )

    started_run_ids = []

    async def start(*args, **kwargs):
        started_run_ids.append(kwargs["run_id"])
        record = _run_record(status=RunStatus.success)
        record.run_id = kwargs["run_id"]
        record.total_input_tokens = 2
        record.total_output_tokens = 3
        record.total_tokens = 5
        record.task = asyncio.create_task(asyncio.sleep(0))
        await record.task
        return record

    monkeypatch.setattr(agent_public_api, "start_run", start)
    monkeypatch.setattr(agent_public_api, "serialize_agent_run", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("serialization failed")))
    app = _router_app(
        resolver=resolver,
        conversations=conversations,
        idempotency=idempotency,
        quota_ledger=ledger,
    )

    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/v1/agents/pa_1/conversations/conv_1/runs",
        json={"message": "hello"},
        headers={"Idempotency-Key": "settle-even-on-response-failure"},
    )

    assert response.status_code == 500
    assert ledger.reserve.await_args.kwargs["run_id"] == started_run_ids[0]
    ledger.settle.assert_awaited_once()


@pytest.mark.asyncio
async def test_cancelled_start_releases_quota_and_idempotency_claim(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    idempotency = AsyncMock()
    idempotency.claim.return_value = ({"response_json": None, "run_id": "run-cancel"}, True)
    ledger = AsyncMock()
    ledger.reserve.return_value = Reservation(
        id="qres-cancel",
        request_key="request-cancel",
        agent_id="pa_1",
        credential_id="key_1",
        reserved_tokens=1000,
        status="pending",
    )

    async def cancelled_start(*args, **kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(agent_public_api, "start_run", cancelled_start)
    request = SimpleNamespace(
        state=SimpleNamespace(
            owner_user_id="owner-1",
            agent_key_id="key_1",
            request_id="req_12345678",
        ),
        app=SimpleNamespace(state=SimpleNamespace(run_manager=AsyncMock())),
    )

    with pytest.raises(asyncio.CancelledError):
        await agent_public_api._start_public_run(
            agent_id="pa_1",
            conversation_id="conv_1",
            body=agent_public_api.AgentRunCreateRequest(message="hello"),
            request=request,
            idempotency_key="cancel-key",
            operation="run.create",
            conversations=conversations,
            idempotency=idempotency,
            resolver=resolver,
            quota_ledger=ledger,
        )

    ledger.release_unstarted.assert_awaited_once_with(
        "qres-cancel",
        owner_user_id="owner-1",
        run_id="run-cancel",
    )
    idempotency.release.assert_awaited_once_with(
        api_key_id="key_1",
        idempotency_key="cancel-key",
    )


def test_started_run_replays_bound_claim_when_idempotency_completion_fails(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    record = _run_record()

    class Idempotency:
        def __init__(self):
            self.claimed = None

        async def claim(self, values):
            if self.claimed is None:
                self.claimed = dict(values)
                return self.claimed, True
            return self.claimed, False

        async def complete(self, **values):
            del values
            raise RuntimeError("database unavailable")

        async def release(self, **values):
            raise AssertionError(values)

    async def start(*args, run_id=None, **kwargs):
        del args, kwargs
        record.run_id = run_id
        return record

    idempotency = Idempotency()
    start_mock = AsyncMock(side_effect=start)
    monkeypatch.setattr(agent_public_api, "start_run", start_mock)
    app = _router_app(
        resolver=resolver,
        conversations=conversations,
        idempotency=idempotency,
    )
    app.state.run_manager = SimpleNamespace(get=AsyncMock(return_value=record))
    client = TestClient(app, raise_server_exceptions=False)
    path = "/api/v1/agents/pa_1/conversations/conv_1/runs"
    headers = {"Idempotency-Key": "completion-failure"}

    assert client.post(path, json={"message": "hello"}, headers=headers).status_code == 500
    replay = client.post(path, json={"message": "hello"}, headers=headers)

    assert replay.status_code == 202
    assert replay.json()["run_id"] == record.run_id == idempotency.claimed["run_id"]
    start_mock.assert_awaited_once()


def test_non_idempotent_runs_with_same_request_id_use_distinct_quota_reservations(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    ledger = _AllowLedger()
    ledger.request_keys = []
    original_reserve = ledger.reserve

    async def capture_reserve(context, *, request_key, run_id=None):
        ledger.request_keys.append(request_key)
        return await original_reserve(context, request_key=request_key, run_id=run_id)

    ledger.reserve = capture_reserve
    monkeypatch.setattr(agent_public_api, "start_run", AsyncMock(return_value=_run_record()))
    app = _router_app(resolver=resolver, conversations=conversations, quota_ledger=ledger)
    client = TestClient(app)
    path = "/api/v1/agents/pa_1/conversations/conv_1/runs"

    assert client.post(path, json={"message": "first"}).status_code == 202
    assert client.post(path, json={"message": "second"}).status_code == 202

    assert len(ledger.request_keys) == 2
    assert ledger.request_keys[0] != ledger.request_keys[1]


def test_quota_rejection_returns_429_retry_after_and_creates_no_run(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    ledger = AsyncMock()
    ledger.reserve.side_effect = QuotaExceededError(
        "daily_runs_exceeded",
        retry_after=321,
    )
    start = AsyncMock()
    monkeypatch.setattr(agent_public_api, "start_run", start)
    app = _router_app(
        resolver=resolver,
        conversations=conversations,
        quota_ledger=ledger,
    )
    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/conv_1/runs",
        json={"message": "hello"},
    )
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "321"
    assert response.json()["detail"]["code"] == "daily_runs_exceeded"
    start.assert_not_awaited()


def test_wait_run_returns_terminal_answer(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()

    async def start(*args, **kwargs):
        record = _run_record()

        async def complete():
            await asyncio.sleep(0)
            record.status = RunStatus.success
            record.last_ai_message = "completed answer"
            record.updated_at = datetime.now(UTC)

        record.task = asyncio.create_task(complete())
        return record

    monkeypatch.setattr(agent_public_api, "start_run", start)
    app = _router_app(resolver=resolver, conversations=conversations)
    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/conv_1/runs/wait",
        json={"message": "hello"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["answer"] == "completed answer"


@pytest.mark.anyio
async def test_idempotent_wait_replay_still_waits_for_original_run(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    record = _run_record()
    started = asyncio.Event()
    replay_claimed = asyncio.Event()
    finish = asyncio.Event()

    class Idempotency:
        def __init__(self):
            self.claimed = None
            self.response = None

        async def claim(self, values):
            if self.claimed is None:
                self.claimed = dict(values)
                return self.claimed, True
            replay_claimed.set()
            return {**self.claimed, "response_json": self.response}, False

        async def complete(self, **values):
            self.response = values["response_json"]

        async def release(self, **values):
            raise AssertionError(values)

    async def start(*args, run_id=None, **kwargs):
        del args, kwargs
        record.run_id = run_id

        async def complete():
            started.set()
            await finish.wait()
            record.status = RunStatus.success
            record.last_ai_message = "completed once"
            record.updated_at = datetime.now(UTC)

        record.task = asyncio.create_task(complete())
        return record

    idempotency = Idempotency()
    start_mock = AsyncMock(side_effect=start)
    monkeypatch.setattr(agent_public_api, "start_run", start_mock)
    app = _router_app(
        resolver=resolver,
        conversations=conversations,
        idempotency=idempotency,
    )
    app.state.run_manager = SimpleNamespace(get=AsyncMock(return_value=record))
    transport = httpx.ASGITransport(app=app)
    path = "/api/v1/agents/pa_1/conversations/conv_1/runs/wait"
    headers = {"Idempotency-Key": "wait-once"}

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = asyncio.create_task(client.post(path, json={"message": "hello"}, headers=headers))
        await started.wait()
        second = asyncio.create_task(client.post(path, json={"message": "hello"}, headers=headers))
        await replay_claimed.wait()
        await asyncio.sleep(0)
        assert not second.done()

        finish.set()
        first_response, second_response = await asyncio.gather(first, second)

    assert first_response.status_code == second_response.status_code == 200
    assert first_response.json()["status"] == second_response.json()["status"] == "completed"
    assert first_response.json()["answer"] == second_response.json()["answer"] == "completed once"
    start_mock.assert_awaited_once()


def test_stream_run_sanitizes_events_and_emits_end(monkeypatch):
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    record = _run_record(status=RunStatus.success)
    monkeypatch.setattr(agent_public_api, "start_run", AsyncMock(return_value=record))

    class Bridge:
        async def subscribe(self, run_id, *, last_event_id=None):
            assert run_id == "run_1"
            assert last_event_id is None
            yield StreamEvent(
                id="1",
                event="metadata",
                data={"release_id": "rel_secret"},
            )
            yield StreamEvent(
                id="2",
                event="messages",
                data={"content": "hello", "release_id": "rel_secret"},
            )
            yield END_SENTINEL

    app = _router_app(resolver=resolver, conversations=conversations)
    app.state.stream_bridge = Bridge()
    app.state.run_manager = SimpleNamespace(cancel=AsyncMock())
    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/conv_1/runs/stream",
        json={"message": "hello"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"conversation_id": "conv_1"' in response.text
    assert '"content": "hello"' in response.text
    assert "rel_secret" not in response.text
    assert "event: end" in response.text


def test_get_and_cancel_run_are_credential_scoped():
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    record = _run_record(status=RunStatus.running)

    class RunManager:
        async def get(self, run_id, *, user_id):
            assert run_id == "run_1"
            assert user_id == "owner-1"
            return record

        async def cancel(self, run_id):
            assert run_id == "run_1"
            record.status = RunStatus.interrupted
            record.updated_at = datetime.now(UTC)
            return True

    app = _router_app(resolver=resolver, conversations=conversations)
    app.state.run_manager = RunManager()
    client = TestClient(app)
    path = "/api/v1/agents/pa_1/conversations/conv_1/runs/run_1"
    assert client.get(path).json()["status"] == "running"
    cancelled = client.post(f"{path}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    hidden = client.get(path, headers={"X-Credential": "key_2"})
    assert hidden.status_code == 404


def test_sanitize_stream_messages_flattens_anthropic_thinking_blocks():
    payload = [
        {
            "id": "msg-1",
            "type": "AIMessageChunk",
            "content": [
                {"type": "thinking", "thinking": "internal", "signature": "sig"},
                {"type": "text", "text": "Hello"},
            ],
        },
        {"run_id": "run-1"},
    ]

    cleaned = sanitize_stream_payload(payload, event="messages")

    assert cleaned[0]["content"] == "Hello"
    assert "sig" not in str(cleaned)
    assert "internal" not in str(cleaned)


def test_sanitize_stream_messages_flattens_gateway_thinking_text_blocks():
    payload = [
        {
            "id": "msg-1",
            "type": "AIMessageChunk",
            "content": [
                {"type": "thinking", "text": "Answer", "signature": "sig"},
            ],
        },
        {"run_id": "run-1"},
    ]

    cleaned = sanitize_stream_payload(payload, event="messages")

    assert cleaned[0]["content"] == "Answer"
    assert "sig" not in str(cleaned)


def test_sanitize_stream_messages_keeps_empty_content_event():
    payload = [
        {
            "id": "msg-1",
            "type": "AIMessageChunk",
            "content": [
                {"type": "thinking", "thinking": "internal", "signature": "sig"},
            ],
        },
        {"run_id": "run-1"},
    ]

    cleaned = sanitize_stream_payload(payload, event="messages")

    assert len(cleaned) == 2
    assert cleaned[0]["content"] == ""


def test_sanitize_stream_values_keep_block_structure():
    payload = {"type": "ai", "content": [{"type": "text", "text": "Hello"}]}

    cleaned = sanitize_stream_payload(payload, event="values")

    assert isinstance(cleaned["content"], list)


def test_sanitize_stream_string_content_is_unchanged():
    assert sanitize_stream_payload("hello", event="messages") == "hello"
    assert sanitize_stream_payload([{"content": "hello"}], event="messages") == [
        {"content": "hello"}
    ]


def test_sanitize_stream_keeps_the_warning_diagnostics():
    """A warning carries its code and counters; the public stream needs them."""
    payload = {
        "code": "conversation_attributes_truncated",
        "message": "Some conversation attributes were dropped before they reached the model.",
        "dropped_over_ceiling": 18,
        "dropped_unusable": 0,
        "dropped_inside_values": 2,
    }

    cleaned = sanitize_stream_payload(payload, event="warning")

    assert cleaned["code"] == "conversation_attributes_truncated"
    assert cleaned["dropped_over_ceiling"] == 18
    assert cleaned["dropped_inside_values"] == 2


def test_sanitize_stream_keeps_the_warning_diagnostics_out_of_other_events():
    """The counters must not leak into the content events."""
    payload = {"code": "conversation_attributes_truncated", "dropped_over_ceiling": 18}

    cleaned = sanitize_stream_payload(payload, event="values")

    assert cleaned == {}


def test_stream_run_end_event_carries_the_run_identifiers() -> None:
    """The end event is diagnostic, but it must name the run it closes."""
    import json

    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    record = _run_record(status=RunStatus.success)
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(agent_public_api, "start_run", AsyncMock(return_value=record))

    class Bridge:
        async def subscribe(self, run_id, *, last_event_id=None):
            yield END_SENTINEL

    app = _router_app(resolver=resolver, conversations=conversations)
    app.state.stream_bridge = Bridge()
    app.state.run_manager = SimpleNamespace(cancel=AsyncMock())
    try:
        response = TestClient(app).post(
            "/api/v1/agents/pa_1/conversations/conv_1/runs/stream",
            json={"message": "hello"},
        )
    finally:
        monkeypatch.undo()

    assert response.status_code == 200
    end_payload = None
    for block in response.text.split("\n\n"):
        if block.startswith("event: end"):
            data_line = next(line for line in block.splitlines() if line.startswith("data:"))
            end_payload = json.loads(data_line[len("data:") :])
    assert end_payload == {"run_id": record.run_id, "conversation_id": "conv_1", "status": "success"}


def _patch_uploads_storage(monkeypatch, tmp_path):
    """Point the shared upload writer at a temporary per-thread directory."""
    from app.gateway.routers import uploads as uploads_router

    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True)
    mounted = SimpleNamespace(uses_thread_data_mounts=True)
    monkeypatch.setattr(uploads_router, "ensure_uploads_dir", lambda thread_id, user_id=None: uploads_dir)
    monkeypatch.setattr(uploads_router, "get_sandbox_provider", lambda: mounted)
    monkeypatch.setattr(
        uploads_router,
        "get_paths",
        lambda: SimpleNamespace(sandbox_uploads_dir=lambda thread_id, user_id=None: uploads_dir),
    )
    return uploads_dir


def test_public_upload_route_keeps_image_too_large_code(monkeypatch, tmp_path):
    uploads_dir = _patch_uploads_storage(monkeypatch, tmp_path)
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    app = _router_app(resolver=resolver, conversations=conversations)

    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/conv_1/uploads",
        files=[("files", ("huge.png", b"\0" * (21 * 1024 * 1024), "image/png"))],
    )

    assert response.status_code == 413
    detail = response.json()["detail"]
    assert detail["code"] == "image_too_large"
    assert "单图最大支持20MB，请重新上传" in detail["message"]
    assert list(uploads_dir.iterdir()) == []


def test_public_upload_route_still_maps_document_ceilings_to_upload_too_large(monkeypatch, tmp_path):
    from app.gateway.routers import uploads as uploads_router

    uploads_dir = _patch_uploads_storage(monkeypatch, tmp_path)
    monkeypatch.setattr(
        uploads_router,
        "_get_upload_limits",
        lambda _config: uploads_router.UploadLimits(max_files=10, max_file_size=4, max_total_size=100),
    )
    resolver = AsyncMock()
    resolver.resolve.return_value = _context()
    conversations = AsyncMock()
    conversations.get_for_agent.return_value = _conversation()
    app = _router_app(resolver=resolver, conversations=conversations)

    response = TestClient(app).post(
        "/api/v1/agents/pa_1/conversations/conv_1/uploads",
        files=[("files", ("notes.txt", b"0123456789", "text/plain"))],
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "upload_too_large"
    assert list(uploads_dir.iterdir()) == []
