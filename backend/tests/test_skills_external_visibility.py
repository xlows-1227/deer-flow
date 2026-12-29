"""Visibility rules of the external (psid) skills API.

A custom skill may carry the name of a built-in skill — that is the supported
way to customise a built-in.  Such a copy replaces the built-in only for its
owner and for the users it was shared with; every other caller keeps seeing
the built-in skill.
"""

import json
from pathlib import Path

import anyio

from app.gateway.routers import skills_external
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage


def _write_skill(skill_dir: Path, name: str, description: str) -> None:
    skill_dir.mkdir(parents=True, exist_ok=True)
    content = f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n"
    (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")


def _write_owner(skills_root: Path, name: str, owner_id: str) -> None:
    owners_dir = skills_root / "custom" / ".owners"
    owners_dir.mkdir(parents=True, exist_ok=True)
    (owners_dir / f"{name}.json").write_text(json.dumps({"owner_id": owner_id}), encoding="utf-8")


def _setup(tmp_path: Path, monkeypatch, *, user_uuid: str | None, shared: set[str] | None = None):
    """Point the external API at a temporary skill tree."""
    skills_root = tmp_path / "skills"
    storage = LocalSkillStorage(host_path=str(skills_root), enforce_owner_isolation=False)

    async def _resolve_user_uuid(psid: str) -> str | None:
        return user_uuid

    async def _get_shared_skill_names(psid_user: str) -> set[str]:
        return set(shared or set())

    monkeypatch.setattr(skills_external, "_get_storage_no_isolation", lambda: storage)
    monkeypatch.setattr(skills_external, "_resolve_user_uuid", _resolve_user_uuid)
    monkeypatch.setattr(skills_external, "_get_shared_skill_names", _get_shared_skill_names)
    return skills_root


def test_owner_sees_the_custom_copy_of_a_builtin(tmp_path: Path, monkeypatch):
    skills_root = _setup(tmp_path, monkeypatch, user_uuid="user-a")
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")
    _write_owner(skills_root, "shared-skill", "user-a")

    skills = anyio.run(skills_external._filter_skills_for_psid, "psid-a")

    assert [(s.name, s.category) for s in skills] == [("shared-skill", "custom")]


def test_other_callers_keep_seeing_the_builtin(tmp_path: Path, monkeypatch):
    skills_root = _setup(tmp_path, monkeypatch, user_uuid="user-b")
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")
    _write_owner(skills_root, "shared-skill", "user-a")

    skills = anyio.run(skills_external._filter_skills_for_psid, "psid-b")

    assert [(s.name, s.category) for s in skills] == [("shared-skill", "public")]


def test_sharees_see_the_custom_copy_of_a_builtin(tmp_path: Path, monkeypatch):
    skills_root = _setup(tmp_path, monkeypatch, user_uuid="user-b", shared={"shared-skill"})
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")
    _write_owner(skills_root, "shared-skill", "user-a")

    skills = anyio.run(skills_external._filter_skills_for_psid, "psid-b")

    assert [(s.name, s.category) for s in skills] == [("shared-skill", "custom")]


def test_skill_detail_falls_back_to_the_builtin_for_other_callers(tmp_path: Path, monkeypatch):
    skills_root = _setup(tmp_path, monkeypatch, user_uuid="user-b")
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")
    _write_owner(skills_root, "shared-skill", "user-a")

    skill = anyio.run(skills_external._skill_accessible_to_psid, "shared-skill", "psid-b")

    assert skill is not None
    assert skill.category == "public"


def test_ownership_check_looks_at_the_custom_copy(tmp_path: Path, monkeypatch):
    skills_root = _setup(tmp_path, monkeypatch, user_uuid="user-a")
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")
    _write_owner(skills_root, "shared-skill", "user-a")

    assert anyio.run(skills_external._is_skill_owned_by_psid, "shared-skill", "psid-a") is True


def test_ownership_check_is_false_for_other_callers(tmp_path: Path, monkeypatch):
    skills_root = _setup(tmp_path, monkeypatch, user_uuid="user-b")
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")
    _write_owner(skills_root, "shared-skill", "user-a")

    assert anyio.run(skills_external._is_skill_owned_by_psid, "shared-skill", "psid-b") is False
