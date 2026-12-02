"""Background rescan for skills whose security status is ``unscanned``.

The loop lives in ``app.gateway.skill_security_scheduler``; this module holds
the per-skill logic so it can be unit tested without a running app.

Design notes:

* Only ``unscanned`` skills are selected.  ``passed`` / ``failed`` are stable
  until the content changes (which the editor endpoints reset to
  ``unscanned``).
* One process-wide in-flight set plus a per-directory lock prevents the same
  skill from being scanned twice concurrently (scheduler tick overlap, or a
  manual trigger racing the loop).
* The skill owner's newest enabled custom model is preferred; when it is
  missing or broken the configured system scan model is used.  The model that
  actually ran is persisted in the security report.
* Every background attempt increments ``scan_attempts``; once a skill reaches
  ``max_attempts`` it leaves the queue instead of retrying forever.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TypedDict
from weakref import WeakValueDictionary

from deerflow.config.app_config import AppConfig, get_app_config
from deerflow.skills.installer import SkillSecurityScanError, _screen_skill_archive_contents
from deerflow.skills.security_report import (
    REASON_CODE_RULE_BLOCK,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_UNSCANNED,
    compute_content_hash,
    read_security_report,
    read_security_status,
    record_scan_result,
)
from deerflow.skills.security_scanner import resolve_creator_scan_model
from deerflow.skills.storage.local_skill_storage import read_custom_skill_owner

logger = logging.getLogger(__name__)

DEFAULT_MAX_SCAN_ATTEMPTS = 6
# Terminal reason written once a skill burns its background rescan budget.  The
# status stays ``unscanned`` (visibility semantics unchanged) but the reason no
# longer suggests that another attempt is queued.
RESCAN_BUDGET_EXHAUSTED_REASON = "rescan budget exhausted; manual rescan required"


class RescanResult(TypedDict):
    """Shape returned by :func:`rescan_skill_dir`.

    ``status`` is ``None`` only for the "already in flight" short-circuit;
    otherwise it is one of the persisted security statuses.
    """

    scanned: bool
    status: str | None
    reason: str | None
    changed: bool


_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_inflight: set[str] = set()


def _key(skill_dir: Path) -> str:
    try:
        return str(skill_dir.resolve())
    except OSError:
        return str(skill_dir)


def _lock_for(key: str) -> asyncio.Lock:
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


async def _owner_scan_target(
    skill_dir: Path,
    base_config: AppConfig | None,
) -> tuple[AppConfig | None, str | None, bool]:
    """Return ``(config, model_name, allow_system_fallback)`` for one skill."""
    from deerflow.runtime.user_context import DEFAULT_USER_ID

    owner_id = read_custom_skill_owner(skill_dir)
    if not owner_id or owner_id == DEFAULT_USER_ID:
        return None, None, False
    try:
        from deerflow.config.effective_config import load_user_model_configs, merge_model_configs

        if base_config is None:
            base_config = get_app_config()
        owner_config = merge_model_configs(base_config, await load_user_model_configs(owner_id))
    except Exception:  # noqa: BLE001 - model discovery must never break the rescan loop
        logger.warning("Unable to load custom models for rescan owner %s; using the system model", owner_id, exc_info=True)
        return None, None, False
    model_name, _source, allow_system_fallback = await resolve_creator_scan_model(owner_id, owner_config)
    return owner_config, model_name, allow_system_fallback


async def rescan_skill_dir(
    skill_dir: Path,
    *,
    app_config: AppConfig | None = None,
    model_name: str | None = None,
    allow_system_fallback: bool = False,
    max_attempts: int = DEFAULT_MAX_SCAN_ATTEMPTS,
) -> RescanResult:
    """Rescan one skill if it is still ``unscanned``.

    ``max_attempts`` is the per-skill background budget.  When this attempt
    reaches it, the persisted reason becomes a terminal
    :data:`RESCAN_BUDGET_EXHAUSTED_REASON` (the status stays ``unscanned``).

    Returns ``{"scanned", "status", "reason", "changed"}``; ``status`` is
    ``None`` when another scan for the same directory is already in flight.
    """
    key = _key(skill_dir)
    if key in _inflight:
        return {"scanned": False, "status": None, "reason": "already in flight", "changed": False}

    _inflight.add(key)
    try:
        async with _lock_for(key):
            current = read_security_status(skill_dir)
            if current["status"] != STATUS_UNSCANNED:
                return {"scanned": False, "status": current["status"], "reason": None, "changed": False}

            hash_before = compute_content_hash(skill_dir)
            previous_report = read_security_report(skill_dir) or {}
            attempts = int(previous_report.get("scan_attempts") or 0) + 1
            try:
                outcome = await _screen_skill_archive_contents(
                    skill_dir,
                    skill_dir.name,
                    model_name=model_name,
                    app_config=app_config,
                    allow_system_fallback=allow_system_fallback,
                )
                status, reason, warnings = outcome.status, outcome.reason, outcome.warnings
                reason_code = outcome.reason_code
                scan_model = outcome.scan_model
                scan_model_source = outcome.scan_model_source
            except SkillSecurityScanError as e:
                status = STATUS_FAILED
                reason = str(e.reason)
                warnings = []
                reason_code = e.reason_code or REASON_CODE_RULE_BLOCK
                scan_model = None
                scan_model_source = None

            hash_after = compute_content_hash(skill_dir)
            if hash_after != hash_before:
                # The skill was edited while the scan was running.  Discard this
                # result so a stale verdict is never pinned to newer content.
                status = STATUS_UNSCANNED
                reason = "content changed during rescan; will retry"
                warnings = []
                reason_code = None
                attempts = 0

            if status == STATUS_UNSCANNED and attempts >= max_attempts:
                # This attempt consumed the last slot; the skill is no longer a
                # queue candidate, so expose a terminal reason instead of the
                # misleading "pending background rescan".
                reason = RESCAN_BUDGET_EXHAUSTED_REASON

            record_scan_result(
                skill_dir,
                status=status,
                reason=reason,
                warnings=warnings,
                content_hash=hash_after,
                reason_code=reason_code,
                scan_model=scan_model,
                scan_model_source=scan_model_source,
                scan_attempts=attempts,
            )
            logger.info(
                "Skill security rescan: skill=%s status=%s reason_code=%s changed=%s model=%s source=%s attempts=%d reason=%s",
                skill_dir.name,
                status,
                reason_code,
                status != current["status"],
                scan_model,
                scan_model_source,
                attempts,
                reason,
            )
            # ``unscanned`` means the model was still unavailable; it stays in
            # the queue until the attempt budget is exhausted.
            return {
                "scanned": status != STATUS_UNSCANNED,
                "status": status,
                "reason": reason,
                "changed": status != current["status"],
            }
    finally:
        _inflight.discard(key)


def list_unscanned_skill_dirs(skills_root: Path, *, max_attempts: int = DEFAULT_MAX_SCAN_ATTEMPTS) -> list[Path]:
    custom_dir = skills_root / "custom"
    if not custom_dir.is_dir():
        return []
    candidates: list[Path] = []
    for child in sorted(custom_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        if not (child / "SKILL.md").is_file():
            continue
        if read_security_status(child)["status"] != STATUS_UNSCANNED:
            continue
        report = read_security_report(child) or {}
        if int(report.get("scan_attempts") or 0) >= max_attempts:
            continue
        candidates.append(child)
    return candidates


async def _refresh_prompt_cache_after_status_change() -> None:
    """Rebuild the cached skills prompt section after a background verdict flip.

    The prompt cache key only covers skill content, so a status change
    (``unscanned`` -> ``passed``/``failed``) would otherwise stay invisible to
    the model until an unrelated skill edit clears the cache.
    """
    from deerflow.agents.lead_agent.prompt import refresh_skills_system_prompt_cache_async

    try:
        await refresh_skills_system_prompt_cache_async()
    except Exception:
        logger.exception("Failed to refresh the skills system prompt cache after a rescan")


def _empty_summary(*, candidates: int = 0) -> dict[str, int]:
    return {"candidates": candidates, "processed": 0, "passed": 0, "failed": 0, "unscanned": 0, "changed": 0}


async def rescan_unscanned_skills(
    skills_root: Path,
    *,
    batch_size: int = 5,
    concurrency: int = 1,
    app_config: AppConfig | None = None,
    max_attempts: int = DEFAULT_MAX_SCAN_ATTEMPTS,
) -> dict:
    """Rescan at most ``batch_size`` unscanned skills per call.

    Batch + concurrency bounds keep a large backlog of legacy skills from
    saturating the model provider in one tick.  Skills that already burned
    ``max_attempts`` background scans are no longer selected.
    """
    base_config = app_config
    candidates = list_unscanned_skill_dirs(skills_root, max_attempts=max_attempts)
    batch = candidates[: max(1, batch_size)]
    if not batch:
        return _empty_summary()

    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def _one(skill_dir: Path) -> RescanResult:
        async with semaphore:
            scan_config, model_name, allow_system_fallback = await _owner_scan_target(skill_dir, base_config)
            return await rescan_skill_dir(
                skill_dir,
                app_config=scan_config,
                model_name=model_name,
                allow_system_fallback=allow_system_fallback,
                max_attempts=max_attempts,
            )

    results = await asyncio.gather(*(_one(skill_dir) for skill_dir in batch), return_exceptions=True)
    summary = _empty_summary(candidates=len(candidates))
    for result in results:
        if isinstance(result, BaseException):
            logger.warning("Background skill rescan failed: %s", result)
            summary["unscanned"] += 1
            continue
        summary["processed"] += 1
        status = result.get("status")
        if status == STATUS_PASSED:
            summary["passed"] += 1
        elif status == STATUS_FAILED:
            summary["failed"] += 1
        else:
            summary["unscanned"] += 1
        if result.get("changed"):
            summary["changed"] += 1

    if summary["changed"]:
        await _refresh_prompt_cache_after_status_change()

    return summary
