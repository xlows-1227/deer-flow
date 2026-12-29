"""Runtime skill grants for custom skills shared between users.

The Gateway resolves which custom skills the caller may use (their own skills
plus ``skill_shares`` grants) and hands that snapshot to the run through the
server-only ``config['context']['skill_grants']`` channel.  The harness must
never re-derive sharing authority from the filesystem — it only materialises
the granted ``SKILL.md`` definitions from their canonical owner directory so
prompts and per-skill tool policies can see them.

Semantics (see ``docs/design/2026-06-15-skill-sharing-permissions-design.md``, 修订版 v2 一节):

* A grant only adds *visibility + authorization* for the recipient.  The
  skill's global ``enabled`` toggle still applies to the owner **and** every
  recipient: when the owner disables the skill (or revokes the share), the
  recipient loses access on their next run.
* Grants carry the owner id recorded in ``skill_shares``; a stale grant whose
  on-disk skill now belongs to a different user is ignored.
* Nothing here is cached across runs: enable state is re-read from the
  extensions config on every materialisation so toggles take effect
  immediately.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from deerflow.skills.parser import parse_skill_file
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.storage.local_skill_storage import read_custom_skill_owner
from deerflow.skills.types import SKILL_MD_FILE, Skill, SkillCategory

logger = logging.getLogger(__name__)

RUNTIME_SKILL_GRANTS_KEY = "skill_grants"


@dataclass(frozen=True)
class SkillGrant:
    """A single ``owner → recipient`` share grant for one custom skill."""

    skill_name: str
    owner_user_id: str | None = None

    def to_context_payload(self) -> dict[str, str]:
        """Serialise the grant for the server-only runtime context channel."""
        payload = {"skill_name": self.skill_name}
        if self.owner_user_id:
            payload["owner_user_id"] = self.owner_user_id
        return payload


def parse_skill_grants(raw: Any) -> tuple[SkillGrant, ...]:
    """Normalise a runtime ``skill_grants`` value into deduplicated grants.

    Anything that is not a list of mappings with a non-empty ``skill_name`` is
    dropped: client-controlled payloads can never reach this channel (the
    Gateway strips them), so malformed entries only appear through
    misconfiguration and must not break prompt building.
    """
    if isinstance(raw, Mapping):
        raw = raw.get("grants", [])
    if raw is None or isinstance(raw, (str, bytes)) or not isinstance(raw, Iterable):
        return ()

    grants: list[SkillGrant] = []
    seen: set[str] = set()
    for entry in raw:
        grant: SkillGrant | None = None
        if isinstance(entry, SkillGrant):
            grant = entry
        elif isinstance(entry, Mapping):
            name = entry.get("skill_name") or entry.get("name")
            if isinstance(name, str) and name.strip():
                owner = entry.get("owner_user_id") or entry.get("owner_id")
                grant = SkillGrant(
                    skill_name=name.strip(),
                    owner_user_id=str(owner).strip() if owner else None,
                )
        if grant is None or grant.skill_name in seen:
            continue
        seen.add(grant.skill_name)
        grants.append(grant)
    return tuple(grants)


def skill_grants_signature(grants: Any) -> tuple[tuple[str, str], ...]:
    """Return a hashable, order-independent signature for prompt caches."""
    return tuple(sorted((grant.skill_name, grant.owner_user_id or "") for grant in parse_skill_grants(grants)))


def resolve_granted_skills(grants: Any, *, app_config: Any | None = None) -> list[Skill]:
    """Materialise granted custom skills from their owner directories.

    ``enabled`` mirrors the live global toggle (read from the extensions
    config, never cached) so owners can revoke access by disabling the skill.
    Missing files, invalid frontmatter or an owner mismatch are skipped
    (logged) instead of raising — a broken grant must not break every run of
    the recipient.
    """
    parsed = parse_skill_grants(grants)
    if not parsed:
        return []

    storage = get_or_new_skill_storage(app_config=app_config) if app_config is not None else get_or_new_skill_storage()
    resolved: list[Skill] = []
    for grant in parsed:
        try:
            skill_dir = storage.get_custom_skill_dir(grant.skill_name)
        except ValueError:
            logger.warning("Ignoring skill grant with invalid name: %r", grant.skill_name)
            continue
        skill_md = skill_dir / SKILL_MD_FILE
        if not skill_md.exists():
            logger.info("Ignoring skill grant for missing SKILL.md: %s", grant.skill_name)
            continue
        if not grant.owner_user_id:
            # Without an owner id the grant cannot be checked against the on-disk
            # ownership metadata, so it proves nothing: the directory may belong
            # to a different user (or be a legacy unowned one). The Gateway drops
            # such rows before handing grants to a run; this is the backstop.
            logger.warning("Ignoring skill grant without an owner id: %s", grant.skill_name)
            continue
        on_disk_owner = read_custom_skill_owner(skill_dir)
        # A missing or unreadable owner file means the directory is not provably
        # owned by the grant owner, so the grant grants nothing. The
        # owner-isolated storage treats the same directory as inaccessible, and
        # the grant path must not be more permissive.
        if not on_disk_owner:
            logger.warning(
                "Ignoring skill grant for %s: no readable on-disk owner metadata",
                grant.skill_name,
            )
            continue
        if on_disk_owner.lower() != grant.owner_user_id.lower():
            logger.warning(
                "Ignoring skill grant for %s: on-disk owner %s no longer matches grant owner %s",
                grant.skill_name,
                on_disk_owner,
                grant.owner_user_id,
            )
            continue
        skill = parse_skill_file(
            skill_md,
            SkillCategory.CUSTOM,
            owner_user_id=grant.owner_user_id,
        )
        if skill is None:
            logger.warning("Ignoring skill grant for unparsable skill: %s", grant.skill_name)
            continue
        skill.enabled = _is_globally_enabled(skill.name)
        resolved.append(skill)
    return resolved


def _is_globally_enabled(skill_name: str) -> bool:
    """Read the live enable state for a custom skill (mirrors ``load_skills``).

    A *missing* extensions config means "no overrides", which is the documented
    default (custom skills are enabled); a *corrupt* one must not silently keep
    every grant alive, so it is treated as ``disabled`` and reported.
    """
    from deerflow.config.extensions_config import ExtensionsConfig

    try:
        config = ExtensionsConfig.from_file()
    except ValueError:
        # ``from_file`` raises ValueError for invalid JSON — a damaged config
        # cannot be trusted to grant anything.
        logger.error(
            "Extensions config is corrupt; treating shared skill %s as disabled until it is fixed",
            skill_name,
            exc_info=True,
        )
        return False
    except Exception:  # noqa: BLE001 - unreadable config must fail closed too
        logger.warning(
            "Failed to read enable state for shared skill %s; treating it as disabled",
            skill_name,
            exc_info=True,
        )
        return False
    return bool(config.is_skill_enabled(skill_name, SkillCategory.CUSTOM))


__all__ = [
    "RUNTIME_SKILL_GRANTS_KEY",
    "SkillGrant",
    "parse_skill_grants",
    "resolve_granted_skills",
    "skill_grants_signature",
]
