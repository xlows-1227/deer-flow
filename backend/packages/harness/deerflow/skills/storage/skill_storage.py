"""Abstract SkillStorage base class with template-method flows."""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from pathlib import Path

from deerflow.skills.types import SKILL_MD_FILE, Skill, SkillCategory  # noqa: F401

logger = logging.getLogger(__name__)

# ``load_skills`` also runs on the prompt-cache background thread, so one user
# action can scan the same tree several times.  Duplicate-name collisions are
# reported once per process instead of once per scan.  The map is keyed by
# skill name and holds the last reported state, so it stays bounded by the
# number of skill names and a changed tree is reported again.
_REPORTED_DUPLICATE_SKILLS: dict[str, tuple[str, str, tuple[str, ...]]] = {}

_SKILL_NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class SkillStorage(ABC):
    """Abstract base for skill storage backends.

    Subclasses implement a small set of storage-medium-specific atomic
    operations; this base class provides final template-method flows
    (load_skills, history serialisation, path helpers, validation) that
    compose them with protocol-level helpers.
    """

    def __init__(self, container_path: str = "/mnt/skills") -> None:
        self._container_root = container_path

    # ------------------------------------------------------------------
    # Static protocol helpers (not storage-specific)
    # ------------------------------------------------------------------

    @staticmethod
    def validate_skill_name(name: str) -> str:
        """Validate and normalise a skill name; return the normalised form."""
        normalized = name.strip()
        if not _SKILL_NAME_PATTERN.fullmatch(normalized):
            raise ValueError("Skill name must be hyphen-case using lowercase letters, digits, and hyphens only.")
        if len(normalized) > 64:
            raise ValueError("Skill name must be 64 characters or fewer.")
        return normalized

    @staticmethod
    def validate_relative_path(relative_path: str, base_dir: Path) -> Path:
        """Validate *relative_path* against *base_dir* and return the resolved target.

        Checks that *relative_path* is non-empty, then joins it with *base_dir*
        and resolves the result (following symlinks).  Raises ``ValueError`` if
        the resolved target does not lie within *base_dir*.
        """
        if not relative_path:
            raise ValueError("relative_path must not be empty.")
        resolved_base = base_dir.resolve()
        target = (resolved_base / relative_path).resolve()
        try:
            target.relative_to(resolved_base)
        except ValueError as exc:
            raise ValueError("relative_path must resolve within the skill directory.") from exc
        return target

    @staticmethod
    def validate_skill_markdown_content(name: str, content: str) -> None:
        """Validate SKILL.md content: parse frontmatter and check name matches."""
        import tempfile

        from deerflow.skills.validation import _validate_skill_frontmatter

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_skill_dir = Path(tmp_dir) / SkillStorage.validate_skill_name(name)
            temp_skill_dir.mkdir(parents=True, exist_ok=True)
            (temp_skill_dir / SKILL_MD_FILE).write_text(content, encoding="utf-8")
            is_valid, message, parsed_name = _validate_skill_frontmatter(temp_skill_dir)
            if not is_valid:
                raise ValueError(message)
            if parsed_name != name:
                raise ValueError(f"Frontmatter name '{parsed_name}' must match requested skill name '{name}'.")

    _ALLOWED_SUPPORT_SUBDIRS = frozenset({"skills", "references", "templates", "scripts", "assets"})

    # Skill-root files that carry project instructions rather than the skill
    # body itself (the body is SKILL.md, which only the edit endpoint writes).
    # Without this list the editor could not save them at all: ``AGENTS.md`` is
    # how a skill documents its own working rules and ``README.md`` is the short
    # human-facing entry point. Both are whitelisted by exact name, so no other
    # root-level path becomes writable.
    _ALLOWED_ROOT_FILES = frozenset({"agents.md", "readme.md"})

    def _is_registered_sub_skill(self, skill_dir: Path, candidate: str, *, parent_name: str) -> bool:
        """Whether ``skill_dir/candidate`` is a sub-skill that declares its own identity.

        Sub-skills legitimately live under ``<skill>/skills/<name>/``, so those
        writes must keep working. Trust is derived from disk only (never from the
        request): the directory must exist, stay inside the skill directory, and
        ship an entry file (``SKILL.md`` or ``README.md``) whose frontmatter
        declares a ``name`` that differs from the parent skill's.
        """
        from deerflow.skills.parser import parse_skill_frontmatter

        name = candidate.strip().strip("/\\")
        if not name or name in {".", ".."} or "/" in name or "\\" in name:
            return False
        resolved_root = skill_dir.resolve()
        sub_dir = skill_dir / "skills" / name
        if not sub_dir.is_dir():
            return False
        try:
            sub_dir.resolve().relative_to(resolved_root)
        except ValueError:
            return False
        for entry_name in (SKILL_MD_FILE, "README.md"):
            entry = sub_dir / entry_name
            if not entry.is_file():
                continue
            try:
                metadata = parse_skill_frontmatter(entry.read_text(encoding="utf-8"), entry)
            except Exception:  # noqa: BLE001 - unparseable entries are simply not registered
                continue
            declared = metadata.get("name")
            if isinstance(declared, str) and declared.strip() and declared.strip().casefold() != parent_name.casefold():
                return True
        return False

    def _resolve_safe_support_path(
        self,
        name: str,
        relative_path: str,
        *,
        require_filename: bool,
    ) -> Path:
        """Validate and return the resolved absolute path under an allowed support directory."""
        normalized_name = self.validate_skill_name(name)
        skill_dir = self.get_custom_skill_dir(normalized_name).resolve()
        normalized_path = relative_path.replace("\\", "/").strip("/")
        if not normalized_path:
            raise ValueError("Path must not be empty.")
        if require_filename and (normalized_path.endswith("/") or normalized_path in self._ALLOWED_SUPPORT_SUBDIRS):
            raise ValueError("Supporting file path must include a filename.")
        relative = Path(normalized_path)
        if relative.is_absolute():
            raise ValueError("Path must be relative.")
        if any(part in {"..", ""} for part in relative.parts):
            raise ValueError("Path must not contain parent-directory traversal.")
        parts = relative.parts
        # ``skills`` is a legitimate support directory (it holds the skill's
        # sub-skills), so ``skills/<other>/...`` stays writable. A path whose
        # first segment repeats the skill's own name can only come from a
        # client prefixing a root-relative path with ``skills/``; accepting it
        # materialises ``<skill>/skills/<skill>/...`` nested copies.
        for index in range(len(parts) - 1):
            if parts[index].casefold() == "skills" and parts[index + 1].casefold() == normalized_name.casefold():
                raise ValueError(
                    f"'{normalized_path}' would create a nested copy of skill '{normalized_name}' "
                    f"(<skill>/skills/{normalized_name}/...). Write the file relative to the skill root instead."
                )
        if parts[-1].casefold() == SKILL_MD_FILE.casefold():
            if len(parts) == 1:
                raise ValueError(
                    f"SKILL.md is the skill body: save it through PUT /api/skills/custom/{normalized_name}, "
                    "not through the support-file path."
                )
            raise ValueError(
                f"SKILL.md is only allowed at the skill root; '{normalized_path}' would create a nested copy. "
                f"Save the skill body through PUT /api/skills/custom/{normalized_name}."
            )
        top_level = parts[0] if parts else ""
        if (
            len(parts) >= 2
            and top_level not in self._ALLOWED_SUPPORT_SUBDIRS
            and self._is_registered_sub_skill(skill_dir, top_level, parent_name=normalized_name)
        ):
            # The skill editor addresses sub-skill files without the "skills/"
            # prefix (``run-eval/README.md``); map them onto the on-disk
            # sub-skill directory instead of creating a new top-level folder.
            relative = Path("skills") / relative
            parts = relative.parts
            top_level = parts[0]
            allowed_root = (skill_dir / "skills" / parts[1]).resolve()
        elif top_level in self._ALLOWED_SUPPORT_SUBDIRS:
            allowed_root = (skill_dir / top_level).resolve()
            if top_level == "skills":
                # ``skills/`` holds sub-skills, so only the container itself
                # (directory creation) or a path inside a disk-registered
                # sub-skill is writable. ``skills/foo.md`` and ``skills/docs/x``
                # are exactly the shapes the nested-copy bug produced.
                container_only = len(parts) == 1 and not require_filename
                registered = len(parts) >= 3 and self._is_registered_sub_skill(
                    skill_dir,
                    parts[1],
                    parent_name=normalized_name,
                )
                if not (container_only or registered):
                    raise ValueError(
                        f"'{normalized_path}' is not inside a registered sub-skill. Sub-skill writes require an existing "
                        f"'<skill>/skills/<sub>/' directory whose SKILL.md or README.md declares its own 'name' "
                        f"different from '{normalized_name}'.",
                    )
        elif len(parts) == 1 and top_level.casefold() in self._ALLOWED_ROOT_FILES:
            # Whitelisted skill-root instruction file (AGENTS.md / README.md).
            allowed_root = skill_dir
        else:
            raise ValueError(
                f"Paths must live under one of: {', '.join(sorted(self._ALLOWED_SUPPORT_SUBDIRS))}"
                f", or the skill-root files {', '.join(sorted(self._ALLOWED_ROOT_FILES))}.",
            )
        target = (skill_dir / relative).resolve()
        try:
            target.relative_to(allowed_root)
        except ValueError as exc:
            raise ValueError("Path must stay within the selected support directory.") from exc
        return target

    def ensure_safe_support_path(
        self,
        name: str,
        relative_path: str,
    ) -> Path:
        """Validate and return the resolved absolute path for a *write* target.

        Only accepts the shapes the editor may create; nested copies of the
        skill itself stay rejected.  Deletion has its own entry point
        (:meth:`ensure_deletable_support_path`) so cleaning up legacy residue
        never widens what may be written.
        """
        normalized_path = relative_path.replace("\\", "/").strip("/")
        if not normalized_path or normalized_path.endswith("/"):
            raise ValueError("Supporting file path must include a filename.")
        return self._resolve_safe_support_path(
            name,
            normalized_path,
            require_filename=True,
        )

    def canonical_support_relative_path(self, name: str, relative_path: str) -> str:
        """Validate and return the canonical skill-relative path for a write.

        Sub-skill paths may arrive without the ``skills/`` prefix (the editor
        strips it); this resolves them onto the real on-disk location so callers
        write to the validated target instead of the raw request path.
        """
        target = self.ensure_safe_support_path(name, relative_path)
        skill_dir = self.get_custom_skill_dir(self.validate_skill_name(name)).resolve()
        return target.relative_to(skill_dir).as_posix()

    def ensure_safe_support_dir_path(
        self,
        name: str,
        relative_path: str,
    ) -> Path:
        """Validate and return the resolved absolute path for a support directory."""
        return self._resolve_safe_support_path(
            name,
            relative_path,
            require_filename=False,
        )

    def ensure_deletable_support_path(self, name: str, relative_path: str) -> Path:
        """Resolve a path that may be *deleted* under ``custom/<name>/``.

        Deletion is the only operation that must reach legacy nested residue
        (``<skill>/skills/<skill>/...``) produced by older clients, so it skips
        the write-shape allow-list.  Every containment guard still applies, and
        nothing here grants write access: the returned path is only used to
        unlink an existing file.
        """
        normalized_name = self.validate_skill_name(name)
        skill_dir = self.get_custom_skill_dir(normalized_name).resolve()
        normalized_path = relative_path.replace("\\", "/").strip("/")
        if not normalized_path or normalized_path.endswith("/"):
            raise ValueError("Supporting file path must include a filename.")
        relative = Path(normalized_path)
        if relative.is_absolute():
            raise ValueError("Path must be relative.")
        if any(part in {"..", ""} for part in relative.parts):
            raise ValueError("Path must not contain parent-directory traversal.")
        if relative.parts[-1].casefold() == SKILL_MD_FILE.casefold() and len(relative.parts) == 1:
            raise ValueError("SKILL.md cannot be deleted.")
        target = (skill_dir / relative).resolve()
        try:
            target.relative_to(skill_dir)
        except ValueError as exc:
            raise ValueError("Path must stay within the skill directory.") from exc
        return target

    # ------------------------------------------------------------------
    # Abstract atomic operations (storage-medium specific)
    # ------------------------------------------------------------------

    @abstractmethod
    def get_skills_root_path(self) -> Path:
        """Absolute host path to the skills root, used for sandbox mounts.

        Origin: ``deerflow.skills.loader.get_skills_root_path``.
        """

    @abstractmethod
    def _iter_skill_files(self) -> Iterable[tuple[SkillCategory, Path, Path]]:
        """Yield ``(category, category_root, skill_md_path)`` for every SKILL.md.

        Origin: extracted from directory-walk logic inside
        ``deerflow.skills.loader.load_skills``.
        """

    def _resolve_skill_owner_hook(
        self,
        category: SkillCategory,
        skill_dir: Path,
    ) -> str | None:
        """Optional hook for storage backends to attach owner_user_id.

        Base implementation returns ``None`` (e.g. in-memory or public-only
        implementations).  File-backed custom-skill stores override this to
        read the on-disk ownership metadata.  Called once per parsed skill
        inside :meth:`load_skills`.
        """
        return None

    @abstractmethod
    def read_custom_skill(self, name: str) -> str:
        """Read SKILL.md content for a custom skill.

        Origin: ``deerflow.skills.manager.read_custom_skill_content``.
        """

    @abstractmethod
    def read_public_skill(self, name: str) -> str:
        """Read SKILL.md content for a public skill."""

    @abstractmethod
    def write_custom_skill(self, name: str, relative_path: str, content: str) -> None:
        """Atomically write a text file under ``custom/<name>/<relative_path>``.

        Origin: ``deerflow.skills.manager.atomic_write``.
        """

    @abstractmethod
    async def ainstall_skill_from_archive(
        self,
        archive_path: str | Path,
        *,
        model_name: str | None = None,
        app_config: object | None = None,
        allow_system_fallback: bool = False,
    ) -> dict:
        """Async install of a skill from a ``.skill`` ZIP archive.

        ``model_name`` optionally overrides the model used for the security
        scan. ``None`` keeps the configured/default scan model.  When it is the
        creator's model and ``allow_system_fallback`` is true, a broken model
        degrades to the system scan model instead of leaving the skill
        unscanned.

        Origin: ``deerflow.skills.installer.ainstall_skill_from_archive``.
        """

    def install_skill_from_archive(
        self,
        archive_path: str | Path,
        *,
        model_name: str | None = None,
        app_config: object | None = None,
        allow_system_fallback: bool = False,
    ) -> dict:
        """Sync wrapper — delegates to :meth:`ainstall_skill_from_archive`."""
        from deerflow.skills.installer import _run_async_install

        return _run_async_install(
            self.ainstall_skill_from_archive(
                archive_path,
                model_name=model_name,
                app_config=app_config,
                allow_system_fallback=allow_system_fallback,
            )
        )

    @abstractmethod
    def delete_custom_skill(self, name: str, *, history_meta: dict | None = None) -> None:
        """Delete a custom skill (validation + optional history + directory removal).

        Origin: ``app.gateway.routers.skills.delete_custom_skill`` + ``skill_manage_tool``.
        """

    @abstractmethod
    def custom_skill_exists(self, name: str) -> bool:
        """Origin: ``deerflow.skills.manager.custom_skill_exists``."""

    @abstractmethod
    def public_skill_exists(self, name: str) -> bool:
        """Origin: ``deerflow.skills.manager.public_skill_exists``."""

    @abstractmethod
    def append_history(self, name: str, record: dict) -> None:
        """Append a JSONL history entry for ``name``.

        Origin: ``deerflow.skills.manager.append_history``.
        """

    @abstractmethod
    def read_history(self, name: str) -> list[dict]:
        """Return all history records for ``name``, oldest first.

        Origin: ``deerflow.skills.manager.read_history``.
        """

    # ------------------------------------------------------------------
    # Versions (protocol-level; storage-medium specific persistence)
    # ------------------------------------------------------------------

    @abstractmethod
    def create_skill_version(
        self,
        name: str,
        *,
        action: str,
        author: str,
        message: str | None = None,
        thread_id: str | None = None,
    ) -> dict:
        """Create an immutable snapshot version for a custom skill.

        Implementations should return the created version metadata.
        """

    @abstractmethod
    def list_skill_versions(self, name: str) -> list[dict]:
        """List versions for a custom skill, newest-first."""

    @abstractmethod
    def list_skill_version_files(self, name: str, seq: int) -> list[dict[str, str | int | None]]:
        """List files for a specific version snapshot, same shape as list_custom_skill_files()."""

    @abstractmethod
    def read_skill_version_file(self, name: str, seq: int, relative_path: str) -> str:
        """Read a text file from a specific version snapshot."""

    @abstractmethod
    def restore_skill_version(
        self,
        name: str,
        seq: int,
        *,
        author: str,
        thread_id: str | None = None,
    ) -> dict:
        """Restore a custom skill directory from a version snapshot.

        Implementations should be careful to preserve history/version metadata stores.
        """

    # ------------------------------------------------------------------
    # Concrete path helpers (layout is part of the SKILL.md protocol)
    # ------------------------------------------------------------------

    def get_container_root(self) -> str:
        """Origin: ``deerflow.config.skills_config.SkillsConfig.container_path`` accessor."""
        return self._container_root

    def get_custom_skill_dir(self, name: str) -> Path:
        """Path to ``custom/<name>``. Does not create the directory.

        Origin: ``deerflow.skills.manager.get_custom_skill_dir``.
        """
        normalized_name = self.validate_skill_name(name)
        return self.get_skills_root_path() / SkillCategory.CUSTOM.value / normalized_name

    def get_custom_skill_file(self, name: str) -> Path:
        """Path to ``custom/<name>/SKILL.md``.

        Origin: ``deerflow.skills.manager.get_custom_skill_file``.
        """
        normalized_name = self.validate_skill_name(name)
        return self.get_custom_skill_dir(normalized_name) / SKILL_MD_FILE

    def get_skill_history_file(self, name: str) -> Path:
        """Path to ``custom/.history/<name>.jsonl``. Does not create parents.

        Origin: ``deerflow.skills.manager.get_skill_history_file``.
        """
        normalized_name = self.validate_skill_name(name)
        return self.get_skills_root_path() / SkillCategory.CUSTOM.value / ".history" / f"{normalized_name}.jsonl"

    def get_skill_versions_dir(self, name: str) -> Path:
        """Path to ``custom/.versions/<name>``. Does not create parents."""
        normalized_name = self.validate_skill_name(name)
        return self.get_skills_root_path() / SkillCategory.CUSTOM.value / ".versions" / normalized_name

    def get_skill_versions_index_file(self, name: str) -> Path:
        """Path to ``custom/.versions/<name>/index.jsonl``. Does not create parents."""
        return self.get_skill_versions_dir(name) / "index.jsonl"

    @staticmethod
    def validate_skill_version_seq(seq: int) -> int:
        """Validate a version sequence id and return the normalised int."""
        if not isinstance(seq, int):
            raise ValueError("Version seq must be an integer.")
        if seq <= 0:
            raise ValueError("Version seq must be >= 1.")
        return seq

    # ------------------------------------------------------------------
    # Final template-method flows
    # ------------------------------------------------------------------

    @staticmethod
    def _skill_preference_key(skill: Skill) -> tuple[int, int, int, float]:
        """Rank two skills that share a name; the lower key wins.

        A custom skill outranks a public one with the same name.  A skill
        directory that sits directly under ``public/`` or ``custom/`` is the
        canonical location, so it outranks a copy that was left in a nested
        folder.  Within the same depth, a directory whose name matches the
        frontmatter ``name`` outranks a renamed copy.  The newest file wins
        the remaining ties so the winner is stable across restarts.
        """
        relative = Path(skill.relative_path)
        depth = len(relative.parts)
        name_matches_dir = 0 if relative.name == skill.name else 1
        category_rank = 0 if skill.category == SkillCategory.CUSTOM else 1
        try:
            mtime = skill.skill_file.stat().st_mtime
        except OSError:
            mtime = 0.0
        return (category_rank, depth, name_matches_dir, -mtime)

    def _parse_skill_candidates(self) -> dict[str, list[Skill]]:
        """Parse every skill file on disk, grouped by skill name.

        Several directories may declare the same skill name (a renamed copy, a
        version snapshot left in the skill tree, an archive extracted twice).
        The copies are kept side by side instead of being merged away, so a
        caller that resolves visibility per owner can still fall back to the
        built-in copy when the custom copy belongs to somebody else.
        """
        from deerflow.skills.parser import parse_skill_file

        candidates: dict[str, list[Skill]] = {}
        for category, category_root, md_path in self._iter_skill_files():
            owner_id = self._resolve_skill_owner_hook(category, md_path.parent)
            skill = parse_skill_file(
                md_path,
                category=category,
                relative_path=md_path.parent.relative_to(category_root),
                owner_user_id=owner_id,
            )
            if not skill:
                logger.warning(
                    "Skipping skill file with invalid frontmatter: %s",
                    md_path,
                )
                continue
            candidates.setdefault(skill.name, []).append(skill)
        return candidates

    def load_skill_candidates(self) -> dict[str, list[Skill]]:
        """Every discovered skill copy, grouped by skill name.

        Unlike :meth:`load_skills` no copy is dropped.  A custom skill that
        shares its name with a built-in skill only replaces the built-in one
        for the callers that can reach that custom copy, so the visibility
        decision has to be made with both copies at hand.
        """
        candidates = self._parse_skill_candidates()
        self._merge_enabled_state([skill for group in candidates.values() for skill in group])
        return candidates

    @staticmethod
    def _merge_enabled_state(skills: list[Skill]) -> None:
        """Merge the enable toggle from the extensions config into *skills*.

        The config is re-read on every call so a change made by another
        process is picked up immediately.
        """
        try:
            from deerflow.config.extensions_config import ExtensionsConfig

            extensions_config = ExtensionsConfig.from_file()
            for skill in skills:
                skill.enabled = extensions_config.is_skill_enabled(skill.name, skill.category)
        except Exception as e:
            logger.warning("Failed to load extensions config: %s", e)

    @classmethod
    def _report_duplicate_skill(cls, skill_name: str, group: list[Skill], winner: Skill) -> None:
        """Log a same-name collision once per process state.

        Two copies in the same category are a genuine duplicate (a stale
        version snapshot, an archive extracted twice) and are reported as a
        warning.  A custom copy that carries the name of a built-in skill is
        the sanctioned way to customise a built-in, so it is reported as
        information only — otherwise every scan would warn about a deliberate
        override.
        """
        paths = [skill.skill_file for skill in group]
        ignored = [path for path in paths if path != winner.skill_file]
        report_key = (skill_name, str(winner.skill_file), tuple(str(path) for path in ignored))
        if _REPORTED_DUPLICATE_SKILLS.get(skill_name) == report_key:
            return
        _REPORTED_DUPLICATE_SKILLS[skill_name] = report_key
        if len({skill.category for skill in group}) > 1:
            logger.info(
                "Custom skill %r overrides the built-in skill of the same name; using %s and ignoring: %s",
                skill_name,
                winner.skill_file,
                ", ".join(str(path) for path in ignored),
            )
            return
        logger.warning(
            "Duplicate skill name %r found in %d locations; using %s and ignoring: %s",
            skill_name,
            len(paths),
            winner.skill_file,
            ", ".join(str(path) for path in ignored),
        )

    def load_skills(self, *, enabled_only: bool = False) -> list[Skill]:
        """Discover all skills, merge enabled state, sort and optionally filter.

        Several directories may declare the same skill name (a renamed copy, a
        version snapshot left in the skill tree, an archive extracted twice).
        The winner is picked deterministically and every shadowed copy is
        logged, so a stale duplicate can no longer silently replace the real
        skill.
        """
        candidates = self._parse_skill_candidates()

        skills_by_name: dict[str, Skill] = {}
        for skill_name, group in candidates.items():
            winner = min(group, key=self._skill_preference_key)
            skills_by_name[skill_name] = winner
            if len(group) > 1:
                self._report_duplicate_skill(skill_name, group, winner)

        for skill in skills_by_name.values():
            directory_name = Path(skill.relative_path).name
            if directory_name != skill.name:
                # Renamed directories and renamed copies are common in existing
                # trees (several built-in skills ship this way), so this is
                # informational: only an actual name collision is a warning.
                logger.info(
                    "Skill %r is stored in directory %r; the frontmatter name is what "
                    "addresses the skill on disk.",
                    skill.name,
                    directory_name,
                )

        skills = list(skills_by_name.values())

        # Merge enabled state from extensions config (re-read every call so
        # changes made by another process are picked up immediately).
        self._merge_enabled_state(skills)

        if enabled_only:
            skills = [s for s in skills if s.enabled]

        skills.sort(key=lambda s: s.name)
        return skills

    def load_skills_for_caller(
        self,
        *,
        is_visible: Callable[[Skill], bool],
        enabled_only: bool = False,
    ) -> list[Skill]:
        """Load the skills one caller may see, resolving same-name copies per copy.

        A custom skill may carry the name of a built-in skill: that is the
        supported way to customise a built-in.  Such a copy replaces the
        built-in only for the callers that can reach it, so the winner of a
        name group is picked among the copies that are visible to *this*
        caller.  A caller that cannot reach the custom copy keeps seeing the
        built-in one.

        ``is_visible`` decides per copy; it must not widen access beyond what
        the caller is allowed to see.
        """
        candidates = self._parse_skill_candidates()
        all_skills = [skill for group in candidates.values() for skill in group]
        self._merge_enabled_state(all_skills)

        skills: list[Skill] = []
        for skill_name, group in candidates.items():
            visible = [skill for skill in group if is_visible(skill)]
            if enabled_only:
                visible = [skill for skill in visible if skill.enabled]
            if not visible:
                continue
            winner = min(visible, key=self._skill_preference_key)
            if len(visible) > 1:
                self._report_duplicate_skill(skill_name, visible, winner)
            skills.append(winner)

        skills.sort(key=lambda s: s.name)
        return skills

    def ensure_custom_skill_is_editable(self, name: str) -> None:
        """Origin: ``deerflow.skills.manager.ensure_custom_skill_is_editable``."""
        normalized_name = self.validate_skill_name(name)
        if self.custom_skill_exists(normalized_name):
            return
        # A custom directory may already contain in-progress files before SKILL.md exists.
        if self.get_custom_skill_dir(normalized_name).exists():
            return
        if self.public_skill_exists(normalized_name):
            # Bootstrap an empty custom override directory; SKILL.md may arrive in the same apply batch.
            self.get_custom_skill_dir(normalized_name).mkdir(parents=True, exist_ok=True)
            return
        raise FileNotFoundError(f"Custom skill '{name}' not found.")

    def _can_access_custom_skill_dir(self, skill_dir: Path) -> bool:
        """Whether the *current caller scope* may read/write ``skill_dir``.

        Backends that scope custom skills per caller (``LocalSkillStorage``)
        override this so every flow in the base class inherits the same gate.
        Backends without caller scoping have no identity to check and keep
        their existing filtering.
        """
        return True

    def can_access_custom_skill_dir(self, skill_dir: Path) -> bool:
        """Whether the current caller scope may reach ``skill_dir``.

        Public counterpart of :meth:`_can_access_custom_skill_dir` for callers
        that only hold a directory path — for example the tool that reports
        leftover directories under ``skills/custom/``.  It must never be used
        to widen what a caller may read; it only decides what may be *named*.
        """
        return self._can_access_custom_skill_dir(skill_dir)

    def custom_skill_owner(self, skill_dir: Path) -> str | None:
        """Owner metadata recorded for ``skill_dir``, or ``None`` when there is none.

        It separates "a leftover that belongs to somebody else" (owner recorded,
        not reachable) from "an unowned leftover" (no metadata, nothing to leak).
        Backends without ownership metadata return ``None`` for everything.
        """
        return None

    def list_custom_skill_files(self, name: str, *, shared_read: bool = False) -> list[dict[str, str | int | None]]:
        """Return a flat list of files and directories under custom/<name>/.

        Each entry contains ``path`` (relative), ``type`` (``file`` | ``directory``),
        and ``size`` (bytes, files only).

        The ownership gate lives here — not in the HTTP layer — so every
        backend inherits it and a new caller cannot accidentally expose another
        user's file tree.  ``shared_read`` may only be set by a caller that has
        *already* proven a read grant (share row, admin) for this skill; it
        never comes from a request field.
        """
        import os

        normalized_name = self.validate_skill_name(name)
        skill_dir = self.get_custom_skill_dir(normalized_name)
        if not skill_dir.exists() or not (shared_read or self._can_access_custom_skill_dir(skill_dir)):
            # Uniform "not found": never let a caller tell "someone else's"
            # apart from "does not exist".
            raise FileNotFoundError(f"Custom skill '{normalized_name}' not found.")

        entries: list[dict[str, str | int | None]] = []
        for current_root, dir_names, file_names in os.walk(skill_dir, followlinks=False):
            dir_names[:] = sorted(d for d in dir_names if not d.startswith("."))
            rel_root = Path(current_root).relative_to(skill_dir)
            for directory in sorted(dir_names):
                rel_path = str(rel_root / directory) if rel_root.parts else directory
                entries.append({"path": rel_path.replace("\\", "/"), "type": "directory", "size": None})
            for filename in sorted(file_names):
                if filename.startswith("."):
                    continue
                rel_path = str(rel_root / filename) if rel_root.parts else filename
                file_path = Path(current_root) / filename
                entries.append(
                    {
                        "path": rel_path.replace("\\", "/"),
                        "type": "file",
                        "size": file_path.stat().st_size,
                    }
                )
        return entries

    _BINARY_READ_SUFFIXES = frozenset(
        {".skill", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"},
    )

    def read_custom_skill_file(self, name: str, relative_path: str, *, shared_read: bool = False) -> str:
        """Read a text file under custom/<name>/ by relative path.

        ``shared_read`` may only be set by a caller that has *already* proven a
        read grant (share row, admin) for this skill; it never comes from a
        request field.  It lifts the ownership gate, not the path validation.
        """
        normalized_name = self.validate_skill_name(name)
        skill_dir = self.get_custom_skill_dir(normalized_name)
        if shared_read:
            if not skill_dir.exists():
                raise FileNotFoundError(f"Custom skill '{normalized_name}' not found.")
        else:
            self.ensure_custom_skill_is_editable(normalized_name)
        normalized_path = relative_path.replace("\\", "/").lstrip("/")
        if normalized_path == SKILL_MD_FILE:
            if shared_read:
                skill_md = skill_dir / SKILL_MD_FILE
                if not skill_md.is_file():
                    raise FileNotFoundError(f"File '{normalized_path}' not found for skill '{normalized_name}'.")
                return skill_md.read_text(encoding="utf-8")
            return self.read_custom_skill(name)
        if Path(normalized_path).suffix.lower() in self._BINARY_READ_SUFFIXES:
            raise ValueError(f"Binary file '{normalized_path}' cannot be read as text.")
        target = self.validate_relative_path(normalized_path, skill_dir)
        if not target.is_file():
            raise FileNotFoundError(f"File '{normalized_path}' not found for skill '{normalized_name}'.")
        return target.read_text(encoding="utf-8")

    def mkdir_custom_skill_directory(self, name: str, relative_path: str) -> None:
        """Create a directory under an allowed support subdirectory."""
        normalized_name = self.validate_skill_name(name)
        self.ensure_custom_skill_is_editable(normalized_name)
        target = self.ensure_safe_support_dir_path(normalized_name, relative_path)
        target.mkdir(parents=True, exist_ok=True)

    def write_custom_skill_bytes(self, name: str, relative_path: str, data: bytes) -> None:
        """Write raw bytes to a support file path."""
        import tempfile

        normalized_name = self.validate_skill_name(name)
        self.ensure_custom_skill_is_editable(normalized_name)
        target = self.ensure_safe_support_path(normalized_name, relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("wb", delete=False, dir=str(target.parent)) as tmp_file:
            tmp_file.write(data)
            tmp_path = Path(tmp_file.name)
        tmp_path.replace(target)

    def delete_custom_skill_file(self, name: str, relative_path: str) -> str:
        """Delete a support file under custom/<name>/ and return its previous content."""
        normalized_name = self.validate_skill_name(name)
        self.ensure_custom_skill_is_editable(normalized_name)
        normalized_path = relative_path.replace("\\", "/").strip("/")
        if normalized_path == SKILL_MD_FILE:
            raise ValueError("SKILL.md cannot be deleted.")
        # Deletion is how existing nested copies get cleaned up, so it goes
        # through the delete-only resolver instead of the write allow-list.
        target = self.ensure_deletable_support_path(normalized_name, normalized_path)
        if not target.is_file():
            raise FileNotFoundError(
                f"File '{normalized_path}' not found for skill '{normalized_name}'.",
            )
        prev_content = target.read_text(encoding="utf-8")
        target.unlink()
        return prev_content
