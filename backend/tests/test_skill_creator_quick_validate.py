"""Layout checks in skills/public/skill-creator/scripts/quick_validate.py.

The layout half of the validator exists because the skill store only accepts
``SKILL.md`` / ``README.md`` / ``AGENTS.md`` at the skill root plus the five
support directories: a leftover probe script (``probe_programs.py``) or an
``evals/`` folder makes every write fail with a 400, which is what left the
editor's 审查并应用 half-applied.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
QUICK_VALIDATE_PATH = REPO_ROOT / "skills" / "public" / "skill-creator" / "scripts" / "quick_validate.py"

spec = importlib.util.spec_from_file_location("deerflow_quick_validate", QUICK_VALIDATE_PATH)
assert spec is not None and spec.loader is not None
quick_validate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quick_validate)

SKILL_BODY = "---\nname: demo-skill\ndescription: A demo skill\n---\n\nBody\n"


def _write_skill(tmp_path: Path, *extra_paths: str) -> Path:
    """Create a minimal skill directory plus the given relative entries."""
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(SKILL_BODY, encoding="utf-8")
    for path in extra_paths:
        target = skill_dir / path
        if path.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x", encoding="utf-8")
    return skill_dir


def test_accepts_support_directories_and_root_files(tmp_path):
    skill_dir = _write_skill(
        tmp_path,
        "README.md",
        "AGENTS.md",
        "scripts/run.py",
        "references/guide.md",
        "templates/output.md",
        "assets/logo.png",
    )
    sub_skill = skill_dir / "skills" / "sub-skill"
    sub_skill.mkdir(parents=True)
    (sub_skill / "SKILL.md").write_text(
        "---\nname: sub-skill\ndescription: A registered sub-skill\n---\n\nBody\n",
        encoding="utf-8",
    )

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is True, message


def test_rejects_an_unregistered_sub_skill_directory(tmp_path):
    """The gateway only accepts writes below a registered sub-skill."""
    skill_dir = _write_skill(tmp_path)
    sub_skill = skill_dir / "skills" / "logs"
    sub_skill.mkdir(parents=True)
    (sub_skill / "output.txt").write_text("x", encoding="utf-8")

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "skills/logs/" in message


def test_rejects_a_sub_skill_that_repeats_the_parent_name(tmp_path):
    skill_dir = _write_skill(tmp_path)
    sub_skill = skill_dir / "skills" / "demo-skill"
    sub_skill.mkdir(parents=True)
    (sub_skill / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: A copy of the parent\n---\n\nBody\n",
        encoding="utf-8",
    )

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "skills/demo-skill/" in message


def _write_frontmatter(tmp_path: Path, frontmatter: str) -> Path:
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\n{frontmatter}\n---\n\nBody\n",
        encoding="utf-8",
    )
    return skill_dir


def test_rejects_malformed_allowed_tools(tmp_path):
    skill_dir = _write_frontmatter(tmp_path, "name: demo-skill\ndescription: A demo skill\nallowed-tools: 7")

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "allowed-tools" in message


def test_rejects_a_connector_capability_with_angle_brackets(tmp_path):
    skill_dir = _write_frontmatter(
        tmp_path,
        "name: demo-skill\ndescription: A demo skill\nrequires:\n  connectors:\n    - capability: '<b>read</b>'",
    )

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "angle brackets" in message


def test_rejects_an_oversized_connector_purpose(tmp_path):
    skill_dir = _write_frontmatter(
        tmp_path,
        "name: demo-skill\ndescription: A demo skill\nrequires:\n  connectors:\n    - capability: 'database.query'\n      purpose: '" + "x" * 600 + "'",
    )

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "too long" in message


def test_connector_text_limits_match_the_platform():
    from deerflow.skills import parser

    assert quick_validate.MAX_CONNECTOR_CAPABILITY_LENGTH == parser.MAX_CONNECTOR_CAPABILITY_LENGTH
    assert quick_validate.MAX_CONNECTOR_PURPOSE_LENGTH == parser.MAX_CONNECTOR_PURPOSE_LENGTH


def test_rejects_root_level_scripts(tmp_path):
    skill_dir = _write_skill(tmp_path, "probe_programs.py", "verify_fix.py")

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "probe_programs.py" in message
    assert "verify_fix.py" in message
    assert "scripts/" in message


def test_rejects_unknown_top_level_directory(tmp_path):
    skill_dir = _write_skill(tmp_path, "evals/prompt.md")

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is False
    assert "evals/" in message


def test_ignores_hidden_platform_metadata(tmp_path):
    skill_dir = _write_skill(tmp_path, ".security-scan.json")

    valid, message = quick_validate.validate_skill(skill_dir)

    assert valid is True, message


def test_layout_whitelist_matches_the_gateway():
    from deerflow.skills.storage.skill_storage import SkillStorage

    assert quick_validate.LAYOUT_TOP_DIRS == set(SkillStorage._ALLOWED_SUPPORT_SUBDIRS)
    assert {name.casefold() for name in quick_validate.LAYOUT_ROOT_FILES} == {"skill.md"} | set(
        SkillStorage._ALLOWED_ROOT_FILES
    )
