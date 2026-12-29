"""Single source of truth for "which skills may this user use".

Both the Skills REST layer and the run-start path must agree on three things:

1. **What exists in the caller's catalog** — their own custom skills, public
   skills, plus custom skills shared *to* them through ``skill_shares``
   (:func:`load_shared_skill_grants` / :func:`materialize_shared_skills`).
2. **What a Run may force** — :func:`ensure_run_skill_available` rejects an
   unusable ``skill_name`` with an actionable 422 before a Run row is created.
3. **What a share recipient may mutate** — shared custom skills are read-only,
   so write endpoints answer 403 ``skill_not_owned`` instead of a misleading
   404 (:func:`is_shared_with_caller`).

Keeping these rules here (instead of re-deriving them in each router, the
run-start service, the External API and the scheduler) is what prevents the
list view and the runtime view from drifting apart.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from contextlib import nullcontext
from typing import Any

from fastapi import HTTPException

from deerflow.skills.grants import SkillGrant, resolve_granted_skills
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.storage.local_skill_storage import read_custom_skill_owner
from deerflow.skills.types import SKILL_MD_FILE, Skill

logger = logging.getLogger(__name__)
SKILL_NOT_ENABLED = "skill_not_enabled"
SKILL_NOT_OWNED = "skill_not_owned"
SKILL_NOT_FOUND = "skill_not_found"

_SKILL_ERROR_MESSAGES = {
    SKILL_NOT_ENABLED: "技能 '{name}' 已被停用。请在「技能」页面启用该技能后再试。",
    SKILL_NOT_OWNED: "技能 '{name}' 属于其他用户且尚未共享给你。请联系该技能的所有者将其共享给你，或改用你自己可用的技能。",
    SKILL_NOT_FOUND: "技能 '{name}' 不存在。请检查技能名称是否正确，或在「技能」页面创建/安装后再试。",
}


def skill_access_error(code: str, skill_name: str) -> HTTPException:
    """Build the 422 payload used by every "forced skill unusable" rejection."""
    message = _SKILL_ERROR_MESSAGES[code].format(name=skill_name)
    return HTTPException(
        status_code=422,
        detail={"code": code, "message": message, "skill_name": skill_name},
    )


def skill_not_owned_error(skill_name: str) -> HTTPException:
    """Build the 403 payload returned for writes against a shared-only skill."""
    return HTTPException(
        status_code=403,
        detail={
            "code": SKILL_NOT_OWNED,
            "message": f"技能 '{skill_name}' 是共享给你的只读技能，只有技能所有者可以修改。",
            "skill_name": skill_name,
        },
    )


async def _active_owner_ids(owner_user_ids: Iterable[str]) -> set[str] | None:
    """Return the *casefolded* ids of ``owner_user_ids`` that are active accounts.

    ``None`` means "this deployment has no auth subsystem at all" (memory/CLI
    mode, unit tests): there is no user directory to verify against, so the
    grant is trusted.  Every genuinely unverifiable lookup fails closed instead
    — a repository error or a missing/deleted owner row drops that owner's
    shares for this run with an explicit warning, because silently widening
    access is worse than temporarily hiding a shared skill.
    """
    # Query with the *original* ids: lower-casing before the lookup made
    # mixed-case ids silently lose their shares even though the row exists.
    raw_ids = list(dict.fromkeys(str(uid) for uid in owner_user_ids if uid))
    if not raw_ids:
        return set()
    from deerflow.persistence.engine import get_session_factory

    if get_session_factory() is None:
        # Explicit state check (not an exception): no persistence engine means
        # no user directory, i.e. a memory/CLI deployment with no authenticated
        # caller to protect. Only there is an unverifiable grant trusted.
        logger.warning(
            "Skill access: no persistence engine (memory/CLI deployment); shared skills for %d owner id(s) stay visible",
            len(raw_ids),
        )
        return None
    try:
        from app.gateway.deps import get_local_provider

        repository = get_local_provider().repository
    except Exception:  # noqa: BLE001 - an engine without a provider must not widen access
        logger.warning("Skill access: user repository unavailable; hiding shared skills", exc_info=True)
        return set()

    active: set[str] = set()
    unresolved: list[str] = []
    for user_id in raw_ids:
        try:
            user = await repository.get_user_by_id(user_id)
        except Exception:  # noqa: BLE001 - an unverifiable owner must not keep access alive
            logger.warning(
                "Skill access: failed to resolve skill owner %s; that owner's shared skills are hidden",
                user_id,
                exc_info=True,
            )
            continue
        if user is None or getattr(user, "deleted", False):
            unresolved.append(user_id)
            continue
        active.add(user_id.casefold())
    if unresolved:
        logger.warning(
            "Skill access: %d/%d skill owner account(s) missing or deleted; their shared skills are hidden: %s",
            len(unresolved),
            len(raw_ids),
            ", ".join(unresolved),
        )
    return active


async def _verified_shared_rows(
    *,
    config: Any,
    rows: list[Any],
) -> list[Any]:
    """Return the share rows that still grant access, verified server-side.

    A share row is only authority while every one of these holds:

    * the owner account still exists and is not deleted;
    * the skill still exists on disk;
    * the on-disk owner still matches the recorded grant owner.

    Dropping any of them makes the row stale, and a stale row must not keep
    granting read access to whoever it names.
    """
    if not rows:
        return []

    active_owners = await _active_owner_ids({row.owner_user_id for row in rows if getattr(row, "owner_user_id", None)})

    storage = get_or_new_skill_storage(app_config=config)
    verified: list[Any] = []
    seen: set[str] = set()
    for row in rows:
        skill_name = getattr(row, "skill_name", None)
        if not skill_name or skill_name in seen:
            continue
        owner_user_id = getattr(row, "owner_user_id", None)
        if not owner_user_id:
            # A row without an owner id cannot be checked against the on-disk
            # ownership metadata, so it proves nothing and grants nothing.
            logger.warning(
                "Skill access: ignoring share for %s: row has no owner_user_id",
                skill_name,
            )
            continue
        if active_owners is not None and owner_user_id.casefold() not in active_owners:
            continue
        try:
            skill_dir = storage.get_custom_skill_dir(skill_name)
        except ValueError:
            continue
        if not (skill_dir / SKILL_MD_FILE).exists():
            # DB drift: the grant references a skill that no longer exists.
            continue
        # The share row is only authority while the directory still belongs to
        # the recorded owner.  After an ownership transfer (or a hand-edited
        # ``.owners/*.json``) the row grants nothing, otherwise a stale grant
        # would expose the new owner's skill to the old recipient.
        on_disk_owner = read_custom_skill_owner(skill_dir)
        # A missing or unreadable owner file means the directory is not provably
        # owned by the recorded owner, so the row grants nothing.
        if not on_disk_owner:
            logger.warning(
                "Skill access: ignoring share for %s: no readable on-disk owner metadata",
                skill_name,
            )
            continue
        if on_disk_owner.casefold() != owner_user_id.casefold():
            logger.warning(
                "Skill access: ignoring share for %s: on-disk owner %s no longer matches grant owner %s",
                skill_name,
                on_disk_owner,
                owner_user_id,
            )
            continue
        seen.add(skill_name)
        verified.append(row)
    return verified


async def load_shared_skill_grants(
    *,
    config: Any,
    user_id: str | None,
    share_repo: Any | None,
) -> list[SkillGrant]:
    """Return the custom skills shared with ``user_id`` that still exist on disk.

    Grants are keyed by skill name: the on-disk namespace is de-duplicated, so
    two owners cannot both expose the same name.
    """
    if not user_id or share_repo is None:
        return []
    rows = await share_repo.list_shares_for_shared_user(str(user_id))
    # A row without an owner id cannot be verified on disk, so it is dropped
    # here instead of being turned into an unverifiable grant.
    rows = [
        row
        for row in rows
        if getattr(row, "skill_name", None) and getattr(row, "owner_user_id", None)
    ]
    if not rows:
        return []

    verified = await _verified_shared_rows(config=config, rows=rows)
    return [
        SkillGrant(skill_name=row.skill_name, owner_user_id=getattr(row, "owner_user_id", None))
        for row in sorted(verified, key=lambda item: item.skill_name)
    ]


def materialize_shared_skills(
    grants: Iterable[SkillGrant],
    *,
    config: Any,
    existing_names: set[str] | None = None,
) -> list[Skill]:
    """Materialise grants into ``Skill`` objects the caller does not already have."""
    known = existing_names or set()
    return [skill for skill in resolve_granted_skills(list(grants), app_config=config) if skill.name not in known]


def usable_skill_names(
    *,
    config: Any,
    grants: Iterable[SkillGrant] = (),
    user_id: str | None = None,
) -> set[str]:
    """Return every skill name the caller may use right now.

    Sharing only adds authorization: a granted skill that the owner disabled
    globally is *not* usable by the recipient either.

    ``user_id`` must be the same subject the grants were loaded for.  The
    owner-isolated storage resolves "my own skills" from an ambient
    contextvar, so evaluating the two halves under different subjects would
    authorize a skill the caller cannot actually use (P1-1).
    """
    from deerflow.runtime.user_context import runtime_user_scope

    scope = runtime_user_scope(str(user_id)) if user_id else nullcontext()
    with scope:
        storage = get_or_new_skill_storage(app_config=config)
        names = {skill.name for skill in storage.load_skills(enabled_only=True)}
        names.update(skill.name for skill in resolve_granted_skills(list(grants), app_config=config) if skill.enabled)
    return names


def _classify_unusable_skill(
    *,
    config: Any,
    skill_name: str,
    user_id: str | None,
    granted_names: set[str],
) -> str:
    """Explain *why* ``skill_name`` is not usable (drives the 422 code).

    Existence of *someone else's* skill is never disclosed: a skill the caller
    neither owns nor has shared with them answers ``skill_not_found``, exactly
    like a name that does not exist at all.  Only a skill that is verifiably
    in the caller's own catalog (granted-but-disabled, own-but-disabled,
    legacy-unowned) reports ``skill_not_enabled``.
    """
    if skill_name in granted_names:
        # It *is* shared with the caller, but the owner switched it off.
        return SKILL_NOT_ENABLED
    storage = get_or_new_skill_storage(app_config=config)
    try:
        skill_dir = storage.get_custom_skill_dir(skill_name)
    except ValueError:
        return SKILL_NOT_FOUND
    if not (skill_dir / SKILL_MD_FILE).exists():
        try:
            if storage.public_skill_exists(skill_name):
                return SKILL_NOT_ENABLED
        except ValueError:
            return SKILL_NOT_FOUND
        return SKILL_NOT_FOUND

    try:
        on_disk_owner = read_custom_skill_owner(skill_dir)
    except Exception:  # noqa: BLE001 - owner metadata is best effort here
        logger.warning("Failed to read owner metadata for skill %s", skill_name, exc_info=True)
        on_disk_owner = None
    if on_disk_owner is None:
        # Legacy custom skill without ownership metadata: only the default
        # migration/CLI account can reach it, and its own catalog entry is the
        # one that just failed, so "disabled" is the accurate reason.
        return SKILL_NOT_ENABLED
    caller = (user_id or "").strip()
    if not on_disk_owner or (caller and on_disk_owner.casefold() == caller.casefold()):
        return SKILL_NOT_ENABLED
    return SKILL_NOT_FOUND


async def ensure_run_skill_available(
    *,
    skill_name: str | None,
    config: Any,
    user_id: str | None,
    share_repo: Any | None = None,
    grants: list[SkillGrant] | None = None,
) -> list[SkillGrant]:
    """Reject an unusable forced skill before the Run is created (A1).

    Returns the resolved grants so callers can reuse them for runtime injection
    without a second database round-trip.
    """
    resolved_grants = grants if grants is not None else await load_shared_skill_grants(config=config, user_id=user_id, share_repo=share_repo)
    name = (skill_name or "").strip()
    if not name:
        return resolved_grants
    if name in usable_skill_names(config=config, grants=resolved_grants, user_id=user_id):
        return resolved_grants
    raise skill_access_error(
        _classify_unusable_skill(
            config=config,
            skill_name=name,
            user_id=user_id,
            granted_names={grant.skill_name for grant in resolved_grants},
        ),
        name,
    )


async def is_shared_with_caller(
    *,
    skill_name: str,
    user_id: str | None,
    share_repo: Any | None,
    config: Any | None = None,
) -> bool:
    """Whether ``skill_name`` is a custom skill shared *to* ``user_id``.

    The share row alone is not enough: it must still be backed by an active
    owner, an existing skill on disk and the same on-disk owner, exactly like
    the grants handed to the runtime. Otherwise a stale row would keep
    granting read access (or a misleading 403) after the skill was transferred
    or deleted.
    """
    if not user_id or share_repo is None:
        return False
    rows = await share_repo.list_shares_for_shared_user(str(user_id))
    rows = [
        row
        for row in rows
        if getattr(row, "skill_name", None) and getattr(row, "owner_user_id", None)
    ]
    if not rows:
        return False
    target = skill_name.lower()
    candidates = [row for row in rows if str(getattr(row, "skill_name", "")).lower() == target]
    if not candidates:
        return False
    if config is None:
        # Without a config the on-disk owner checks cannot run, so there is no
        # way to prove the share is still backed by the directory: fail closed.
        logger.warning("Skill access: no config available to verify share for %s; denying", skill_name)
        return False
    verified = await _verified_shared_rows(config=config, rows=candidates)
    return bool(verified)


__all__ = [
    "SKILL_NOT_ENABLED",
    "SKILL_NOT_FOUND",
    "SKILL_NOT_OWNED",
    "ensure_run_skill_available",
    "is_shared_with_caller",
    "load_shared_skill_grants",
    "materialize_shared_skills",
    "skill_access_error",
    "skill_not_owned_error",
    "usable_skill_names",
]
