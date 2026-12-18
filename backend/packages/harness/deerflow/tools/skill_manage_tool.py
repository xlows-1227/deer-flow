"""Tool for creating and evolving custom skills."""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any
from weakref import WeakValueDictionary

from langchain.tools import tool

from deerflow.agents.lead_agent.prompt import refresh_skills_system_prompt_cache_async
from deerflow.skills.content_rules import scan_content_rules
from deerflow.skills.security_report import mark_skill_unscanned
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.storage.skill_storage import SkillStorage
from deerflow.skills.types import SKILL_MD_FILE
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
SKILL_MANAGE_ACTIONS = ("create", "patch", "edit", "delete", "write_file", "remove_file")
_READ_FILE_ALTERNATIVE = "the sandbox 'read_file' tool"


def _unsupported_action_message(action: str) -> str:
    """Actionable reply for a caller that passed an action this tool lacks."""
    supported = ", ".join(SKILL_MANAGE_ACTIONS)
    return (
        f"Unsupported action '{action}'. Supported actions: {supported}. "
        f"This tool manages skill files and cannot read them; use {_READ_FILE_ALTERNATIVE} "
        "to read a skill or support file."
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
    name: str,
    content: str | None = None,
    path: str | None = None,
    find: str | None = None,
    replace: str | None = None,
    expected_count: int | None = None,
) -> str:
    """Manage custom skills under skills/custom/.

    Supported actions: ``create``, ``patch``, ``edit``, ``delete``,
    ``write_file``, ``remove_file``.  This tool writes skill files only; it
    cannot read files.  To read a skill or support file, use the sandbox
    ``read_file`` tool instead.

    ``write_file`` / ``remove_file`` paths must stay under one of the skill's
    support directories: ``skills/``, ``references/``, ``templates/``,
    ``scripts/``, or ``assets/``.  ``SKILL.md`` is the skill body rather than a
    support file; writing ``path='SKILL.md'`` (or ``'<name>/SKILL.md'``) is
    routed to edit semantics, while other ``SKILL.md`` usage should use
    ``action='edit'`` or ``action='patch'``.

    Args:
        action: One of create, patch, edit, delete, write_file, remove_file. Reading files is not supported; use the sandbox 'read_file' tool instead.
        name: Skill name in hyphen-case.
        content: New file content for create, edit, or write_file.
        path: Supporting file path for write_file or remove_file; must live under skills/, references/, templates/, scripts/, or assets/.
        find: Existing text to replace for patch.
        replace: Replacement text for patch.
        expected_count: Optional expected number of replacements for patch.
    """
    name = SkillStorage.validate_skill_name(name)
    if action not in SKILL_MANAGE_ACTIONS:
        return _unsupported_action_message(action)
    lock = _get_lock(name)
    thread_id = _get_thread_id(runtime)
    skill_storage = get_or_new_skill_storage()

    async with lock:
        if action == "create":
            if await _to_thread(skill_storage.custom_skill_exists, name):
                raise ValueError(f"Custom skill '{name}' already exists.")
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
            return f"Created custom skill '{name}'."

        if action == "edit":
            await _to_thread(skill_storage.ensure_custom_skill_is_editable, name)
            if content is None:
                raise ValueError("content is required for edit.")
            await _to_thread(skill_storage.validate_skill_markdown_content, name, content)
            scan = _rules_or_raise(content, executable=False, location=f"{name}/{SKILL_MD_FILE}")
            skill_file = skill_storage.get_custom_skill_file(name)
            prev_content = await _to_thread(skill_file.read_text, encoding="utf-8")
            await _to_thread(skill_storage.write_custom_skill, name, SKILL_MD_FILE, content)
            await _to_thread(
                skill_storage.append_history,
                name,
                _history_record(action="edit", file_path=SKILL_MD_FILE, prev_content=prev_content, new_content=content, thread_id=thread_id, scanner=scan),
            )
            await _to_thread(mark_skill_unscanned, skill_storage.get_custom_skill_dir(name))
            await refresh_skills_system_prompt_cache_async()
            return f"Updated custom skill '{name}'."

        if action == "patch":
            await _to_thread(skill_storage.ensure_custom_skill_is_editable, name)
            if find is None or replace is None:
                raise ValueError("find and replace are required for patch.")
            skill_file = skill_storage.get_custom_skill_file(name)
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
            return f"Patched custom skill '{name}' ({replacement_count} replacement(s) applied, {occurrences} match(es) found)."

        if action == "delete":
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
            return f"Deleted custom skill '{name}'."

        if action == "write_file":
            await _to_thread(skill_storage.ensure_custom_skill_is_editable, name)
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
                return f"Wrote '{SKILL_MD_FILE}' for custom skill '{name}'."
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
            return f"Wrote '{canonical_path}' for custom skill '{name}'."

        if action == "remove_file":
            await _to_thread(skill_storage.ensure_custom_skill_is_editable, name)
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
            return f"Removed '{path}' from custom skill '{name}'."

        if await _to_thread(skill_storage.public_skill_exists, name):
            raise ValueError(f"'{name}' is a built-in skill. To customise it, create a new skill with the same name under skills/custom/.")
        return _unsupported_action_message(action)


@tool("skill_manage", parse_docstring=True)
async def skill_manage_tool(
    runtime: Runtime,
    action: str,
    name: str,
    content: str | None = None,
    path: str | None = None,
    find: str | None = None,
    replace: str | None = None,
    expected_count: int | None = None,
) -> str:
    """Manage custom skills under skills/custom/.

    Supported actions: ``create``, ``patch``, ``edit``, ``delete``,
    ``write_file``, ``remove_file``.  This tool writes skill files only; it
    cannot read files.  To read a skill or support file, use the sandbox
    ``read_file`` tool instead.

    ``write_file`` / ``remove_file`` paths must stay under one of the skill's
    support directories: ``skills/``, ``references/``, ``templates/``,
    ``scripts/``, or ``assets/``.  ``SKILL.md`` is the skill body rather than a
    support file; writing ``path='SKILL.md'`` (or ``'<name>/SKILL.md'``) is
    routed to edit semantics, while other ``SKILL.md`` usage should use
    ``action='edit'`` or ``action='patch'``.

    Args:
        action: One of create, patch, edit, delete, write_file, remove_file. Reading files is not supported; use the sandbox 'read_file' tool instead.
        name: Skill name in hyphen-case.
        content: New file content for create, edit, or write_file.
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
