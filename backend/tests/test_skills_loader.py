"""Tests for recursive skills loading."""

from pathlib import Path
from types import SimpleNamespace

from deerflow.config.skills_config import SkillsConfig
from deerflow.skills.storage import get_or_new_skill_storage


def _write_skill(skill_dir: Path, name: str, description: str) -> None:
    """Write a minimal SKILL.md for tests."""
    skill_dir.mkdir(parents=True, exist_ok=True)
    content = f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n"
    (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")


def test_get_skills_root_path_points_to_current_project_skills(tmp_path: Path, monkeypatch):
    """get_skills_root_path() should point to the caller project skills directory."""
    monkeypatch.delenv("DEER_FLOW_SKILLS_PATH", raising=False)
    monkeypatch.delenv("DEER_FLOW_PROJECT_ROOT", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "skills").mkdir()

    app_config = SimpleNamespace(skills=SkillsConfig())
    path = get_or_new_skill_storage(app_config=app_config).get_skills_root_path()
    assert path == tmp_path / "skills"


def test_get_skills_root_path_honors_env_override(tmp_path: Path, monkeypatch):
    """DEER_FLOW_SKILLS_PATH should override the caller project skills directory."""
    skills_root = tmp_path / "team-skills"
    monkeypatch.setenv("DEER_FLOW_SKILLS_PATH", str(skills_root))

    app_config = SimpleNamespace(skills=SkillsConfig())
    path = get_or_new_skill_storage(app_config=app_config).get_skills_root_path()
    assert path == skills_root


def test_load_skills_discovers_nested_skills_and_sets_container_paths(tmp_path: Path):
    """Nested skills should be discovered recursively with correct container paths."""
    skills_root = tmp_path / "skills"

    _write_skill(skills_root / "public" / "root-skill", "root-skill", "Root skill")
    _write_skill(skills_root / "public" / "parent" / "child-skill", "child-skill", "Child skill")
    _write_skill(skills_root / "custom" / "team" / "helper", "team-helper", "Team helper")

    skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)
    by_name = {skill.name: skill for skill in skills}

    assert {"root-skill", "child-skill", "team-helper"} <= set(by_name)

    root_skill = by_name["root-skill"]
    child_skill = by_name["child-skill"]
    team_skill = by_name["team-helper"]

    assert root_skill.skill_path == "root-skill"
    assert root_skill.get_container_file_path() == "/mnt/skills/public/root-skill/SKILL.md"

    assert child_skill.skill_path == "parent/child-skill"
    assert child_skill.get_container_file_path() == "/mnt/skills/public/parent/child-skill/SKILL.md"

    assert team_skill.skill_path == "team/helper"
    assert team_skill.get_container_file_path() == "/mnt/skills/custom/team/helper/SKILL.md"


def test_load_skills_skips_hidden_directories(tmp_path: Path):
    """Hidden directories should be excluded from recursive discovery."""
    skills_root = tmp_path / "skills"

    _write_skill(skills_root / "public" / "visible" / "ok-skill", "ok-skill", "Visible skill")
    _write_skill(
        skills_root / "public" / "visible" / ".hidden" / "secret-skill",
        "secret-skill",
        "Hidden skill",
    )

    skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)
    names = {skill.name for skill in skills}

    assert "ok-skill" in names
    assert "secret-skill" not in names


def test_load_skills_prefers_custom_over_public_with_same_name(tmp_path: Path):
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")

    skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)
    shared = next(skill for skill in skills if skill.name == "shared-skill")

    assert shared.category == "custom"
    assert shared.description == "Custom version"


def test_load_skills_prefers_canonical_directory_over_nested_copy(tmp_path: Path, caplog):
    """A nested copy must not silently replace the skill in the canonical folder."""
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "custom" / "llm-eval", "llm-eval", "Canonical skill")
    _write_skill(skills_root / "custom" / "llm-eval (1)" / "llm-eval" / "9", "llm-eval", "Snapshot copy")

    with caplog.at_level("WARNING"):
        skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)

    evaluated = next(skill for skill in skills if skill.name == "llm-eval")
    assert evaluated.description == "Canonical skill"
    assert evaluated.skill_path == "llm-eval"
    assert "Duplicate skill name" in caplog.text


def test_load_skills_prefers_directory_matching_frontmatter_name(tmp_path: Path):
    """A renamed copy loses against the directory whose name matches the skill."""
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "custom" / "srb-sync-v6", "srb-sync-t", "Renamed copy")
    _write_skill(skills_root / "custom" / "srb-sync-t", "srb-sync-t", "Canonical copy")

    skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)
    evaluated = next(skill for skill in skills if skill.name == "srb-sync-t")

    assert evaluated.description == "Canonical copy"
    assert evaluated.skill_path == "srb-sync-t"


def test_load_skills_for_caller_keeps_builtin_visible_to_other_callers(tmp_path: Path):
    """A custom copy of a built-in must only shadow it for the callers that own it."""
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")

    storage = get_or_new_skill_storage(skills_path=skills_root)

    # The owner reaches the custom copy, which wins over the built-in one.
    for_owner = storage.load_skills_for_caller(is_visible=lambda skill: True, enabled_only=False)
    assert [(s.name, s.description) for s in for_owner] == [("shared-skill", "Custom version")]

    # A caller that cannot reach the custom copy keeps seeing the built-in one.
    for_other = storage.load_skills_for_caller(
        is_visible=lambda skill: skill.category == "public",
        enabled_only=False,
    )
    assert [(s.name, s.description) for s in for_other] == [("shared-skill", "Public version")]


def test_load_skills_for_caller_hides_a_name_nobody_can_see(tmp_path: Path):
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "custom" / "private-skill", "private-skill", "Private version")

    storage = get_or_new_skill_storage(skills_path=skills_root)

    skills = storage.load_skills_for_caller(is_visible=lambda skill: False, enabled_only=False)

    assert skills == []


def test_load_skills_reports_a_builtin_override_as_information(tmp_path: Path, caplog):
    """Customising a built-in is deliberate, so it must not warn on every scan."""
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "public" / "shared-skill", "shared-skill", "Public version")
    _write_skill(skills_root / "custom" / "shared-skill", "shared-skill", "Custom version")

    with caplog.at_level("WARNING"):
        get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)

    assert not [record for record in caplog.records if "Duplicate skill name" in record.getMessage()]


def test_load_skills_logs_directory_name_mismatch_at_info_level(tmp_path: Path, caplog):
    """A renamed directory is common in existing trees, so it must not warn on
    every load; only a real name collision raises a warning."""
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "custom" / "renamed-dir", "declared-name", "Body")

    with caplog.at_level("INFO"):
        skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)

    assert {skill.name for skill in skills} == {"declared-name"}
    assert "stored in directory" in caplog.text
    assert not [
        record
        for record in caplog.records
        if record.levelname == "WARNING" and "stored in directory" in record.getMessage()
    ]


def test_load_skills_warns_when_frontmatter_is_invalid(tmp_path: Path, caplog):
    skills_root = tmp_path / "skills"
    broken = skills_root / "custom" / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")

    with caplog.at_level("WARNING"):
        skills = get_or_new_skill_storage(skills_path=skills_root).load_skills(enabled_only=False)

    assert skills == []
    assert "invalid frontmatter" in caplog.text


def test_load_skills_reports_a_duplicate_name_once_per_state(tmp_path: Path, caplog):
    """One scan may run several times per user action; report the collision once.

    The report is kept per process, so a changed tree is reported again.
    """
    from deerflow.skills.storage import skill_storage as skill_storage_module

    skill_storage_module._REPORTED_DUPLICATE_SKILLS.clear()
    skills_root = tmp_path / "skills"
    _write_skill(skills_root / "custom" / "llm-eval", "llm-eval", "Canonical skill")
    _write_skill(skills_root / "custom" / "llm-eval (1)" / "llm-eval" / "9", "llm-eval", "Snapshot copy")
    storage = get_or_new_skill_storage(skills_path=skills_root)

    with caplog.at_level("WARNING"):
        storage.load_skills(enabled_only=False)
        storage.load_skills(enabled_only=False)

    assert len([record for record in caplog.records if "Duplicate skill name" in record.getMessage()]) == 1

    # A new copy changes the state, so the collision is reported again.
    _write_skill(skills_root / "custom" / "llm-eval (1)" / "llm-eval" / "10", "llm-eval", "Another snapshot")
    with caplog.at_level("WARNING"):
        storage.load_skills(enabled_only=False)

    assert len([record for record in caplog.records if "Duplicate skill name" in record.getMessage()]) == 2
    skill_storage_module._REPORTED_DUPLICATE_SKILLS.clear()
