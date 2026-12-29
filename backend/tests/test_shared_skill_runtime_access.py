"""Runtime access for custom skills shared between users.

Covers the request path that used to fail with
``ValueError: Forced skill '...' is not enabled`` — a skill shared to a user
was visible in the skill list but was never part of the run-time usable set.

All tests use a real temporary skills root, a real SQLite ``skill_shares``
table and a real ``extensions_config.json`` file (pointed at through
``DEER_FLOW_EXTENSIONS_CONFIG_PATH``): no mocked decision function.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from deerflow.persistence.skill_share.model import SkillShareRow
from deerflow.persistence.skill_share.store import SkillShareRepository
from deerflow.runtime.user_context import runtime_user_scope
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

OWNER = "owner-a"
RECIPIENT = "user-b"
SHARED = "shared-skill"
PRIVATE = "private-skill"
RECIPIENT_OWN = "b-own-skill"
PUBLIC = "public-skill"


def _skill_md(name: str, description: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n"


def _prepare_skills_root(tmp_path: Path) -> Path:
    root = tmp_path / "skills"
    custom = root / "custom"
    owners = custom / ".owners"
    owners.mkdir(parents=True)
    for name, owner in ((SHARED, OWNER), (PRIVATE, OWNER), (RECIPIENT_OWN, RECIPIENT)):
        skill_dir = custom / name
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text(_skill_md(name, f"Description for {name}"), encoding="utf-8")
        (owners / f"{name}.json").write_text(json.dumps({"owner_id": owner}), encoding="utf-8")
    public_dir = root / "public" / PUBLIC
    public_dir.mkdir(parents=True)
    (public_dir / "SKILL.md").write_text(_skill_md(PUBLIC, "Description for public-skill"), encoding="utf-8")
    return root


def _write_extensions_config(path: Path, states: dict[str, bool]) -> None:
    payload = {"mcpServers": {}, "skills": {name: {"enabled": enabled} for name, enabled in states.items()}}
    path.write_text(json.dumps(payload), encoding="utf-8")


def _make_config(root: Path):
    return SimpleNamespace(
        skills=SimpleNamespace(
            get_skills_path=lambda: root,
            container_path="/mnt/skills",
            use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage",
        ),
        skill_evolution=SimpleNamespace(enabled=False),
        tool_search=SimpleNamespace(enabled=False),
        acp_agents={},
        sandbox=SimpleNamespace(mounts=[]),
        models=[SimpleNamespace(name="test-model")],
        get_model_config=lambda name: SimpleNamespace(supports_thinking=False, supports_vision=False),
    )


@asynccontextmanager
async def _share_repo(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'shares.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(SkillShareRow.__table__.create)
    try:
        yield SkillShareRepository(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


@asynccontextmanager
async def _as_user(user_id: str):
    """Async-friendly wrapper around the sync ``runtime_user_scope``."""
    with runtime_user_scope(user_id):
        yield


def _patch_storage(monkeypatch, storage: LocalSkillStorage) -> None:
    """Route every skill-storage lookup at the same owner-isolated instance."""
    factory = lambda *args, **kwargs: storage  # noqa: E731 - tiny stub
    monkeypatch.setattr("deerflow.agents.lead_agent.prompt.get_or_new_skill_storage", factory)
    monkeypatch.setattr("deerflow.skills.grants.get_or_new_skill_storage", factory)
    monkeypatch.setattr("app.gateway.skill_access.get_or_new_skill_storage", factory)
    monkeypatch.setattr("app.gateway.routers.skills.get_or_new_skill_storage", factory)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    root = _prepare_skills_root(tmp_path)
    extensions_path = tmp_path / "extensions_config.json"
    _write_extensions_config(
        extensions_path,
        {SHARED: True, PRIVATE: True, RECIPIENT_OWN: True, PUBLIC: True},
    )
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    storage = LocalSkillStorage(host_path=str(root), enforce_owner_isolation=True)
    _patch_storage(monkeypatch, storage)
    return SimpleNamespace(
        tmp_path=tmp_path,
        root=root,
        config=_make_config(root),
        storage=storage,
        extensions_path=extensions_path,
        enable=lambda states: _write_extensions_config(extensions_path, states),
    )


def _install_agent_stubs(monkeypatch) -> None:
    from deerflow.agents.lead_agent import agent as lead_agent_module

    monkeypatch.setattr(lead_agent_module, "load_agent_config", lambda name: None)
    monkeypatch.setattr(lead_agent_module, "create_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(lead_agent_module, "_build_middlewares", lambda *args, **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "create_agent", lambda **kwargs: kwargs)
    monkeypatch.setattr(lead_agent_module, "build_tracing_callbacks", lambda: [])
    monkeypatch.setattr("deerflow.tools.get_available_tools", lambda **kwargs: [])


def _build_agent(config, runtime_config: dict) -> tuple[dict, dict]:
    from deerflow.agents.lead_agent import agent as lead_agent_module

    runnable_config = {"configurable": runtime_config}
    agent = lead_agent_module._make_lead_agent(runnable_config, app_config=config)
    return agent, runnable_config


async def _grant(repo: SkillShareRepository, skill_name: str, owner: str, sharee: str) -> None:
    await repo.replace_sharees(skill_name=skill_name, owner_user_id=owner, sharee_user_ids={sharee})


@pytest.mark.asyncio
async def test_shared_skill_is_usable_by_recipient(env, monkeypatch):
    """B can force a skill A shared with them, and the prompt lists it."""
    from app.gateway.skill_access import load_shared_skill_grants

    _install_agent_stubs(monkeypatch)

    async with _share_repo(env.tmp_path) as repo, _as_user(RECIPIENT):
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        grants = await load_shared_skill_grants(config=env.config, user_id=RECIPIENT, share_repo=repo)

        assert [grant.skill_name for grant in grants] == [SHARED]
        payload = [grant.to_context_payload() for grant in grants]

        agent, runnable_config = _build_agent(env.config, {"skill_name": SHARED, "skill_grants": payload})

        assert runnable_config["metadata"]["available_skills"] == [SHARED]
        assert "<name>shared-skill</name>" in agent["system_prompt"]
        assert "Description for shared-skill" in agent["system_prompt"]
        assert "private-skill" not in agent["system_prompt"]
        assert "b-own-skill" not in agent["system_prompt"]

        with pytest.raises(ValueError, match="not available"):
            _build_agent(env.config, {"skill_name": PRIVATE, "skill_grants": payload})


@pytest.mark.asyncio
async def test_share_aware_list_shows_shared_read_only_and_hides_private(env, monkeypatch):
    from app.gateway.routers import skills as skills_router

    async def _email_index(user_ids):
        known = {OWNER: ("owner@example.com", "user"), RECIPIENT: ("recipient@example.com", "user")}
        return {str(uid).lower(): known[str(uid).lower()] for uid in user_ids if str(uid).lower() in known}

    # Owner/sharee emails are display metadata from the auth users table, which
    # this test does not initialise (same stub the router tests use).
    monkeypatch.setattr(skills_router, "_build_user_email_index", _email_index)

    async with _share_repo(env.tmp_path) as repo, _as_user(RECIPIENT):
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        rows = await skills_router._load_skills_share_aware(
            config=env.config,
            share_repo=repo,
            user_id=RECIPIENT,
            is_admin=False,
        )

    by_name = {row[0].name: row for row in rows}
    assert SHARED in by_name
    shared_skill, _sharees, _owner_email, can_edit = by_name[SHARED]
    assert can_edit is False
    assert shared_skill.enabled is True
    assert shared_skill.owner_user_id == OWNER
    assert PRIVATE not in by_name
    assert RECIPIENT_OWN in by_name


@pytest.mark.asyncio
async def test_owner_disable_blocks_recipient_and_reenable_restores(env, monkeypatch):
    from fastapi import HTTPException

    from app.gateway.skill_access import ensure_run_skill_available

    _install_agent_stubs(monkeypatch)

    async with _share_repo(env.tmp_path) as repo, _as_user(RECIPIENT):
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        # 1) baseline: usable
        await ensure_run_skill_available(skill_name=SHARED, config=env.config, user_id=RECIPIENT, share_repo=repo)
        payload = [{"skill_name": SHARED, "owner_user_id": OWNER}]
        agent_before, _ = _build_agent(env.config, {"skill_grants": payload})
        assert "<name>shared-skill</name>" in agent_before["system_prompt"]

        # 2) owner disables the skill globally -> recipient's next run loses it
        env.enable({SHARED: False, PRIVATE: True, RECIPIENT_OWN: True, PUBLIC: True})
        with runtime_user_scope(OWNER):
            assert SHARED not in {skill.name for skill in env.storage.load_skills(enabled_only=True)}
        with pytest.raises(HTTPException) as excinfo:
            await ensure_run_skill_available(skill_name=SHARED, config=env.config, user_id=RECIPIENT, share_repo=repo)
        assert excinfo.value.status_code == 422
        assert excinfo.value.detail["code"] == "skill_not_enabled"
        assert excinfo.value.detail["skill_name"] == SHARED

        # The agent prompt must drop it on the very next build (cache keys carry
        # the live enable map, so no restart and no stale prompt).
        agent_disabled, _ = _build_agent(env.config, {"skill_grants": payload})
        assert "<name>shared-skill</name>" not in agent_disabled["system_prompt"]

        # 3) owner re-enables -> usable again without re-sharing
        env.enable({SHARED: True, PRIVATE: True, RECIPIENT_OWN: True, PUBLIC: True})
        await ensure_run_skill_available(skill_name=SHARED, config=env.config, user_id=RECIPIENT, share_repo=repo)


@pytest.mark.asyncio
async def test_revoked_share_blocks_recipient_and_reshare_restores(env):
    from fastapi import HTTPException

    from app.gateway.skill_access import ensure_run_skill_available

    async with _share_repo(env.tmp_path) as repo, _as_user(RECIPIENT):
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        await ensure_run_skill_available(skill_name=SHARED, config=env.config, user_id=RECIPIENT, share_repo=repo)

        # Revoke (delete the skill_shares row) -> next check rejects.
        await repo.replace_sharees(skill_name=SHARED, owner_user_id=OWNER, sharee_user_ids=set())
        with pytest.raises(HTTPException) as excinfo:
            await ensure_run_skill_available(skill_name=SHARED, config=env.config, user_id=RECIPIENT, share_repo=repo)
        assert excinfo.value.status_code == 422
        # Another owner's unshared skill is indistinguishable from a skill that
        # does not exist, so a revoked share must not report ``skill_not_owned``
        # (that code would confirm the skill exists).
        assert excinfo.value.detail["code"] == "skill_not_found"

        # Share again -> usable.
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        await ensure_run_skill_available(skill_name=SHARED, config=env.config, user_id=RECIPIENT, share_repo=repo)


@pytest.mark.asyncio
async def test_missing_skill_reports_not_found(env):
    from fastapi import HTTPException

    from app.gateway.skill_access import ensure_run_skill_available

    async with _as_user(RECIPIENT):
        with pytest.raises(HTTPException) as excinfo:
            await ensure_run_skill_available(skill_name="ghost-skill", config=env.config, user_id=RECIPIENT, share_repo=None)
    assert excinfo.value.status_code == 422
    assert excinfo.value.detail["code"] == "skill_not_found"


def test_prompt_cache_separates_users_and_grants(env):
    """A's cached prompt must never be served to B (and vice versa)."""
    from deerflow.agents.lead_agent.prompt import get_skills_prompt_section

    grant_payload = [{"skill_name": SHARED, "owner_user_id": OWNER}]

    with runtime_user_scope(OWNER):
        prompt_owner = get_skills_prompt_section(available_skills=None, app_config=env.config)
    with runtime_user_scope(RECIPIENT):
        prompt_recipient_without_grant = get_skills_prompt_section(available_skills=None, app_config=env.config)
        prompt_recipient_with_grant = get_skills_prompt_section(
            available_skills=None,
            app_config=env.config,
            skill_grants=grant_payload,
        )

    assert "<name>shared-skill</name>" in prompt_owner
    assert "<name>b-own-skill</name>" not in prompt_owner

    assert "<name>shared-skill</name>" not in prompt_recipient_without_grant
    assert "<name>b-own-skill</name>" in prompt_recipient_without_grant

    assert "<name>shared-skill</name>" in prompt_recipient_with_grant
    assert "<name>private-skill</name>" not in prompt_recipient_with_grant


@pytest.mark.asyncio
async def test_start_run_injects_server_grants_and_strips_client_forgery(env, monkeypatch):
    from app.gateway import services
    from deerflow.runtime import RunManager
    from deerflow.runtime.runs.store.memory import MemoryRunStore

    captured: dict[str, dict] = {}
    started = asyncio.Event()

    async def fake_run_agent(*_args, config, **_kwargs):
        captured["config"] = config
        started.set()

    class ThreadStore:
        async def get(self, thread_id):
            return None

        async def create(self, thread_id, **kwargs):
            return None

        async def update_status(self, thread_id, status):
            return None

    monkeypatch.setattr(services, "get_stream_bridge", lambda _request: object())
    monkeypatch.setattr(services, "get_run_manager", lambda _request: RunManager(store=MemoryRunStore()))
    monkeypatch.setattr(services, "get_run_context", lambda _request: SimpleNamespace(thread_store=ThreadStore()))
    monkeypatch.setattr(services, "resolve_agent_factory", lambda _assistant_id: object())
    monkeypatch.setattr(services, "run_agent", fake_run_agent)
    monkeypatch.setattr(services, "get_app_config", lambda: env.config)

    async def _no_draft(_request, _thread_id):
        return None

    monkeypatch.setattr(services, "resolve_draft_sandbox_context_for_thread", _no_draft)

    async with _share_repo(env.tmp_path) as repo:
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        request = SimpleNamespace(
            state=SimpleNamespace(user=SimpleNamespace(id=RECIPIENT)),
            app=SimpleNamespace(state=SimpleNamespace(skill_share_repo=repo)),
        )
        body = SimpleNamespace(
            on_disconnect="continue",
            assistant_id="lead_agent",
            metadata={},
            input={"messages": [{"role": "user", "content": "hi"}]},
            config={"context": {"skill_grants": [{"skill_name": PRIVATE, "owner_user_id": OWNER}]}},
            context={"skill_name": SHARED},
            multitask_strategy="reject",
            stream_mode=["values"],
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
        )

        record = await services.start_run(body, "thread-shared", request)
        await asyncio.wait_for(started.wait(), timeout=2.0)

    try:
        runtime_context = captured["config"]["context"]
        assert runtime_context["skill_grants"] == [{"skill_name": SHARED, "owner_user_id": OWNER}]
    finally:
        record.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await record.task


@pytest.mark.asyncio
async def test_scheduler_injects_shared_skill_grants(env, monkeypatch):
    """Scheduled tasks bypass the Run API, so they must resolve grants themselves."""
    from app.gateway import scheduler as scheduler_module
    from deerflow.runtime import RunManager
    from deerflow.runtime.runs.store.memory import MemoryRunStore

    captured: dict[str, dict] = {}
    started = asyncio.Event()

    async def fake_run_agent(*_args, config, **_kwargs):
        captured["config"] = config
        started.set()

    class _Store:
        def __init__(self, task):
            self._task = task

        async def get(self, task_id, *, user_id):
            return self._task

        async def mark_running(self, task_id, **_kwargs):
            return True

        async def mark_finished(self, task_id, **_kwargs):
            return True

    class _ThreadStore:
        async def get(self, thread_id, **_kwargs):
            return None

        async def create(self, thread_id, **_kwargs):
            return None

    task = {
        "id": "task-1",
        "user_id": RECIPIENT,
        "name": "scheduled",
        "prompt": "run the shared skill",
        "mode": "pro",
        "model_name": None,
        "reasoning_effort": None,
        "repeat_type": "daily",
        "execution_time": "09:00",
        "day_of_week": None,
        "timezone": "UTC",
        "next_run_at": None,
    }

    async with _share_repo(env.tmp_path) as repo:
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        app = SimpleNamespace(
            state=SimpleNamespace(
                scheduler_store=_Store(task),
                scheduler_run_store=None,
                run_manager=RunManager(store=MemoryRunStore()),
                thread_store=_ThreadStore(),
                stream_bridge=object(),
                checkpointer=None,
                store=None,
                skill_share_repo=repo,
            )
        )
        monkeypatch.setattr(scheduler_module, "run_agent", fake_run_agent)
        monkeypatch.setattr(scheduler_module, "get_app_config", lambda: env.config)

        service = scheduler_module.SchedulerService(app)
        result = await service.execute_task("task-1", user_id=RECIPIENT)
        assert result.found is True
        assert result.error_message is None
        await asyncio.wait_for(started.wait(), timeout=2.0)

    assert captured["config"]["context"]["skill_grants"] == [{"skill_name": SHARED, "owner_user_id": OWNER}]


@pytest.mark.asyncio
async def test_run_api_returns_422_after_share_revoked(env, monkeypatch):
    from uuid import uuid4

    from _router_auth_helpers import make_authed_test_app
    from fastapi.testclient import TestClient

    from app.gateway import services
    from app.gateway.auth.models import User
    from app.gateway.deps import get_config
    from app.gateway.routers import thread_runs
    from deerflow.runtime import RunManager
    from deerflow.runtime.runs.store.memory import MemoryRunStore

    async def fail_run_agent(*_args, **_kwargs):  # pragma: no cover - must not run
        raise AssertionError("the Run must be rejected before execution")

    async with _share_repo(env.tmp_path) as repo:
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        await repo.replace_sharees(skill_name=SHARED, owner_user_id=OWNER, sharee_user_ids=set())

        monkeypatch.setattr(services, "get_stream_bridge", lambda _request: object())
        monkeypatch.setattr(services, "get_run_manager", lambda _request: RunManager(store=MemoryRunStore()))
        monkeypatch.setattr(services, "get_run_context", lambda _request: SimpleNamespace(thread_store=SimpleNamespace()))
        monkeypatch.setattr(services, "resolve_agent_factory", lambda _assistant_id: object())
        monkeypatch.setattr(services, "run_agent", fail_run_agent)
        monkeypatch.setattr(services, "get_app_config", lambda: env.config)

        async def _no_draft(_request, _thread_id):
            return None

        monkeypatch.setattr(services, "resolve_draft_sandbox_context_for_thread", _no_draft)

        app = make_authed_test_app(
            user_factory=lambda: User(email="b@example.com", password_hash="x", system_role="user", id=uuid4())
        )
        app.state.skill_share_repo = repo
        app.dependency_overrides[get_config] = lambda: env.config
        app.include_router(thread_runs.router)

        with TestClient(app) as client:
            response = client.post(
                "/api/threads/thread-shared/runs",
                json={"context": {"skill_name": SHARED}, "input": {"messages": [{"role": "user", "content": "hi"}]}},
            )

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "skill_not_found"
    assert response.json()["detail"]["skill_name"] == SHARED
    assert "不存在" in response.json()["detail"]["message"]


@pytest.mark.asyncio
async def test_shared_check_ignores_a_stale_share_row(env):
    """A share row alone must not keep granting access after a transfer.

    ``is_shared_with_caller`` decides whether a recipient may read a skill and
    whether a write answers 403 instead of 404. When the on-disk owner no
    longer matches the recorded grant owner, the row is stale and must not
    confirm anything.
    """
    from app.gateway.skill_access import is_shared_with_caller

    async with _share_repo(env.tmp_path) as repo, _as_user(RECIPIENT):
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        assert await is_shared_with_caller(skill_name=SHARED, user_id=RECIPIENT, share_repo=repo, config=env.config) is True

        # Ownership transfer: the directory now belongs to somebody else, so
        # the old grant no longer describes who owns the skill.
        owners = env.root / "custom" / ".owners"
        (owners / f"{SHARED}.json").write_text(json.dumps({"owner_id": RECIPIENT}), encoding="utf-8")

        assert await is_shared_with_caller(skill_name=SHARED, user_id=RECIPIENT, share_repo=repo, config=env.config) is False


@pytest.mark.asyncio
async def test_shared_check_ignores_a_share_row_for_a_deleted_skill(env):
    """The skill was deleted from disk while the share row survived."""
    from app.gateway.skill_access import is_shared_with_caller

    async with _share_repo(env.tmp_path) as repo, _as_user(RECIPIENT):
        await _grant(repo, SHARED, OWNER, RECIPIENT)
        (env.root / "custom" / SHARED / "SKILL.md").unlink()

        assert await is_shared_with_caller(skill_name=SHARED, user_id=RECIPIENT, share_repo=repo, config=env.config) is False


@pytest.mark.asyncio
async def test_update_shared_skill_returns_403(env):
    from uuid import uuid4

    from _router_auth_helpers import make_authed_test_app
    from fastapi.testclient import TestClient

    from app.gateway.auth.models import User
    from app.gateway.deps import get_config
    from app.gateway.routers import skills as skills_router

    recipient = User(email="b@example.com", password_hash="x", system_role="user", id=uuid4())

    async with _share_repo(env.tmp_path) as repo:
        await _grant(repo, SHARED, OWNER, str(recipient.id))

        app = make_authed_test_app(user_factory=lambda: recipient)
        app.state.skill_share_repo = repo
        app.dependency_overrides[get_config] = lambda: env.config
        app.include_router(skills_router.router)

        with TestClient(app) as client:
            response = client.put(f"/api/skills/{SHARED}", json={"enabled": False})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "skill_not_owned"
    assert response.json()["detail"]["skill_name"] == SHARED


@pytest.mark.asyncio
async def test_sharee_can_read_the_shared_skill_files(env):
    """Listing and reading a shared skill must offer the same access."""
    from uuid import uuid4

    from _router_auth_helpers import make_authed_test_app
    from fastapi.testclient import TestClient

    from app.gateway.auth.models import User
    from app.gateway.deps import get_config
    from app.gateway.routers import skills as skills_router

    recipient = User(email="b@example.com", password_hash="x", system_role="user", id=uuid4())

    async with _share_repo(env.tmp_path) as repo:
        await _grant(repo, SHARED, OWNER, str(recipient.id))

        app = make_authed_test_app(user_factory=lambda: recipient)
        app.state.skill_share_repo = repo
        app.dependency_overrides[get_config] = lambda: env.config
        app.include_router(skills_router.router)

        with TestClient(app) as client:
            listed = client.get(f"/api/skills/custom/{SHARED}/files")
            read = client.get(f"/api/skills/custom/{SHARED}/file", params={"path": "SKILL.md"})
            private = client.get(f"/api/skills/custom/{PRIVATE}/file", params={"path": "SKILL.md"})

    assert listed.status_code == 200, listed.text
    assert read.status_code == 200, read.text
    assert SHARED in read.json()["content"]
    assert private.status_code == 404, private.text
