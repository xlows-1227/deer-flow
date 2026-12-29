"""Tests for LocalSkillStorage.write_custom_skill path-traversal guards."""

from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from deerflow.runtime.user_context import reset_current_user, set_current_user
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage


@pytest.fixture()
def storage(tmp_path):
    return get_or_new_skill_storage(skills_path=str(tmp_path))


@pytest.fixture()
def skill_dir(tmp_path, storage):
    """Pre-create the skill directory so symlink tests can plant files inside."""
    d = tmp_path / "custom" / "demo-skill"
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextmanager
def _as_user(user_id: str):
    token = set_current_user(SimpleNamespace(id=user_id))
    try:
        yield
    finally:
        reset_current_user(token)


def _skill_markdown(name: str) -> str:
    return f"---\nname: {name}\ndescription: Test skill\n---\n\n# {name}\n"


def test_can_access_custom_skill_dir_tracks_owner_and_isolation(tmp_path):
    """The public accessor must mirror the protected gate, including the unowned case."""
    root = tmp_path / "skills"
    root.mkdir(parents=True)
    open_storage = LocalSkillStorage(host_path=str(root), enforce_owner_isolation=False)
    skill_dir = open_storage.get_custom_skill_dir("demo")
    skill_dir.mkdir(parents=True, exist_ok=True)
    assert open_storage.can_access_custom_skill_dir(skill_dir) is True

    isolated = LocalSkillStorage(host_path=str(root), enforce_owner_isolation=True)
    with _as_user("user-a"):
        isolated.write_custom_skill("owned", "SKILL.md", _skill_markdown("owned"))
    owned_dir = isolated.get_custom_skill_dir("owned")
    with _as_user("user-b"):
        assert isolated.can_access_custom_skill_dir(owned_dir) is False
    with _as_user("user-a"):
        assert isolated.can_access_custom_skill_dir(owned_dir) is True


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_write_creates_file(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "SKILL.md", "# hello")
    assert (tmp_path / "custom" / "demo-skill" / "SKILL.md").read_text() == "# hello"


def test_write_normalizes_permissions_for_sandbox_mount(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "SKILL.md", "# hello")

    skill_dir = tmp_path / "custom" / "demo-skill"
    assert _mode(skill_dir) == 0o755
    assert _mode(skill_dir / "SKILL.md") == 0o644


def test_write_creates_subdirectory(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "references/ref.md", "# ref")
    assert (tmp_path / "custom" / "demo-skill" / "references" / "ref.md").exists()


def test_write_normalizes_support_file_permissions(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "references/ref.md", "# ref")

    skill_dir = tmp_path / "custom" / "demo-skill"
    assert _mode(skill_dir / "references") == 0o755
    assert _mode(skill_dir / "references" / "ref.md") == 0o644


def test_write_custom_skill_bytes_normalizes_permissions(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "SKILL.md", _skill_markdown("demo-skill"))
    storage.write_custom_skill_bytes("demo-skill", "assets/logo.png", b"png")

    skill_dir = tmp_path / "custom" / "demo-skill"
    assert _mode(skill_dir / "assets") == 0o755
    assert _mode(skill_dir / "assets" / "logo.png") == 0o644


def test_mkdir_custom_skill_directory_normalizes_permissions(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "SKILL.md", _skill_markdown("demo-skill"))
    storage.mkdir_custom_skill_directory("demo-skill", "templates/nested")

    assert _mode(tmp_path / "custom" / "demo-skill" / "templates" / "nested") == 0o755


def test_write_is_atomic_overwrite(tmp_path, storage):
    storage.write_custom_skill("demo-skill", "SKILL.md", "first")
    storage.write_custom_skill("demo-skill", "SKILL.md", "second")
    assert (tmp_path / "custom" / "demo-skill" / "SKILL.md").read_text() == "second"


def test_custom_skills_are_visible_only_to_their_owner(tmp_path, storage):
    storage = LocalSkillStorage(host_path=str(tmp_path), enforce_owner_isolation=True)
    public_dir = tmp_path / "public" / "public-skill"
    public_dir.mkdir(parents=True)
    (public_dir / "SKILL.md").write_text(_skill_markdown("public-skill"), encoding="utf-8")

    with _as_user("user-a"):
        storage.write_custom_skill("personal-skill", "SKILL.md", _skill_markdown("personal-skill"))
        assert {skill.name for skill in storage.load_skills()} == {"personal-skill", "public-skill"}

    with _as_user("user-b"):
        assert {skill.name for skill in storage.load_skills()} == {"public-skill"}
        with pytest.raises(FileNotFoundError, match="not found"):
            storage.read_custom_skill("personal-skill")

    with _as_user("user-a"):
        assert storage.read_custom_skill("personal-skill") == _skill_markdown("personal-skill")


def test_authenticated_users_cannot_see_unowned_legacy_custom_skills(tmp_path, storage):
    storage = LocalSkillStorage(host_path=str(tmp_path), enforce_owner_isolation=True)
    legacy_dir = tmp_path / "custom" / "legacy-skill"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "SKILL.md").write_text(_skill_markdown("legacy-skill"), encoding="utf-8")

    with _as_user("user-a"):
        assert storage.load_skills() == []
        with pytest.raises(FileNotFoundError, match="not found"):
            storage.read_custom_skill("legacy-skill")

    with _as_user("default"):
        assert [skill.name for skill in storage.load_skills()] == ["legacy-skill"]


# ---------------------------------------------------------------------------
# Empty / blank path
# ---------------------------------------------------------------------------


def test_rejects_empty_string(storage):
    with pytest.raises(ValueError, match="empty"):
        storage.write_custom_skill("demo-skill", "", "x")


# ---------------------------------------------------------------------------
# Absolute paths
# ---------------------------------------------------------------------------


def test_rejects_absolute_unix_path(storage):
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "/etc/passwd", "x")


def test_rejects_absolute_path_with_skill_prefix(tmp_path, storage):
    """Absolute path within skill dir: containment check passes (not a security issue).

    Python's Path(base) / "/abs/path" ignores base and returns /abs/path directly.
    If that absolute path resolves within skill_dir, the write succeeds.
    This is not an escape — the file lands in the correct location.
    """
    absolute = str(tmp_path / "custom" / "demo-skill" / "SKILL.md")
    # Does not raise; the write goes to the expected place
    storage.write_custom_skill("demo-skill", absolute, "# ok")
    assert (tmp_path / "custom" / "demo-skill" / "SKILL.md").read_text() == "# ok"


# ---------------------------------------------------------------------------
# Parent-directory traversal
# ---------------------------------------------------------------------------


def test_rejects_dotdot_escape(storage):
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "../../escaped.txt", "x")


def test_rejects_dotdot_sibling(storage):
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "../sibling/x.txt", "x")


def test_rejects_dotdot_in_subpath(storage):
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "sub/../../escape.txt", "x")


def test_rejects_dotdot_only(storage):
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "..", "x")


# ---------------------------------------------------------------------------
# Symlink escape
# ---------------------------------------------------------------------------


def test_rejects_symlink_pointing_outside(tmp_path, storage, skill_dir):
    outside = tmp_path / "outside.txt"
    link = skill_dir / "escape_link.txt"
    os.symlink(outside, link)
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "escape_link.txt", "x")


def test_rejects_symlink_dir_pointing_outside(tmp_path, storage, skill_dir):
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    link_dir = skill_dir / "linked_dir"
    os.symlink(outside_dir, link_dir)
    with pytest.raises(ValueError, match="skill directory"):
        storage.write_custom_skill("demo-skill", "linked_dir/file.txt", "x")


def test_allows_symlink_within_skill_dir(tmp_path, storage, skill_dir):
    """A symlink that resolves inside the skill directory is allowed.

    Because target is resolved before writing, the write goes to the real file
    the symlink points to (both the link and the real file end up with the new
    content).
    """
    real_file = skill_dir / "real.md"
    real_file.write_text("real")
    link = skill_dir / "alias.md"
    os.symlink(real_file, link)
    # Should not raise
    storage.write_custom_skill("demo-skill", "alias.md", "updated")
    # resolve() writes through to the real target file
    assert real_file.read_text() == "updated"
    assert (skill_dir / "alias.md").read_text() == "updated"


# ---------------------------------------------------------------------------
# Invalid skill-name traversal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,method_name",
    [
        ("../../escaped", "get_custom_skill_dir"),
        ("../../escaped", "get_custom_skill_file"),
        ("../../escaped", "get_skill_history_file"),
        ("../../escaped", "custom_skill_exists"),
        ("../../escaped", "public_skill_exists"),
    ],
)
def test_rejects_invalid_skill_name_in_path_helpers(storage, name, method_name):
    method = getattr(storage, method_name)
    with pytest.raises(ValueError, match="hyphen-case"):
        method(name)


# ---------------------------------------------------------------------------
# Nested skill copies (``<skill>/skills/<skill>/...``)
# ---------------------------------------------------------------------------


def test_support_path_rejects_nested_copy_of_the_same_skill(storage):
    with pytest.raises(ValueError, match="nested copy of skill 'demo-skill'"):
        storage.ensure_safe_support_path("demo-skill", "skills/demo-skill/SKILL.md")
    with pytest.raises(ValueError, match="nested copy of skill 'demo-skill'"):
        storage.ensure_safe_support_path("demo-skill", "skills/demo-skill/notes.md")


def _register_sub_skill(skill_dir, sub, name, *, entry="README.md", with_frontmatter=True):
    sub_dir = skill_dir / "skills" / sub
    sub_dir.mkdir(parents=True, exist_ok=True)
    body = f"---\nname: {name}\ndescription: sub skill\n---\n\n# {sub}\n" if with_frontmatter else "# no frontmatter\n"
    (sub_dir / entry).write_text(body, encoding="utf-8")
    return sub_dir


def test_support_path_allows_registered_sub_skill(storage, skill_dir):
    _register_sub_skill(skill_dir, "run-eval", "run-eval")
    target = storage.ensure_safe_support_path("demo-skill", "skills/run-eval/README.md")
    assert target == (skill_dir / "skills" / "run-eval" / "README.md").resolve()
    nested = storage.ensure_safe_support_path("demo-skill", "skills/run-eval/scripts/extra.py")
    assert nested.name == "extra.py"


def test_support_path_maps_bare_sub_skill_path_onto_skills_dir(storage, skill_dir):
    """The editor sends ``run-eval/README.md``; it must land in ``skills/run-eval/``."""
    _register_sub_skill(skill_dir, "run-eval", "run-eval")
    target = storage.ensure_safe_support_path("demo-skill", "run-eval/README.md")
    assert target == (skill_dir / "skills" / "run-eval" / "README.md").resolve()


def test_support_path_rejects_unregistered_sub_skill_directory(storage, skill_dir):
    with pytest.raises(ValueError, match="not inside a registered sub-skill"):
        storage.ensure_safe_support_path("demo-skill", "skills/unknown/notes.md")


def test_support_path_rejects_sub_skill_without_frontmatter(storage, skill_dir):
    _register_sub_skill(skill_dir, "no-meta", "no-meta", with_frontmatter=False)
    with pytest.raises(ValueError, match="not inside a registered sub-skill"):
        storage.ensure_safe_support_path("demo-skill", "skills/no-meta/notes.md")


def test_support_path_rejects_sub_skill_reusing_parent_name(storage, skill_dir):
    _register_sub_skill(skill_dir, "copy-of-parent", "demo-skill")
    with pytest.raises(ValueError, match="not inside a registered sub-skill"):
        storage.ensure_safe_support_path("demo-skill", "skills/copy-of-parent/notes.md")


def test_support_path_allows_whitelisted_root_files(storage, skill_dir):
    assert storage.ensure_safe_support_path("demo-skill", "AGENTS.md") == (skill_dir / "AGENTS.md").resolve()
    assert storage.ensure_safe_support_path("demo-skill", "README.md") == (skill_dir / "README.md").resolve()


def test_support_path_rejects_unlisted_root_file(storage, skill_dir):
    with pytest.raises(ValueError, match="Paths must live under one of"):
        storage.ensure_safe_support_path("demo-skill", "notes.md")


def test_support_path_rejects_unknown_top_level_directory(storage, skill_dir):
    with pytest.raises(ValueError, match="Paths must live under one of"):
        storage.ensure_safe_support_path("demo-skill", "docs/x.md")


def test_support_path_allows_regular_support_roots(storage):
    assert storage.ensure_safe_support_path("demo-skill", "references/guide.md").name == "guide.md"
    assert storage.ensure_safe_support_path("demo-skill", "scripts/run.py").name == "run.py"


def test_support_path_rejects_nested_skill_md(storage):
    with pytest.raises(ValueError, match="SKILL.md is only allowed at the skill root"):
        storage.ensure_safe_support_path("demo-skill", "references/SKILL.md")
    with pytest.raises(ValueError, match="SKILL.md is only allowed at the skill root"):
        storage.ensure_safe_support_path("demo-skill", "skills/other-skill/SKILL.md")


def test_root_skill_md_stays_readable_and_points_at_the_edit_endpoint(storage, skill_dir):
    storage.write_custom_skill("demo-skill", "SKILL.md", _skill_markdown("demo-skill"))
    assert storage.read_custom_skill_file("demo-skill", "SKILL.md") == _skill_markdown("demo-skill")
    with pytest.raises(ValueError, match="PUT /api/skills/custom/demo-skill"):
        storage.ensure_safe_support_path("demo-skill", "SKILL.md")


def test_delete_support_path_still_allows_nested_cleanup(storage, skill_dir):
    nested = skill_dir / "skills" / "demo-skill"
    nested.mkdir(parents=True, exist_ok=True)
    (nested / "notes.md").write_text("stale", encoding="utf-8")
    storage.delete_custom_skill_file("demo-skill", "skills/demo-skill/notes.md")
    assert not (nested / "notes.md").exists()


def test_write_preserves_the_line_endings_of_the_content(tmp_path, storage):
    """The file must contain exactly the bytes it was given (no CRLF rewriting)."""
    content = "line one\r\nline two\nline three"

    storage.write_custom_skill("demo-skill", "SKILL.md", content)

    written = (tmp_path / "custom" / "demo-skill" / "SKILL.md").read_bytes()
    assert written == content.encode("utf-8")
