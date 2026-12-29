import importlib
import json
from types import SimpleNamespace

import anyio
import pytest

skill_manage_module = importlib.import_module("deerflow.tools.skill_manage_tool")


def _use_plain_storage(monkeypatch, skills_root):
    """Point the tool at a storage without owner isolation.

    Files written directly by a test carry no ownership metadata, so the
    process singleton (``enforce_owner_isolation=True``) would hide them.  The
    list/read semantics under test do not depend on ownership.
    """
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    monkeypatch.setattr(
        skill_manage_module,
        "get_or_new_skill_storage",
        lambda: LocalSkillStorage(host_path=str(skills_root)),
    )


def _skill_content(name: str, description: str = "Demo skill") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n"


def _write_skill_file(directory, name: str, description: str = "Demo skill") -> None:
    """Write a SKILL.md with a given frontmatter name into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(_skill_content(name, description), encoding="utf-8")


def _setup_write_env(monkeypatch, tmp_path):
    """Create a minimal app config and return (skills_root, runtime, refresh_calls)."""
    skills_root = tmp_path / "skills"
    config = SimpleNamespace(
        skills=SimpleNamespace(get_skills_path=lambda: skills_root, container_path="/mnt/skills", use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage"),
        skill_evolution=SimpleNamespace(enabled=True, moderation_model_name=None),
    )
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    monkeypatch.setattr("deerflow.skills.security_scanner.get_app_config", lambda: config)
    refresh_calls: list[str] = []

    async def _refresh():
        refresh_calls.append("refresh")

    monkeypatch.setattr(skill_manage_module, "refresh_skills_system_prompt_cache_async", _refresh)
    runtime = SimpleNamespace(context={"thread_id": "thread-1"}, config={"configurable": {"thread_id": "thread-1"}})
    return skills_root, runtime, refresh_calls


def test_skill_manage_create_and_patch(monkeypatch, tmp_path):
    skills_root = tmp_path / "skills"
    config = SimpleNamespace(
        skills=SimpleNamespace(get_skills_path=lambda: skills_root, container_path="/mnt/skills", use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage"),
        skill_evolution=SimpleNamespace(enabled=True, moderation_model_name=None),
    )
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    monkeypatch.setattr("deerflow.skills.security_scanner.get_app_config", lambda: config)
    refresh_calls = []

    async def _refresh():
        refresh_calls.append("refresh")

    monkeypatch.setattr(skill_manage_module, "refresh_skills_system_prompt_cache_async", _refresh)

    runtime = SimpleNamespace(context={"thread_id": "thread-1"}, config={"configurable": {"thread_id": "thread-1"}})

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )
    assert "Created custom skill" in result

    patch_result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "patch",
        "demo-skill",
        None,
        None,
        "Demo skill",
        "Patched skill",
        1,
    )
    assert "Patched custom skill" in patch_result
    assert "Patched skill" in (skills_root / "custom" / "demo-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert refresh_calls == ["refresh", "refresh"]


def test_skill_manage_patch_replaces_single_occurrence_by_default(monkeypatch, tmp_path):
    skills_root = tmp_path / "skills"
    config = SimpleNamespace(
        skills=SimpleNamespace(get_skills_path=lambda: skills_root, container_path="/mnt/skills", use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage"),
        skill_evolution=SimpleNamespace(enabled=True, moderation_model_name=None),
    )
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    monkeypatch.setattr("deerflow.skills.security_scanner.get_app_config", lambda: config)

    async def _refresh():
        return None

    monkeypatch.setattr(skill_manage_module, "refresh_skills_system_prompt_cache_async", _refresh)

    runtime = SimpleNamespace(context={"thread_id": "thread-1"}, config={"configurable": {"thread_id": "thread-1"}})
    content = _skill_content("demo-skill", "Demo skill") + "\nRepeated: Demo skill\n"

    anyio.run(skill_manage_module.skill_manage_tool.coroutine, runtime, "create", "demo-skill", content)
    patch_result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "patch",
        "demo-skill",
        None,
        None,
        "Demo skill",
        "Patched skill",
    )

    skill_text = (skills_root / "custom" / "demo-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "1 replacement(s) applied, 2 match(es) found" in patch_result
    assert skill_text.count("Patched skill") == 1
    assert skill_text.count("Demo skill") == 1


def test_skill_manage_rejects_public_skill_patch(monkeypatch, tmp_path):
    skills_root = tmp_path / "skills"
    public_dir = skills_root / "public" / "deep-research"
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "SKILL.md").write_text(_skill_content("deep-research"), encoding="utf-8")
    config = SimpleNamespace(
        skills=SimpleNamespace(get_skills_path=lambda: skills_root, container_path="/mnt/skills", use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage"),
        skill_evolution=SimpleNamespace(enabled=True, moderation_model_name=None),
    )
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)

    runtime = SimpleNamespace(context={}, config={"configurable": {}})

    with pytest.raises(ValueError, match="built-in skill"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "patch",
            "deep-research",
            None,
            None,
            "Demo skill",
            "Patched",
        )


def test_skill_manage_sync_wrapper_supported(monkeypatch, tmp_path):
    skills_root = tmp_path / "skills"
    config = SimpleNamespace(
        skills=SimpleNamespace(get_skills_path=lambda: skills_root, container_path="/mnt/skills", use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage"),
        skill_evolution=SimpleNamespace(enabled=True, moderation_model_name=None),
    )
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    refresh_calls = []

    async def _refresh():
        refresh_calls.append("refresh")

    monkeypatch.setattr(skill_manage_module, "refresh_skills_system_prompt_cache_async", _refresh)

    runtime = SimpleNamespace(context={"thread_id": "thread-sync"}, config={"configurable": {"thread_id": "thread-sync"}})
    result = skill_manage_module.skill_manage_tool.func(
        runtime=runtime,
        action="create",
        name="sync-skill",
        content=_skill_content("sync-skill"),
    )

    assert "Created custom skill" in result
    assert refresh_calls == ["refresh"]


def test_skill_manage_rejects_support_path_traversal(monkeypatch, tmp_path):
    skills_root = tmp_path / "skills"
    config = SimpleNamespace(
        skills=SimpleNamespace(get_skills_path=lambda: skills_root, container_path="/mnt/skills", use="deerflow.skills.storage.local_skill_storage:LocalSkillStorage"),
        skill_evolution=SimpleNamespace(enabled=True, moderation_model_name=None),
    )
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    monkeypatch.setattr("deerflow.skills.security_scanner.get_app_config", lambda: config)

    async def _refresh():
        return None

    monkeypatch.setattr(skill_manage_module, "refresh_skills_system_prompt_cache_async", _refresh)

    runtime = SimpleNamespace(context={"thread_id": "thread-1"}, config={"configurable": {"thread_id": "thread-1"}})
    anyio.run(skill_manage_module.skill_manage_tool.coroutine, runtime, "create", "demo-skill", _skill_content("demo-skill"))

    with pytest.raises(ValueError, match="parent-directory traversal|selected support directory"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "write_file",
            "demo-skill",
            "malicious overwrite",
            "references/../SKILL.md",
        )


def test_skill_manage_write_file_accepts_skill_md(monkeypatch, tmp_path):
    skills_root, runtime, refresh_calls = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "write_file",
        "demo-skill",
        _skill_content("demo-skill", "Updated skill"),
        "SKILL.md",
    )

    assert "Wrote 'SKILL.md'" in result
    skill_text = (skills_root / "custom" / "demo-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "Updated skill" in skill_text
    history_file = skills_root / "custom" / ".history" / "demo-skill.jsonl"
    history = [json.loads(line) for line in history_file.read_text(encoding="utf-8").splitlines()]
    assert history[-1]["action"] == "write_file"
    assert history[-1]["file_path"] == "SKILL.md"
    assert refresh_calls == ["refresh", "refresh"]


def test_skill_manage_write_file_accepts_skill_md_with_name_prefix(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "write_file",
        "demo-skill",
        _skill_content("demo-skill", "Prefixed update"),
        "demo-skill/SKILL.md",
    )

    assert "Wrote 'SKILL.md'" in result
    skill_text = (skills_root / "custom" / "demo-skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "Prefixed update" in skill_text


def test_skill_manage_write_file_unroutable_skill_md_path_gives_guidance(monkeypatch, tmp_path):
    _, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    with pytest.raises(ValueError, match="action='edit' or action='patch'"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "write_file",
            "demo-skill",
            _skill_content("demo-skill"),
            "other-skill/SKILL.md",
        )


def test_skill_manage_unsupported_action_returns_action_list(monkeypatch, tmp_path):
    _, runtime, _ = _setup_write_env(monkeypatch, tmp_path)

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "read_file",
        "demo-skill",
        None,
        "SKILL.md",
    )

    assert "Unsupported action 'read_file'" in result
    for action in ("create", "patch", "edit", "delete", "write_file", "remove_file"):
        assert action in result
    assert "sandbox 'read_file' tool" in result


def test_skill_manage_description_lists_actions_and_read_file_alternative():
    description = skill_manage_module.skill_manage_tool.description or ""
    action_arg = (skill_manage_module.skill_manage_tool.args or {}).get("action") or {}
    action_description = action_arg.get("description") or ""

    for text in (description, action_description):
        for action in ("create", "patch", "edit", "delete", "write_file", "remove_file"):
            assert action in text
        assert "read_file" in text


def test_skill_manage_write_file_support_file_behaviour_unchanged(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "write_file",
        "demo-skill",
        "support notes",
        "references/notes.md",
    )

    assert "Wrote 'references/notes.md'" in result
    assert (skills_root / "custom" / "demo-skill" / "references" / "notes.md").read_text(encoding="utf-8") == "support notes"


def test_skill_manage_list_reports_existing_custom_skills(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "list",
    )

    assert "demo-skill" in result
    assert "custom" in result


def test_skill_manage_read_returns_skill_body(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "write_file",
        "demo-skill",
        "support notes",
        "references/notes.md",
    )

    body = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "read",
        "demo-skill",
    )
    support = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "read",
        "demo-skill",
        None,
        "references/notes.md",
    )

    assert "name: demo-skill" in body
    assert support == "support notes"


def test_skill_manage_read_rejects_path_traversal(monkeypatch, tmp_path):
    _, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    with pytest.raises(ValueError):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "read",
            "demo-skill",
            None,
            "../../secrets.md",
        )


def test_skill_manage_validate_accepts_good_content_and_rejects_broken(monkeypatch, tmp_path):
    _, runtime, _ = _setup_write_env(monkeypatch, tmp_path)

    ok = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "validate",
        "demo-skill",
        _skill_content("demo-skill"),
    )
    assert "valid" in ok

    with pytest.raises(ValueError):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "validate",
            "demo-skill",
            "---\ndescription: missing name\n---\n\nbody\n",
        )


def test_skill_manage_validate_reports_a_builtin_target_as_read_only(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    public_dir = skills_root / "public" / "deep-research"
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "SKILL.md").write_text(_skill_content("deep-research"), encoding="utf-8")

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "validate",
        "deep-research",
        _skill_content("deep-research"),
    )

    assert "built-in skill" in result
    assert "cannot be written in place" in result


def test_skill_manage_create_message_reports_path_and_next_step(monkeypatch, tmp_path):
    _, runtime, _ = _setup_write_env(monkeypatch, tmp_path)

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )

    assert "skills/custom/demo-skill/SKILL.md" in result
    assert "write_file" in result


def test_skill_manage_rejects_editing_builtin_skill(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    public_dir = skills_root / "public" / "deep-research"
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "SKILL.md").write_text(_skill_content("deep-research"), encoding="utf-8")

    for action in ("edit", "patch", "write_file", "remove_file", "delete"):
        with pytest.raises(ValueError, match="built-in skill"):
            anyio.run(
                skill_manage_module.skill_manage_tool.coroutine,
                runtime,
                action,
                "deep-research",
                "body" if action == "write_file" else None,
                "references/notes.md" if action in {"write_file", "remove_file"} else None,
            )

    # The guard must never bootstrap an empty override directory (the old
    # ``delete`` path did exactly that before raising FileNotFoundError).
    assert not (skills_root / "custom" / "deep-research").exists()


def test_skill_manage_treats_existing_custom_dir_without_skill_md_as_editable(monkeypatch, tmp_path):
    """A custom directory that only holds in-progress files is not a built-in."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    public_dir = skills_root / "public" / "deep-research"
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "SKILL.md").write_text(_skill_content("deep-research"), encoding="utf-8")
    (skills_root / "custom" / "deep-research").mkdir(parents=True)

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "write_file",
        "deep-research",
        "support notes",
        "references/notes.md",
    )

    assert "Wrote 'references/notes.md'" in result


def test_skill_manage_list_marks_nested_sub_skills_unreadable(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    parent = skills_root / "custom" / "parent"
    parent.mkdir(parents=True, exist_ok=True)
    (parent / "SKILL.md").write_text(_skill_content("parent"), encoding="utf-8")
    child = parent / "skills" / "child"
    child.mkdir(parents=True, exist_ok=True)
    (child / "SKILL.md").write_text(_skill_content("child"), encoding="utf-8")

    listing = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "list",
    )

    assert "1 custom skill(s) under skills/custom/:" in listing
    assert "- parent (directory: parent" in listing
    assert "not addressable with action='read'" in listing

    # ``read`` resolves custom/<name> only, so the listing must not pretend the
    # nested sub-skill is readable.
    with pytest.raises(FileNotFoundError):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "read",
            "child",
        )


def test_skill_manage_read_rejects_binary_file(monkeypatch, tmp_path):
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "create",
        "demo-skill",
        _skill_content("demo-skill"),
    )
    assets = skills_root / "custom" / "demo-skill" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00")

    with pytest.raises(ValueError, match="not UTF-8 text"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "read",
            "demo-skill",
            None,
            "assets/logo.png",
        )


def test_skill_manage_resolves_frontmatter_name_to_skill_directory(monkeypatch, tmp_path):
    """A skill whose directory name differs from its frontmatter name stays readable.

    The loader registers the skill under its frontmatter name while every
    storage path addresses it by directory name, so the tool has to resolve
    one into the other.
    """
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    renamed = skills_root / "custom" / "renamed-directory"
    renamed.mkdir(parents=True, exist_ok=True)
    (renamed / "SKILL.md").write_text(_skill_content("frontmatter-name"), encoding="utf-8")

    body = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "read",
        "frontmatter-name",
    )
    listing = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "list",
    )

    assert "name: frontmatter-name" in body
    assert "directory: renamed-directory" in listing
    assert "address with name='renamed-directory'" in listing


def test_skill_manage_refuses_to_rewrite_a_body_with_a_mismatched_name(monkeypatch, tmp_path):
    """The body can only be rewritten once the directory and frontmatter agree."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    renamed = skills_root / "custom" / "renamed-directory"
    renamed.mkdir(parents=True, exist_ok=True)
    (renamed / "SKILL.md").write_text(_skill_content("frontmatter-name"), encoding="utf-8")

    with pytest.raises(ValueError, match="declares frontmatter name 'frontmatter-name'"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "patch",
            "frontmatter-name",
            None,
            None,
            "# frontmatter-name",
            "# patched",
        )

    with pytest.raises(ValueError, match="declares frontmatter name 'frontmatter-name'"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "edit",
            "renamed-directory",
            _skill_content("renamed-directory"),
        )

    # The body on disk is untouched.
    assert "name: frontmatter-name" in (renamed / "SKILL.md").read_text(encoding="utf-8")


def test_skill_manage_create_refuses_to_shadow_an_existing_skill(monkeypatch, tmp_path):
    """Creating a second skill with the same frontmatter name would shadow the first."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    renamed = skills_root / "custom" / "renamed-directory"
    renamed.mkdir(parents=True, exist_ok=True)
    (renamed / "SKILL.md").write_text(_skill_content("frontmatter-name"), encoding="utf-8")

    with pytest.raises(ValueError, match="already exists in directory"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "create",
            "frontmatter-name",
            _skill_content("frontmatter-name"),
        )

    assert not (skills_root / "custom" / "frontmatter-name").exists()


def test_skill_manage_edit_without_skill_md_gives_actionable_error(monkeypatch, tmp_path):
    """Editing a directory that has no skill body yet must say what to do next."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    (skills_root / "custom" / "half-written").mkdir(parents=True, exist_ok=True)

    with pytest.raises(ValueError, match="has no SKILL.md yet"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "edit",
            "half-written",
            _skill_content("half-written"),
        )

    with pytest.raises(ValueError, match="has no SKILL.md yet"):
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "patch",
            "half-written",
            None,
            None,
            "old",
            "new",
        )


def test_skill_manage_delete_removes_directory_without_skill_md(monkeypatch, tmp_path):
    """A leftover directory without a skill body must still be deletable."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    leftover = skills_root / "custom" / "leftover"
    leftover.mkdir(parents=True, exist_ok=True)

    result = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "delete",
        "leftover",
    )

    assert "Deleted custom skill 'leftover'" in result
    assert not leftover.exists()


def test_skill_manage_list_reports_incomplete_directories(monkeypatch, tmp_path):
    """Directories without a skill body are invisible to the loader, so list them."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    (skills_root / "custom" / "leftover").mkdir(parents=True, exist_ok=True)
    parent = skills_root / "custom" / "parent"
    (parent / "skills" / "child").mkdir(parents=True, exist_ok=True)
    (parent / "skills" / "child" / "SKILL.md").write_text(_skill_content("child"), encoding="utf-8")

    listing = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "list",
    )

    assert "Incomplete directories under skills/custom/" in listing
    assert "leftover" in listing
    assert "parent (holds 1 nested skill(s))" in listing


def test_skill_manage_list_reports_a_shadowed_copy_as_a_leftover(monkeypatch, tmp_path):
    """A copy whose SKILL.md only exists in nested directories is a leftover.

    The loader drops it as a duplicate, so the listing has to name it —
    otherwise the model never learns that the directory is there.
    """
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    _write_skill_file(skills_root / "custom" / "llm-eval", "llm-eval", "Canonical skill")
    _write_skill_file(skills_root / "custom" / "llm-eval (1)" / "llm-eval" / "9", "llm-eval", "Snapshot copy")

    listing = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "list",
    )

    assert "llm-eval (1) (SKILL.md only in nested directories)" in listing


def test_skill_manage_list_does_not_name_another_users_directory(monkeypatch, tmp_path):
    """A directory owned by another user must stay invisible in the listing."""
    from deerflow.runtime.user_context import reset_current_user, set_current_user
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    storage = LocalSkillStorage(host_path=str(skills_root), enforce_owner_isolation=True)
    monkeypatch.setattr(
        skill_manage_module,
        "get_or_new_skill_storage",
        lambda: storage,
    )

    token = set_current_user(SimpleNamespace(id="user-a"))
    try:
        storage.write_custom_skill("owned-by-a", "SKILL.md", _skill_content("owned-by-a"))
    finally:
        reset_current_user(token)

    token = set_current_user(SimpleNamespace(id="user-b"))
    try:
        listing = anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "list",
        )
    finally:
        reset_current_user(token)

    assert "owned-by-a" not in listing


def test_skill_manage_list_names_unloadable_body(monkeypatch, tmp_path):
    """A SKILL.md that fails to parse is still a leftover the model has to see."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    broken = skills_root / "custom" / "broken"
    broken.mkdir(parents=True, exist_ok=True)
    (broken / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")

    listing = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "list",
    )

    assert "broken (SKILL.md could not be loaded)" in listing


def test_skill_manage_list_names_own_and_unowned_shells_only(monkeypatch, tmp_path):
    """A shell with an owner is named to that owner alone; an unowned shell is named to all."""
    from deerflow.runtime.user_context import reset_current_user, set_current_user
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    storage = LocalSkillStorage(host_path=str(skills_root), enforce_owner_isolation=True)
    monkeypatch.setattr(
        skill_manage_module,
        "get_or_new_skill_storage",
        lambda: storage,
    )

    token = set_current_user(SimpleNamespace(id="user-a"))
    try:
        storage.write_custom_skill("a-shell", "SKILL.md", _skill_content("a-shell"))
        (skills_root / "custom" / "a-shell" / "SKILL.md").unlink()
    finally:
        reset_current_user(token)
    (skills_root / "custom" / "unowned-shell").mkdir(parents=True, exist_ok=True)

    token = set_current_user(SimpleNamespace(id="user-b"))
    try:
        other = anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "list",
        )
    finally:
        reset_current_user(token)

    token = set_current_user(SimpleNamespace(id="user-a"))
    try:
        own = anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "list",
        )
    finally:
        reset_current_user(token)

    assert "a-shell" not in other
    assert "unowned-shell" in other
    assert "a-shell" in own


def test_skill_manage_validate_reports_the_same_mismatch_for_both_names(monkeypatch, tmp_path):
    """A gate that says "valid" while the write is refused would be misleading."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    renamed = skills_root / "custom" / "renamed-directory"
    renamed.mkdir(parents=True, exist_ok=True)
    (renamed / "SKILL.md").write_text(_skill_content("frontmatter-name"), encoding="utf-8")

    with pytest.raises(ValueError) as by_directory:
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "validate",
            "renamed-directory",
        )
    with pytest.raises(ValueError) as by_frontmatter:
        anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "validate",
            "frontmatter-name",
        )

    assert str(by_directory.value) == str(by_frontmatter.value)
    assert "declares frontmatter name 'frontmatter-name'" in str(by_directory.value)
    # The message names the repair that works without touching the directory.
    assert "action='write_file'" in str(by_directory.value)


def test_skill_manage_write_file_repairs_a_mismatched_skill(monkeypatch, tmp_path):
    """Rewriting SKILL.md with a matching frontmatter makes the skill editable."""
    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    _use_plain_storage(monkeypatch, skills_root)
    renamed = skills_root / "custom" / "renamed-directory"
    renamed.mkdir(parents=True, exist_ok=True)
    (renamed / "SKILL.md").write_text(_skill_content("frontmatter-name"), encoding="utf-8")

    anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "write_file",
        "renamed-directory",
        _skill_content("renamed-directory"),
        "SKILL.md",
    )

    assert "name: renamed-directory" in (renamed / "SKILL.md").read_text(encoding="utf-8")
    validated = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "validate",
        "renamed-directory",
    )
    assert "is valid" in validated
    edited = anyio.run(
        skill_manage_module.skill_manage_tool.coroutine,
        runtime,
        "edit",
        "renamed-directory",
        _skill_content("renamed-directory", description="Edited body"),
    )
    assert "Updated custom skill 'renamed-directory'" in edited


def test_skill_manage_write_file_rejects_a_legacy_skill_before_scanning(monkeypatch, tmp_path):
    """A legacy body without owner metadata belongs to the default account alone.

    The write is refused up front, so the content validation and the security
    scan do not run for a skill this caller may not touch.
    """
    from deerflow.runtime.user_context import reset_current_user, set_current_user
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    storage = LocalSkillStorage(host_path=str(skills_root), enforce_owner_isolation=True)
    monkeypatch.setattr(
        skill_manage_module,
        "get_or_new_skill_storage",
        lambda: storage,
    )

    legacy = skills_root / "custom" / "legacy"
    legacy.mkdir(parents=True, exist_ok=True)
    (legacy / "SKILL.md").write_text(_skill_content("legacy"), encoding="utf-8")

    scans: list[str] = []
    real_scan = skill_manage_module.scan_content_rules

    def counting_scan(*args, **kwargs):
        scans.append("scan")
        return real_scan(*args, **kwargs)

    monkeypatch.setattr(skill_manage_module, "scan_content_rules", counting_scan)

    token = set_current_user(SimpleNamespace(id="user-b"))
    try:
        with pytest.raises(FileNotFoundError):
            anyio.run(
                skill_manage_module.skill_manage_tool.coroutine,
                runtime,
                "write_file",
                "legacy",
                _skill_content("legacy"),
                "SKILL.md",
            )
    finally:
        reset_current_user(token)

    assert scans == []


def test_skill_manage_write_file_still_serves_the_legacy_skill_to_the_default_account(monkeypatch, tmp_path):
    """The default account keeps access to legacy skills that carry no owner."""
    from deerflow.runtime.user_context import reset_current_user, set_current_user
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    skills_root, runtime, _ = _setup_write_env(monkeypatch, tmp_path)
    storage = LocalSkillStorage(host_path=str(skills_root), enforce_owner_isolation=True)
    monkeypatch.setattr(
        skill_manage_module,
        "get_or_new_skill_storage",
        lambda: storage,
    )

    legacy = skills_root / "custom" / "legacy"
    legacy.mkdir(parents=True, exist_ok=True)
    (legacy / "SKILL.md").write_text(_skill_content("legacy"), encoding="utf-8")

    token = set_current_user(SimpleNamespace(id="default"))
    try:
        result = anyio.run(
            skill_manage_module.skill_manage_tool.coroutine,
            runtime,
            "write_file",
            "legacy",
            _skill_content("legacy", description="Edited legacy body"),
            "SKILL.md",
        )
    finally:
        reset_current_user(token)

    assert "Wrote 'SKILL.md' for custom skill 'legacy'" in result
    assert "description: Edited legacy body" in (legacy / "SKILL.md").read_text(encoding="utf-8")
