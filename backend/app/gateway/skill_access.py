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
from typing import Any

from fastapi import HTTPException

from deerflow.skills.grants import SkillGrant, resolve_granted_skills
from deerflow.skills.storage import get_or_new_skill_storage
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
    """Return the subset of ``owner_user_ids`` that are active accounts.

    ``None`` means "could not verify" (no auth provider wired, e.g. memory
    deployments or unit tests) — callers must then trust the grant instead of
    hiding every shared skill.
    """
    ids = {str(uid).lower() for uid in owner_user_ids if uid}
    if not ids:
        return set()
    try:
        from app.gateway.deps import get_local_provider

        repository = get_local_provider().repository
    except Exception:  # noqa: BLE001 - auth provider is optional for skill access
        logger.debug("Skill access: user repository unavailable; skipping owner liveness filter")
        return None

    active: set[str] = set()
    for user_id in ids:
        try:
            user = await repository.get_user_by_id(user_id)
        except Exception:  # noqa: BLE001 - never fail a run because of an id lookup
            logger.warning("Skill access: failed to resolve skill owner %s", user_id, exc_info=True)
            return None
        if user is not None and not getattr(user, "deleted", False):
            active.add(user_id)
    return active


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
    rows = [row for row in rows if getattr(row, "skill_name", None)]
    if not rows:
        return []

    active_owners = await _active_owner_ids({row.owner_user_id for row in rows if getattr(row, "owner_user_id", None)})

    storage = get_or_new_skill_storage(app_config=config)
    by_name: dict[str, SkillGrant] = {}
    for row in rows:
        if row.skill_name in by_name:
            continue
        owner_user_id = getattr(row, "owner_user_id", None)
        if active_owners is not None and owner_user_id and owner_user_id.lower() not in active_owners:
            continue
        try:
            skill_dir = storage.get_custom_skill_dir(row.skill_name)
        except ValueError:
            continue
        if not (skill_dir / SKILL_MD_FILE).exists():
            # DB drift: the grant references a skill that no longer exists.
            continue
        by_name[row.skill_name] = SkillGrant(skill_name=row.skill_name, owner_user_id=owner_user_id)
    return [by_name[name] for name in sorted(by_name)]


def materialize_shared_skills(
    grants: Iterable[SkillGrant],
    *,
    config: Any,
    existing_names: set[str] | None = None,
) -> list[Skill]:
    """Materialise grants into ``Skill`` objects the caller does not already have."""
    known = existing_names or set()
    return [skill for skill in resolve_granted_skills(list(grants), app_config=config) if skill.name not in known]


def usable_skill_names(*, config: Any, grants: Iterable[SkillGrant] = ()) -> set[str]:
    """Return every skill name the caller may use right now.

    Sharing only adds authorization: a granted skill that the owner disabled
    globally is *not* usable by the recipient either.
    """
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
    """Explain *why* ``skill_name`` is not usable (drives the 422 code)."""
    if skill_name in granted_names:
        # It *is* shared with the caller, but the owner switched it off.
        return SKILL_NOT_ENABLED
    storage = get_or_new_skill_storage(app_config=config)
    try:
        skill_dir = storage.get_custom_skill_dir(skill_name)
    except ValueError:
        return SKILL_NOT_FOUND
    if (skill_dir / SKILL_MD_FILE).exists():
        owner_user_id: str | None = None
        try:
            owner_user_id = storage.get_custom_skill_owner(skill_name)
        except Exception:  # noqa: BLE001 - owner metadata is best effort here
            logger.warning("Failed to read owner metadata for skill %s", skill_name, exc_info=True)
        if owner_user_id and user_id and owner_user_id.lower() != str(user_id).lower():
            return SKILL_NOT_OWNED
        return SKILL_NOT_ENABLED
    try:
        if storage.public_skill_exists(skill_name):
            return SKILL_NOT_ENABLED
    except ValueError:
        return SKILL_NOT_FOUND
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
    if name in usable_skill_names(config=config, grants=resolved_grants):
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


async def is_shared_with_caller(*, skill_name: str, user_id: str | None, share_repo: Any | None) -> bool:
    """Whether ``skill_name`` is a custom skill shared *to* ``user_id``."""
    if not user_id or share_repo is None:
        return False
    rows = await share_repo.list_shares_for_shared_user(str(user_id))
    target = skill_name.lower()
    return any(str(getattr(row, "skill_name", "")).lower() == target for row in rows)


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
