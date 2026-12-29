import zipfile
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from _router_auth_helpers import make_authed_test_app
from fastapi.testclient import TestClient

import app.gateway.routers.skills as skills_router
from app.gateway.auth.models import User
from deerflow.skills.security_scanner import ScanResult
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage


def _make_client(
    tmp_path,
    monkeypatch,
    *,
    system_role: str = "user",
    storage: LocalSkillStorage | None = None,
    user_id=None,
) -> tuple[TestClient, LocalSkillStorage]:
    skills_root = tmp_path / "skills"
    (skills_root / "public").mkdir(parents=True)
    (skills_root / "custom").mkdir(parents=True)
    if storage is None:
        storage = LocalSkillStorage(host_path=str(skills_root))

    async def allow_scan(*args, **kwargs):
        return ScanResult(decision="allow", reason="ok")

    async def refresh_cache():
        return None

    def user_factory() -> User:
        return User(
            email="router-test@example.com",
            password_hash="x",
            system_role=system_role,  # type: ignore[arg-type]
            id=user_id if user_id is not None else uuid4(),
        )

    app = make_authed_test_app(user_factory=user_factory)
    app.dependency_overrides[skills_router.get_config] = lambda: SimpleNamespace()
    app.include_router(skills_router.router)

    monkeypatch.setattr(skills_router, "get_or_new_skill_storage", lambda app_config=None: storage)
    monkeypatch.setattr(skills_router, "refresh_skills_system_prompt_cache_async", refresh_cache)
    monkeypatch.setattr("deerflow.skills.installer.scan_skill_content", allow_scan)

    return TestClient(app), storage


def _valid_skill_md(name: str, description: str = "Created from the UI") -> str:
    return f"""---
name: {name}
display_name: 测试 Skill（{name}）
description: {description}
---

Use this skill when the user asks for {description.lower()}.
"""


def _make_skill_archive(tmp_path, skill_name: str, suffix: str = ".zip"):
    skill_dir = tmp_path / "build" / skill_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(skill_name, "Archive skill"), encoding="utf-8")
    archive_path = tmp_path / f"{skill_name}{suffix}"
    with zipfile.ZipFile(archive_path, "w") as zf:
        for file in skill_dir.rglob("*"):
            zf.write(file, file.relative_to(tmp_path / "build"))
    return archive_path


def test_create_custom_skill_writes_skill_md_and_history(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch)

    response = client.post(
        "/api/skills/custom",
        json={
            "name": "ui-created-skill",
            "description": "Created from the UI",
            "content": _valid_skill_md("ui-created-skill"),
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "ui-created-skill"
    assert body["display_name"] == "测试 Skill（ui-created-skill）"
    assert body["category"] == "custom"
    assert "Created from the UI" in body["content"]
    assert storage.get_custom_skill_file("ui-created-skill").exists()
    assert storage.read_history("ui-created-skill")[0]["action"] == "human_create"


def test_create_custom_skill_rejects_existing_name(tmp_path, monkeypatch):
    client, _storage = _make_client(tmp_path, monkeypatch)
    payload = {
        "name": "dupe-skill",
        "description": "Duplicate",
        "content": _valid_skill_md("dupe-skill", "Duplicate"),
    }

    assert client.post("/api/skills/custom", json=payload).status_code == 200
    response = client.post("/api/skills/custom", json=payload)

    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


class _NoShares:
    """Minimal stand-in for ``SkillShareRepository`` without a database."""

    async def list_sharees_for_skill(self, name):
        return []

    async def list_shares_for_shared_user(self, user_id):
        return []


def test_create_custom_skill_may_override_a_builtin(tmp_path, monkeypatch):
    """Customising a built-in is done by creating a custom skill with the same name.

    The built-in copy stays untouched; the custom copy only replaces it for
    its owner.
    """
    skills_root = tmp_path / "skills"
    user_id = uuid4()
    storage = LocalSkillStorage(host_path=str(skills_root), enforce_owner_isolation=True)
    monkeypatch.setattr(storage, "_current_user_id", lambda: str(user_id))

    client, storage = _make_client(tmp_path, monkeypatch, storage=storage, user_id=user_id)
    # The share repository needs a live database; a stub that reports no
    # shares keeps the create route usable without one.
    client.app.dependency_overrides[skills_router.get_skill_share_repo] = lambda: _NoShares()

    async def _no_user_index(user_ids):
        return {}

    # Resolving owner e-mail addresses needs the users table.
    monkeypatch.setattr(skills_router, "_build_user_email_index", _no_user_index)
    public_dir = skills_root / "public" / "deep-research"
    public_dir.mkdir(parents=True, exist_ok=True)
    built_in = public_dir / "SKILL.md"
    built_in.write_text(_valid_skill_md("deep-research", "Built-in version"), encoding="utf-8")

    response = client.post(
        "/api/skills/custom",
        json={
            "name": "deep-research",
            "description": "Customised version",
            "content": _valid_skill_md("deep-research", "Customised version"),
        },
    )

    assert response.status_code == 200
    assert storage.get_custom_skill_file("deep-research").exists()
    assert "Built-in version" in built_in.read_text(encoding="utf-8")


def test_ai_draft_returns_model_generated_skill_markdown(tmp_path, monkeypatch):
    client, _storage = _make_client(tmp_path, monkeypatch)
    content = _valid_skill_md("research-brief-skill", "Research brief generation")

    async def fake_generate_ai_skill_draft(request, config):
        return skills_router.SkillAIDraftResponse(
            name="research-brief-skill",
            description="Research brief generation",
            content=content,
        )

    monkeypatch.setattr(skills_router, "_generate_ai_skill_draft", fake_generate_ai_skill_draft)

    response = client.post(
        "/api/skills/custom/ai-draft",
        json={"prompt": "Create a skill for generating concise research briefs."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "research-brief-skill"
    assert body["content"] == content


def test_upload_skill_archive_accepts_zip(tmp_path, monkeypatch):
    from deerflow.skills.security_scanner import ScanResult

    client, storage = _make_client(tmp_path, monkeypatch)
    archive_path = _make_skill_archive(tmp_path, "uploaded-zip-skill", ".zip")

    async def _allow(*args, **kwargs):
        return ScanResult(decision="allow", reason="ok")

    monkeypatch.setattr("deerflow.skills.installer.create_scan_model", lambda **_: object())
    monkeypatch.setattr("deerflow.skills.installer.scan_skill_content", _allow)

    with archive_path.open("rb") as file:
        response = client.post(
            "/api/skills/upload",
            files={"file": ("uploaded-zip-skill.zip", file, "application/zip")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["skill_name"] == "uploaded-zip-skill"
    assert storage.get_custom_skill_file("uploaded-zip-skill").exists()


def test_upload_skill_archive_reports_model_unavailable(tmp_path, monkeypatch):
    """A broken scan model installs the skill as ``unscanned`` for a later rescan."""
    from deerflow.skills.security_report import read_security_status
    from deerflow.skills.security_scanner import SkillScanModelError

    client, storage = _make_client(tmp_path, monkeypatch)
    archive_path = _make_skill_archive(tmp_path, "scan-model-down", ".zip")

    def _create(**kwargs):
        raise SkillScanModelError("429 quota exceeded", model_name=kwargs.get("model_name"))

    monkeypatch.setattr("deerflow.skills.installer.create_scan_model", _create)

    with archive_path.open("rb") as file:
        response = client.post(
            "/api/skills/upload",
            files={"file": ("scan-model-down.zip", file, "application/zip")},
        )

    assert response.status_code == 200
    warnings = response.json()["warnings"]
    assert [warning["code"] for warning in warnings] == ["llm_scan_skipped"]
    skill_file = storage.get_custom_skill_file("scan-model-down")
    assert skill_file.exists()
    status = read_security_status(skill_file.parent)
    assert status["status"] == "unscanned"
    assert "model" in status["reason"].lower() or "advisory" in status["reason"].lower()


def test_upload_skill_archive_rejects_over_limit_and_removes_temp_file(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch)
    temp_path = tmp_path / "oversize-upload.skill"

    def fake_named_temporary_file(*, delete: bool, suffix: str):
        assert delete is False
        assert suffix == ".skill"
        return temp_path.open("w+b")

    monkeypatch.setattr(skills_router, "MAX_SKILL_ARCHIVE_UPLOAD_BYTES", 8)
    monkeypatch.setattr(skills_router.tempfile, "NamedTemporaryFile", fake_named_temporary_file)

    response = client.post(
        "/api/skills/upload",
        files={"file": ("oversize.skill", BytesIO(b"x" * 9), "application/zip")},
    )

    assert response.status_code == 413
    assert "Skill archive too large" in response.json()["detail"]
    assert not temp_path.exists()
    assert not any((storage.get_skills_root_path() / "custom").iterdir())


def test_admin_can_read_public_skill_content(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="admin")
    skill_name = "public-read-skill"
    skill_dir = storage.get_skills_root_path() / "public" / skill_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(skill_name, "Public skill body"), encoding="utf-8")

    response = client.get(f"/api/skills/public/{skill_name}")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == skill_name
    assert body["category"] == "public"
    assert "Public skill body" in body["content"]


def test_non_admin_cannot_read_public_skill_content(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="user")
    skill_name = "public-locked-skill"
    skill_dir = storage.get_skills_root_path() / "public" / skill_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(skill_name), encoding="utf-8")

    response = client.get(f"/api/skills/public/{skill_name}")

    assert response.status_code == 403


def test_admin_can_toggle_public_skill(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="admin")
    config_path = tmp_path / "extensions_config.json"
    config_path.write_text('{"mcpServers": {}, "skills": {}}', encoding="utf-8")
    skill_name = "public-toggle-skill"
    skill_dir = storage.get_skills_root_path() / "public" / skill_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(skill_name), encoding="utf-8")

    monkeypatch.setattr(
        skills_router.ExtensionsConfig,
        "resolve_config_path",
        classmethod(lambda cls, config_path=None, path=config_path: path),
    )
    monkeypatch.setattr(
        "app.gateway.routers.skills.get_extensions_config",
        lambda: SimpleNamespace(mcp_servers={}, skills={}),
    )

    async def _refresh_cache():
        return None

    monkeypatch.setattr("app.gateway.routers.skills.reload_extensions_config", lambda: None)
    monkeypatch.setattr("app.gateway.routers.skills.refresh_skills_system_prompt_cache_async", _refresh_cache)

    response = client.put(f"/api/skills/{skill_name}", json={"enabled": False})

    assert response.status_code == 200
    assert response.json()["enabled"] is False


def test_non_admin_cannot_toggle_public_skill(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="user")
    skill_name = "public-locked-toggle-skill"
    skill_dir = storage.get_skills_root_path() / "public" / skill_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(skill_name), encoding="utf-8")

    response = client.put(f"/api/skills/{skill_name}", json={"enabled": False})

    assert response.status_code == 403


def test_non_admin_can_toggle_custom_skill(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="user")
    config_path = tmp_path / "extensions_config.json"
    config_path.write_text('{"mcpServers": {}, "skills": {}}', encoding="utf-8")
    skill_name = "custom-toggle-skill"
    skill_dir = storage.get_skills_root_path() / "custom" / skill_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(skill_name), encoding="utf-8")

    monkeypatch.setattr(
        skills_router.ExtensionsConfig,
        "resolve_config_path",
        classmethod(lambda cls, config_path=None, path=config_path: path),
    )
    monkeypatch.setattr(
        "app.gateway.routers.skills.get_extensions_config",
        lambda: SimpleNamespace(mcp_servers={}, skills={}),
    )

    async def _refresh_cache():
        return None

    monkeypatch.setattr("app.gateway.routers.skills.reload_extensions_config", lambda: None)
    monkeypatch.setattr("app.gateway.routers.skills.refresh_skills_system_prompt_cache_async", _refresh_cache)

    response = client.put(f"/api/skills/{skill_name}", json={"enabled": False})

    assert response.status_code == 200
    assert response.json()["enabled"] is False


def _seed_skill(storage: LocalSkillStorage, *, category: str, name: str) -> None:
    skill_dir = storage.get_skills_root_path() / category / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_valid_skill_md(name), encoding="utf-8")


def _patch_extensions_enabled(monkeypatch, tmp_path, enabled_map: dict[str, bool]) -> None:
    import json

    from deerflow.config.extensions_config import ExtensionsConfig

    config_path = tmp_path / "extensions_config.json"
    payload = {
        "mcpServers": {},
        "skills": {name: {"enabled": enabled} for name, enabled in enabled_map.items()},
    }
    config_path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(
        ExtensionsConfig,
        "resolve_config_path",
        classmethod(lambda cls, config_path=None, path=config_path: path),
    )


def test_non_admin_list_skills_hides_disabled_public(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="user")
    _seed_skill(storage, category="public", name="enabled-public")
    _seed_skill(storage, category="public", name="disabled-public")
    _seed_skill(storage, category="custom", name="disabled-custom")
    _patch_extensions_enabled(
        monkeypatch,
        tmp_path,
        {
            "enabled-public": True,
            "disabled-public": False,
            "disabled-custom": False,
        },
    )

    response = client.get("/api/skills")

    assert response.status_code == 200
    names = {skill["name"] for skill in response.json()["skills"]}
    assert "enabled-public" in names
    assert "disabled-public" not in names
    assert "disabled-custom" in names


def test_admin_list_skills_includes_disabled_public(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="admin")
    _seed_skill(storage, category="public", name="enabled-public")
    _seed_skill(storage, category="public", name="disabled-public")
    _patch_extensions_enabled(
        monkeypatch,
        tmp_path,
        {
            "enabled-public": True,
            "disabled-public": False,
        },
    )

    response = client.get("/api/skills")

    assert response.status_code == 200
    names = {skill["name"] for skill in response.json()["skills"]}
    assert names == {"enabled-public", "disabled-public"}


def test_non_admin_get_disabled_public_skill_returns_404(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="user")
    _seed_skill(storage, category="public", name="disabled-public")
    _patch_extensions_enabled(monkeypatch, tmp_path, {"disabled-public": False})

    response = client.get("/api/skills/disabled-public")

    assert response.status_code == 404


def test_admin_get_disabled_public_skill_ok(tmp_path, monkeypatch):
    client, storage = _make_client(tmp_path, monkeypatch, system_role="admin")
    _seed_skill(storage, category="public", name="disabled-public")
    _patch_extensions_enabled(monkeypatch, tmp_path, {"disabled-public": False})

    response = client.get("/api/skills/disabled-public")

    assert response.status_code == 200
    assert response.json()["name"] == "disabled-public"
    assert response.json()["enabled"] is False
