"""Tool for creating and evolving custom skills."""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

from langchain.tools import tool

from deerflow.agents.lead_agent.prompt import refresh_skills_system_prompt_cache_async
from deerflow.skills.content_rules import scan_content_rules
from deerflow.skills.parser import parse_skill_file
from deerflow.skills.security_report import mark_skill_unscanned
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.storage.skill_storage import SkillStorage
from deerflow.skills.types import SKILL_MD_FILE, Skill, SkillCategory
from deerflow.tools.sync import make_sync_tool_wrapper
from deerflow.tools.types import Runtime

logger = logging.getLogger(__name__)


class _CrossLoopLock:
    """Per-skill mutex usable from any event loop.

    ``skill_manage`` is reached both from the run's event loop (the async tool
    path) and from ``skill_manage_tool.func`` inside a worker thread, where the
    sync wrapper calls ``asyncio.run()`` and therefore creates a fresh loop. A
    bare ``asyncio.Lock`` binds to the first loop that has to wait, so every
    later loop fails with "bound to a different event loop".
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()

    async def __aenter__(self) -> _CrossLoopLock:
        while not self._lock.acquire(blocking=False):
            await asyncio.sleep(0.01)
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._lock.release()


_skill_locks: WeakValueDictionary[str, _CrossLoopLock] = WeakValueDictionary()
_skill_locks_guard = threading.Lock()

# Kept in one place so the tool description and the unsupported-action message
# can never drift apart.
SKILL_MANAGE_ACTIONS = (
    "list",
    "read",
    "validate",
    "create",
    "patch",
    "edit",
    "delete",
    "write_file",
    "remove_file",
)


def _unsupported_action_message(action: str) -> str:
    """Actionable reply for a caller that passed an action this tool lacks."""
    supported = ", ".join(SKILL_MANAGE_ACTIONS)
    return (
        f"Unsupported action '{action}'. Supported actions: {supported}. "
        "Use action='read' to read a skill file; the sandbox 'read_file' tool also works for files "
        "outside the skills directory."
    )


def _get_lock(name: str) -> _CrossLoopLock:
    with _skill_locks_guard:
        lock = _skill_locks.get(name)
        if lock is None:
            lock = _CrossLoopLock()
            _skill_locks[name] = lock
        return lock


def _get_thread_id(runtime: Runtime | None) -> str | None:
    if runtime is None:
        return None
    if runtime.context and runtime.context.get("thread_id"):
        return runtime.context.get("thread_id")
    return runtime.config.get("configurable", {}).get("thread_id")


def _history_record(*, action: str, file_path: str, prev_content: str | None, new_content: str | None, thread_id: str | None, scanner: dict[str, Any]) -> dict[str, Any]:
    return {
        "action": action,
        "author": "agent",
        "thread_id": thread_id,
        "file_path": file_path,
        "prev_content": prev_content,
        "new_content": new_content,
        "scanner": scanner,
    }


def _is_skill_md_path(path: str, name: str) -> bool:
    """Return True when *path* points at the skill body (``SKILL.md``)."""
    normalized = path.replace("\\", "/").strip("/").casefold()
    return normalized in {SKILL_MD_FILE.casefold(), f"{name}/{SKILL_MD_FILE}".casefold()}


def _ensure_mutable_custom_skill(skill_storage: SkillStorage, name: str) -> None:
    """Guard the mutating actions against built-in skills.

    Editing a built-in skill in place is not possible — the built-in copy is
    read-only — and the previous error (``FileNotFoundError`` on the missing
    custom SKILL.md) gave the caller no idea what to do.  Creating a custom
    skill with the same name is the sanctioned way to customise a built-in.
    """
    if skill_storage.custom_skill_exists(name):
        return
    # A custom directory may hold in-progress files before SKILL.md arrives
    # (``ensure_custom_skill_is_editable`` treats that state as editable), so
    # an existing directory is never mistaken for a built-in skill.  When the
    # directory already carries owner metadata, settle ownership here: content
    # validation and the security scan run next, and a non-owner would otherwise
    # only be rejected later by ``write_custom_skill``, after that work.  A
    # directory that already holds a skill body is settled the same way: a
    # legacy body without owner metadata belongs to the default account alone,
    # so the write is refused up front instead of after the validation and the
    # security scan have run.  A directory without owner metadata and without a
    # body keeps the old behaviour (bootstrap or in-progress directory, nothing
    # to gate yet).
    skill_dir = skill_storage.get_custom_skill_dir(name)
    if skill_dir.exists():
        if skill_storage.custom_skill_owner(skill_dir) is not None or (skill_dir / SKILL_MD_FILE).exists():
            skill_storage.ensure_custom_skill_is_editable(name)
        return
    if skill_storage.public_skill_exists(name):
        raise ValueError(
            f"'{name}' is a built-in skill. To customise it, create a new skill with the same name "
            "under skills/custom/ (action='create'), then edit that custom copy."
        )
    skill_storage.ensure_custom_skill_is_editable(name)


def _resolve_custom_skill_dir_name(skill_storage: SkillStorage, name: str) -> str:
    """Map a skill's frontmatter name onto the directory that actually holds it.

    The loader registers a skill under its frontmatter ``name`` while every
    storage and editing path addresses it by directory name.  When the two
    disagree the skill is listed but cannot be read or edited, so the
    frontmatter name is resolved to the owning directory here.  The name is
    returned unchanged when no custom skill matches.
    """
    if skill_storage.custom_skill_exists(name):
        return name
    try:
        skills = skill_storage.load_skills(enabled_only=False)
    except Exception:
        logger.warning("Could not load skills to resolve skill name %r", name, exc_info=True)
        return name
    for skill in skills:
        if skill.category != SkillCategory.CUSTOM or skill.name != name:
            continue
        parts = skill.relative_path.parts
        if len(parts) != 1:
            # A nested sub-skill has no top-level directory of its own.
            continue
        if skill_storage.custom_skill_exists(parts[0]):
            return parts[0]
    return name


def _existing_custom_skill_dir(skill_storage: SkillStorage, name: str) -> str | None:
    """Directory of the custom skill whose frontmatter name is *name*.

    The directory name and the frontmatter name can disagree, so a skill may
    exist under another directory.  Creating a second skill with the same
    frontmatter name would shadow the first one in the loader.
    """
    try:
        skills = skill_storage.load_skills(enabled_only=False)
    except Exception:
        logger.warning("Could not load skills to look up %r", name, exc_info=True)
        return None
    for skill in skills:
        if skill.category != SkillCategory.CUSTOM or skill.name != name:
            continue
        parts = skill.relative_path.parts
        if len(parts) == 1 and skill_storage.custom_skill_exists(parts[0]):
            return parts[0]
    return None


def _frontmatter_name_mismatch(skill_storage: SkillStorage, name: str) -> str | None:
    """Frontmatter name of the skill in ``custom/<name>`` when it differs.

    The platform addresses a skill by its directory name and requires the
    frontmatter to carry the same name, so a mismatch makes the body
    impossible to rewrite.
    """
    if not skill_storage.custom_skill_exists(name):
        return None
    skill_file = skill_storage.get_custom_skill_file(name)
    try:
        skill = parse_skill_file(skill_file, SkillCategory.CUSTOM, Path(name))
    except Exception:
        logger.warning("Could not parse %s", skill_file, exc_info=True)
        return None
    if skill is None or skill.name == name:
        return None
    return skill.name


def _raise_on_name_mismatch(skill_storage: SkillStorage, name: str) -> None:
    """Refuse to rewrite a body whose frontmatter name differs from the directory.

    The storage layer addresses a skill by its directory name and the write
    path requires the frontmatter to carry the same name, so the mismatch has
    to be repaired on disk before the body can be edited.
    """
    declared = _frontmatter_name_mismatch(skill_storage, name)
    if declared is None:
        return
    raise ValueError(
        f"Custom skill directory 'skills/custom/{name}' declares frontmatter name '{declared}'. "
        f"A skill is addressed by its directory name and its frontmatter name must match it, so the body cannot be "
        f"validated or rewritten until the two agree. Repair it, cheapest first: "
        f"(1) rename the directory to '{declared}' — the directory name is not referenced outside the tree; "
        f"(2) change the frontmatter name to '{name}' — that changes the name the loader registers, so saved "
        f"enable/disable state falls back to the default, a clash with another skill is resolved by duplicate-name "
        f"precedence, and references to the old name stop resolving; "
        f"(3) rewrite the body with action='write_file' and path='{SKILL_MD_FILE}' — the same risk as (2) with the "
        f"largest edit."
    )


def _directory_holds_skill_body(skill_dir: Path) -> bool:
    """Whether a directory contains a ``SKILL.md`` anywhere below it."""
    return any(True for _ in skill_dir.rglob(SKILL_MD_FILE))


def _incomplete_custom_skill_dirs(skill_storage: SkillStorage, custom_skills: list[Skill]) -> list[str]:
    """Custom directories that hold no skill body at their own root.

    These are leftovers from interrupted writes, renamed copies or extracted
    archives.  They are invisible to the skill loader, so the model cannot see
    them unless they are reported here.

    Only directories the caller may reach are reported: a directory that
    belongs to another user is named nowhere, the same way the storage layer
    answers "not found" for somebody else's skill.
    """
    root = skill_storage.get_skills_root_path() / SkillCategory.CUSTOM.value
    if not root.is_dir():
        return []
    with_skill_body = {skill.relative_path.parts[0] for skill in custom_skills if len(skill.relative_path.parts) == 1}
    incomplete: list[str] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        if entry.name in with_skill_body:
            continue
        nested = [skill for skill in custom_skills if skill.relative_path.parts and skill.relative_path.parts[0] == entry.name]
        if nested:
            # Only report directories whose nested skills this caller can see.
            incomplete.append(f"{entry.name} (holds {len(nested)} nested skill(s))")
            continue
        has_root_body = (entry / SKILL_MD_FILE).exists()
        if has_root_body or _directory_holds_skill_body(entry):
            # A skill body exists but this caller cannot see it, so it belongs
            # to somebody else: naming it would leak another user's assets.
            if not skill_storage.can_access_custom_skill_dir(entry):
                continue
            if has_root_body:
                incomplete.append(f"{entry.name} (SKILL.md could not be loaded)")
                continue
            # A copy whose SKILL.md only exists in nested directories (an
            # extracted archive, a renamed copy).  The loader cannot see it, so
            # report it like any other leftover instead of hiding it.
            incomplete.append(f"{entry.name} (SKILL.md only in nested directories)")
            continue
        # No skill body anywhere: a leftover shell.  Three cases, so that a shell
        # is neither hidden from its owner nor named to strangers:
        #   * owner recorded, caller cannot reach it -> somebody else's, name it nowhere;
        #   * owner recorded, caller can reach it    -> the caller's own, report it;
        #   * no owner metadata                      -> unowned, nothing to leak, report it.
        owner = skill_storage.custom_skill_owner(entry)
        if owner is not None and not skill_storage.can_access_custom_skill_dir(entry):
            continue
        incomplete.append(entry.name)
    return incomplete


def _list_custom_skills(skill_storage: SkillStorage) -> str:
    """List the custom skills that ``action='read'`` can address."""
    skills = skill_storage.load_skills(enabled_only=False)
    custom = [skill for skill in skills if skill.category == SkillCategory.CUSTOM]
    # ``read`` resolves ``custom/<name>`` only, so sub-skills that live inside
    # another skill's ``skills/`` container are reported separately instead of
    # being advertised as readable.
    top_level = [skill for skill in custom if len(skill.relative_path.parts) == 1]
    nested = [skill for skill in custom if len(skill.relative_path.parts) > 1]
    lines: list[str] = []
    if top_level:
        lines.append(f"{len(top_level)} custom skill(s) under skills/custom/:")
        for skill in top_level:
            directory = skill.relative_path.parts[0]
            address = f", address with name='{directory}'" if directory != skill.name else ""
            lines.append(
                f"- {skill.name} (directory: {directory}{address}, enabled: {'yes' if skill.enabled else 'no'})"
            )
        lines.append("Use action='read' with path='SKILL.md' to read one of them.")
    else:
        lines.append("No custom skills found under skills/custom/.")
    if nested:
        lines.append(
            "Nested sub-skills (not addressable with action='read'; they belong to another skill's directory): "
            + ", ".join(f"{skill.name} ({skill.skill_path})" for skill in nested)
        )
    incomplete = _incomplete_custom_skill_dirs(skill_storage, custom)
    if incomplete:
        lines.append(
            "Incomplete directories under skills/custom/ (no SKILL.md at the directory root, so they hold no skill "
            "and cannot be addressed by name; check them before removing them from the skills directory): "
            + ", ".join(incomplete)
        )
    return "\n".join(lines)


def _read_custom_skill_file(skill_storage: SkillStorage, name: str, path: str | None) -> str:
    """Return the content of a file inside a custom skill directory."""
    if not skill_storage.custom_skill_exists(name):
        raise FileNotFoundError(f"Custom skill '{name}' not found.")
    skill_dir = skill_storage.get_custom_skill_dir(name)
    relative_path = (path or SKILL_MD_FILE).replace("\\", "/").strip("/")
    if not relative_path:
        raise ValueError("path must not be empty.")
    target = skill_storage.validate_relative_path(relative_path, skill_dir)
    if not target.is_file():
        raise FileNotFoundError(f"File '{relative_path}' not found for custom skill '{name}'.")
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"'{relative_path}' in custom skill '{name}' is not UTF-8 text, so action='read' cannot return it. "
            "Read text files (SKILL.md and scripts/references/templates) only; use the sandbox file tools for binaries."
        ) from exc


def _validate_custom_skill_content(skill_storage: SkillStorage, name: str, content: str | None) -> str:
    """Check a SKILL.md body against the platform rules without writing it."""
    if content is None:
        if not skill_storage.custom_skill_exists(name):
            raise FileNotFoundError(f"Custom skill '{name}' not found.")
        content = skill_storage.read_custom_skill(name)
    skill_storage.validate_skill_markdown_content(name, content)
    findings = scan_content_rules(content, location=f"{name}/{SKILL_MD_FILE}", executable=False)
    blocking = [finding for finding in findings if finding.severity == "block"]
    if blocking:
        raise ValueError(f"Security scan blocked the content: rule '{blocking[0].rule_id}' at line {blocking[0].line}.")
    warnings = [finding for finding in findings if finding.severity != "block"]
    suffix = f" {len(warnings)} advisory warning(s)." if warnings else ""
    note = _target_mutability_note(skill_storage, name)
    return f"Content for skill '{name}' is valid (frontmatter name matches, security rules passed).{suffix}{note}"


def _target_mutability_note(skill_storage: SkillStorage, name: str) -> str:
    """Report whether the validated target can actually be written here.

    A built-in skill is read-only: the content can only be stored as a custom
    copy, which replaces the built-in for its owner alone.  Saying that up
    front keeps the answer from advertising a write that ``edit`` refuses.
    """
    if skill_storage.custom_skill_exists(name):
        return ""
    if skill_storage.public_skill_exists(name):
        return (
            f" Note: '{name}' is a built-in skill and cannot be written in place; "
            f"create a custom skill with the same name (action='create') to customise it."
        )
    return ""


def _rules_or_raise(content: str, *, executable: bool, location: str) -> dict[str, Any]:
    """Deterministic structural rules only; the model reviews later in the background."""
    findings = scan_content_rules(content, location=location, executable=executable)
    blocking = [finding for finding in findings if finding.severity == "block"]
    if blocking:
        raise ValueError(f"Security scan blocked the write: rule '{blocking[0].rule_id}' at line {blocking[0].line}.")
    return {
        "status": "unscanned",
        "reason": "content changed; pending background rescan",
        "rules": [finding.as_dict(file=location) for finding in findings],
    }


async def _to_thread(func, /, *args, **kwargs):
    return await asyncio.to_thread(func, *args, **kwargs)


async def _skill_manage_impl(
    runtime: Runtime,
    action: str,
    name: str | None = None,
    content: str | None = None,
    path: str | None = None,
    find: str | None = None,
    replace: str | None = None,
    expected_count: int | None = None,
) -> str:
    """Manage custom skills under skills/custom/.

    Supported actions: ``list``, ``read``, ``validate``, ``create``, ``patch``,
    ``edit``, ``delete``, ``write_file``, ``remove_file``.  ``list`` reports the
    custom skills that exist, ``read`` returns a skill file, and ``validate``
    checks a SKILL.md body against the platform rules without writing it.

    ``write_file`` / ``remove_file`` paths must stay under one of the skill's
    support directories: ``skills/``, ``references/``, ``templates/``,
    ``scripts/``, or ``assets/``.  ``SKILL.md`` is the skill body rather than a
    support file; writing ``path='SKILL.md'`` (or ``'<name>/SKILL.md'``) is
    routed to edit semantics, while other ``SKILL.md`` usage should use
    ``action='edit'`` or ``action='patch'``.  For files outside the skills
    directory, use the sandbox ``read_file`` tool.

    Args:
        action: One of list, read, validate, create, patch, edit, delete, write_file, remove_file. Use action='read' to read a skill file; for files outside the skills directory use the sandbox 'read_file' tool.
        name: Skill name in hyphen-case. Not required for action='list'.
        content: New file content for create, edit, or write_file; the body to check for validate.
        path: Supporting file path for write_file or remove_file; must live under skills/, references/, templates/, scripts/, or assets/.
        find: Existing text to replace for patch.
        replace: Replacement text for patch.
        expected_count: Optional expected number of replacements for patch.
    """
    if action not in SKILL_MANAGE_ACTIONS:
        return _unsupported_action_message(action)
    skill_storage = get_or_new_skill_storage()

    if action == "list":
        return await _to_thread(_list_custom_skills, skill_storage)

    if not name:
        raise ValueError(f"'name' is required for action '{action}'.")
    name = SkillStorage.validate_skill_name(name)
    requested_name = name
    if action != "create":
        # A skill whose directory name differs from its frontmatter name is
        # listed under the frontmatter name but lives in another directory;
        # resolve it so read/edit/patch address the real directory.
        name = await _to_thread(_resolve_custom_skill_dir_name, skill_storage, name)
    resolved_note = "" if name == requested_name else f" (name '{requested_name}' resolved to directory '{name}')"
    lock = _get_lock(name)
    thread_id = _get_thread_id(runtime)

    async with lock:
        if action == "read":
            return await _to_thread(_read_custom_skill_file, skill_storage, name, path)

        if action == "validate":
            # A mismatched directory cannot be rewritten, so validating its body
            # would advertise a write that edit/patch refuse: answer with the same
            # "fix the data first" hint, for both the directory and the frontmatter name.
            await _to_thread(_raise_on_name_mismatch, skill_storage, name)
            return await _to_thread(_validate_custom_skill_content, skill_storage, name, content)

        if action == "create":
            if await _to_thread(skill_storage.custom_skill_exists, name):
                raise ValueError(f"Custom skill '{name}' already exists.")
            existing_dir = await _to_thread(_existing_custom_skill_dir, skill_storage, name)
            if existing_dir:
                raise ValueError(
                    f"A custom skill named '{name}' already exists in directory 'skills/custom/{existing_dir}'. "
                    f"Edit that one with action='edit', or use a different name."
                )
            if content is None:
                raise ValueError("content is required for create.")
            await _to_thread(skill_storage.validate_skill_markdown_content, name, content)
            scan = _rules_or_raise(content, executable=False, location=f"{name}/{SKILL_MD_FILE}")
            await _to_thread(skill_storage.write_custom_skill, name, SKILL_MD_FILE, content)
            await _to_thread(
                skill_storage.append_history,
                name,
                _history_record(action="create", file_path=SKILL_MD_FILE, prev_content=None, new_content=content, thread_id=thread_id, scanner=scan),
            )
            await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
            await refresh_skills_system_prompt_cache_async()
            return (
                f"Created custom skill '{name}' at skills/custom/{name}/{SKILL_MD_FILE}. "
                "Next: add support files with action='write_file' using a path under "
                "scripts/, references/, templates/, assets/ or skills/."
            )

        if action == "edit":
            await _to_thread(_ensure_mutable_custom_skill, skill_storage, name)
            await _to_thread(_raise_on_name_mismatch, skill_storage, name)
            if content is None:
                raise ValueError("content is required for edit.")
            await _to_thread(skill_storage.validate_skill_markdown_content, name, content)
            scan = _rules_or_raise(content, executable=False, location=f"{name}/{SKILL_MD_FILE}")
            skill_file = skill_storage.get_custom_skill_file(name)
            if not await _to_thread(skill_file.exists):
                raise ValueError(
                    f"Custom skill '{name}' has no {SKILL_MD_FILE} yet "
                    f"(skills/custom/{name}/{SKILL_MD_FILE}). "
                    f"Use action='create' to write the skill body, or action='write_file' with path='{SKILL_MD_FILE}'."
                )
            prev_content = await _to_thread(skill_file.read_text, encoding="utf-8")
            await _to_thread(skill_storage.write_custom_skill, name, SKILL_MD_FILE, content)
            await _to_thread(
                skill_storage.append_history,
                name,
                _history_record(action="edit", file_path=SKILL_MD_FILE, prev_content=prev_content, new_content=content, thread_id=thread_id, scanner=scan),
            )
            await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
            await refresh_skills_system_prompt_cache_async()
            return f"Updated custom skill '{name}' (skills/custom/{name}/{SKILL_MD_FILE}).{resolved_note}"

        if action == "patch":
            await _to_thread(_ensure_mutable_custom_skill, skill_storage, name)
            await _to_thread(_raise_on_name_mismatch, skill_storage, name)
            if find is None or replace is None:
                raise ValueError("find and replace are required for patch.")
            skill_file = skill_storage.get_custom_skill_file(name)
            if not await _to_thread(skill_file.exists):
                raise ValueError(
                    f"Custom skill '{name}' has no {SKILL_MD_FILE} yet "
                    f"(skills/custom/{name}/{SKILL_MD_FILE}), so there is nothing to patch. "
                    f"Use action='create' to write the skill body, or action='write_file' with path='{SKILL_MD_FILE}'."
                )
            prev_content = await _to_thread(skill_file.read_text, encoding="utf-8")
            occurrences = prev_content.count(find)
            if occurrences == 0:
                raise ValueError("Patch target not found in SKILL.md.")
            if expected_count is not None and occurrences != expected_count:
                raise ValueError(f"Expected {expected_count} replacements but found {occurrences}.")
            replacement_count = expected_count if expected_count is not None else 1
            new_content = prev_content.replace(find, replace, replacement_count)
            await _to_thread(skill_storage.validate_skill_markdown_content, name, new_content)
            scan = _rules_or_raise(new_content, executable=False, location=f"{name}/{SKILL_MD_FILE}")
            await _to_thread(skill_storage.write_custom_skill, name, SKILL_MD_FILE, new_content)
            await _to_thread(
                skill_storage.append_history,
                name,
                _history_record(action="patch", file_path=SKILL_MD_FILE, prev_content=prev_content, new_content=new_content, thread_id=thread_id, scanner=scan),
            )
            await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
            await refresh_skills_system_prompt_cache_async()
            return (
                f"Patched custom skill '{name}' ({replacement_count} replacement(s) applied, "
                f"{occurrences} match(es) found, skills/custom/{name}/{SKILL_MD_FILE}).{resolved_note}"
            )

        if action == "delete":
            await _to_thread(_ensure_mutable_custom_skill, skill_storage, name)
            await _to_thread(
                skill_storage.delete_custom_skill,
                name,
                history_meta=_history_record(
                    action="delete",
                    file_path=SKILL_MD_FILE,
                    prev_content=None,
                    new_content=None,
                    thread_id=thread_id,
                    scanner={"decision": "allow", "reason": "Deletion requested."},
                ),
            )
            await refresh_skills_system_prompt_cache_async()
            return f"Deleted custom skill '{name}' (skills/custom/{name}/).{resolved_note}"

        if action == "write_file":
            await _to_thread(_ensure_mutable_custom_skill, skill_storage, name)
            if path is None or content is None:
                raise ValueError("path and content are required for write_file.")
            if _is_skill_md_path(path, name):
                # SKILL.md is the skill body, not a support file: apply the same
                # validation/scan flow as ``edit`` instead of the support-path
                # allow-list (which only accepts skills/references/...).
                await _to_thread(skill_storage.validate_skill_markdown_content, name, content)
                scan = _rules_or_raise(content, executable=False, location=f"{name}/{SKILL_MD_FILE}")
                skill_file = skill_storage.get_custom_skill_file(name)
                exists = await _to_thread(skill_file.exists)
                prev_content = await _to_thread(skill_file.read_text, encoding="utf-8") if exists else None
                await _to_thread(skill_storage.write_custom_skill, name, SKILL_MD_FILE, content)
                await _to_thread(
                    skill_storage.append_history,
                    name,
                    _history_record(action="write_file", file_path=SKILL_MD_FILE, prev_content=prev_content, new_content=content, thread_id=thread_id, scanner=scan),
                )
                await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
                await refresh_skills_system_prompt_cache_async()
                return f"Wrote '{SKILL_MD_FILE}' for custom skill '{name}' (skills/custom/{name}/{SKILL_MD_FILE}).{resolved_note}"
            path_parts = [part for part in path.replace("\\", "/").strip("/").split("/") if part]
            if ".." not in path_parts and path_parts and path_parts[-1].casefold() == SKILL_MD_FILE.casefold():
                raise ValueError("SKILL.md is the skill body; use action='edit' or action='patch' (or path='SKILL.md').")
            # ``skills/<sub>/...`` is the canonical form; a bare ``<sub>/...`` is
            # remapped onto the on-disk sub-skill so the write and the history
            # record never point at a folder that does not exist.
            canonical_path = await _to_thread(skill_storage.canonical_support_relative_path, name, path)
            target = await _to_thread(skill_storage.ensure_safe_support_path, name, canonical_path)
            exists = await _to_thread(target.exists)
            prev_content = await _to_thread(target.read_text, encoding="utf-8") if exists else None
            executable = "scripts/" in canonical_path or canonical_path.startswith("scripts/")
            scan = _rules_or_raise(content, executable=executable, location=f"{name}/{canonical_path}")
            await _to_thread(skill_storage.write_custom_skill, name, canonical_path, content)
            await _to_thread(
                skill_storage.append_history,
                name,
                _history_record(action="write_file", file_path=canonical_path, prev_content=prev_content, new_content=content, thread_id=thread_id, scanner=scan),
            )
            await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
            await refresh_skills_system_prompt_cache_async()
            return f"Wrote '{canonical_path}' for custom skill '{name}' (skills/custom/{name}/{canonical_path}).{resolved_note}"

        if action == "remove_file":
            await _to_thread(_ensure_mutable_custom_skill, skill_storage, name)
            if path is None:
                raise ValueError("path is required for remove_file.")
            # Delete-only resolver: lets the agent clean up legacy nested
            # residue without widening the write allow-list.
            target = await _to_thread(skill_storage.ensure_deletable_support_path, name, path)
            if not await _to_thread(target.exists):
                raise FileNotFoundError(f"Supporting file '{path}' not found for skill '{name}'.")
            prev_content = await _to_thread(target.read_text, encoding="utf-8")
            await _to_thread(target.unlink)
            await _to_thread(
                skill_storage.append_history,
                name,
                _history_record(
                    action="remove_file",
                    file_path=path,
                    prev_content=prev_content,
                    new_content=None,
                    thread_id=thread_id,
                    scanner={
                        "status": "unscanned",
                        "reason": "content changed; pending background rescan",
                    },
                ),
            )
            await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
            await refresh_skills_system_prompt_cache_async()
            return f"Removed '{path}' from custom skill '{name}' (skills/custom/{name}/{path}).{resolved_note}"

        if await _to_thread(skill_storage.public_skill_exists, name):
            raise ValueError(f"'{name}' is a built-in skill. To customise it, create a new skill with the same name under skills/custom/.")
        return _unsupported_action_message(action)


@tool("skill_manage", parse_docstring=True)
async def skill_manage_tool(
    runtime: Runtime,
    action: str,
    name: str | None = None,
    content: str | None = None,
    path: str | None = None,
    find: str | None = None,
    replace: str | None = None,
    expected_count: int | None = None,
) -> str:
    """Manage custom skills under skills/custom/.

    Supported actions: ``list``, ``read``, ``validate``, ``create``, ``patch``,
    ``edit``, ``delete``, ``write_file``, ``remove_file``.  ``list`` reports the
    custom skills that exist on disk, ``read`` returns a skill file, and
    ``validate`` checks a SKILL.md body against the platform rules without
    writing it.

    A skill body lives at ``skills/custom/<name>/SKILL.md`` and the directory
    name must equal the frontmatter ``name``.  Support files live under
    ``skills/``, ``references/``, ``templates/``, ``scripts/`` or ``assets/``
    inside that same directory.  ``write_file`` / ``remove_file`` paths must
    stay inside one of them; ``SKILL.md`` is the skill body rather than a
    support file, so writing ``path='SKILL.md'`` (or ``'<name>/SKILL.md'``) is
    routed to edit semantics, while other ``SKILL.md`` usage should use
    ``action='edit'`` or ``action='patch'``.  For files outside the skills
    directory, use the sandbox ``read_file`` tool.

    Args:
        action: One of list, read, validate, create, patch, edit, delete, write_file, remove_file. Use action='read' to read a skill file; for files outside the skills directory use the sandbox 'read_file' tool.
        name: Skill name in hyphen-case. Not required for action='list'.
        content: New file content for create, edit, or write_file; the body to check for validate.
        path: Supporting file path for write_file or remove_file; must live under skills/, references/, templates/, scripts/, or assets/.
        find: Existing text to replace for patch.
        replace: Replacement text for patch.
        expected_count: Optional expected number of replacements for patch.
    """
    return await _skill_manage_impl(
        runtime=runtime,
        action=action,
        name=name,
        content=content,
        path=path,
        find=find,
        replace=replace,
        expected_count=expected_count,
    )


skill_manage_tool.func = make_sync_tool_wrapper(_skill_manage_impl, "skill_manage")
