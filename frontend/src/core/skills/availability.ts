import type { Skill } from "./type";

/**
 * Whether a skill from `GET /api/skills` can back a forced `skill_name` run.
 *
 * Usable = the skill is in the caller's catalog AND the global `enabled` toggle
 * is not off. `undefined` counts as enabled: the field is optional at runtime
 * for older gateways, and a missing override means "enabled by default".
 *
 * Sharing only adds visibility + authorization; it never bypasses the global
 * toggle. The backend re-reads the enable state for every run
 * (`deerflow/skills/grants.py`), so once an owner disables a skill the
 * recipient loses access as well. `can_edit` therefore plays no part here.
 *
 * The list endpoint merges that same global toggle into `enabled` for shared
 * custom skills too, so no extra share-specific field is needed.
 *
 * A skill missing from the list is unusable as well (deleted, or the share was
 * revoked). This predicate is a UX convenience only — the backend still
 * validates every forced skill and answers 422, so stale values are rejected
 * there as a fallback.
 */
export function isSkillUsable(skill: Skill | null | undefined): boolean {
  if (!skill) return false;
  return skill.enabled !== false;
}
