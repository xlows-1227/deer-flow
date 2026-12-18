from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from deerflow.connectors.errors import ConnectorAuthorizationError
from deerflow.connectors.schemas import (
    AuthorizationDecision,
    ConnectorGrant,
    ConnectorRuntimeContext,
    DatabasePolicy,
    capability_matches,
)


def _intersect_optional(left: list[str] | None, right: list[str] | None) -> list[str] | None:
    if left is None:
        return list(right) if right is not None else None
    if right is None:
        return list(left)
    return sorted(set(left) & set(right))


def _union(left: list[str] | None, right: list[str] | None) -> list[str]:
    return sorted(set(left or []) | set(right or []))


def merge_connector_policies(*policies: dict[str, Any] | None) -> dict[str, Any]:
    """Merge generic connector policies from broad to narrow.

    This keeps the platform layer connector-type neutral. Database policies get
    an additional typed wrapper through ``merge_database_policies``.
    """
    effective: dict[str, Any] = {}
    for policy in policies:
        if not policy:
            continue
        for key, value in policy.items():
            if value is None:
                continue
            current = effective.get(key)
            if key.startswith("allowed_") and isinstance(value, list):
                effective[key] = _intersect_optional(current if isinstance(current, list) else None, value)
            elif key.startswith("blocked_") and isinstance(value, list):
                effective[key] = _union(current if isinstance(current, list) else [], value)
            elif key.startswith("max_") and isinstance(value, int):
                effective[key] = min(current, value) if isinstance(current, int) else value
            elif key.endswith("_timeout_ms") and isinstance(value, int):
                effective[key] = min(current, value) if isinstance(current, int) else value
            elif key.startswith("allow_") and isinstance(value, bool):
                effective[key] = bool(current) and value if isinstance(current, bool) else value
            elif key.endswith("_enabled") and isinstance(value, bool):
                effective[key] = bool(current) and value if isinstance(current, bool) else value
            elif key in ("require_read_only_account", "require_limit") and isinstance(value, bool):
                # Sticky: both switches only ever tighten. Enabling them at any
                # layer cannot be turned off by a narrower grant override, so a
                # grant cannot re-open the row bound or the account gate. Since
                # the base DatabasePolicy defaults both to a value that is safe
                # (require_limit=True), the merged result is the safest posture
                # of every layer.
                effective[key] = bool(current) or value if isinstance(current, bool) else value
            elif key == "mode":
                # Preserve the more restrictive read-only posture if any layer
                # selected it. Future non-database connectors can use their own
                # mode values without being coerced into DatabasePolicy.
                effective[key] = "read_only" if current == "read_only" or value == "read_only" else value
            else:
                effective[key] = value
    return effective


def merge_database_policies(*policies: dict[str, Any] | DatabasePolicy | None) -> DatabasePolicy:
    raw_policies = [raw.model_dump() if isinstance(raw, DatabasePolicy) else raw for raw in policies]
    merged = merge_connector_policies(DatabasePolicy().model_dump(), *raw_policies)
    merged["mode"] = "read_only"
    merged["allow_write"] = False
    merged["allow_ddl"] = False
    return DatabasePolicy.model_validate(merged)


def _grant_matches(grant: ConnectorGrant, context: ConnectorRuntimeContext, capability: str) -> bool:
    # Legacy capability names (e.g. ``database.table.sample``) are canonicalized
    # on both sides so older grants keep authorizing their replacement.
    if not capability_matches(capability, grant.capabilities):
        return False
    if grant.expires_at is not None and grant.expires_at <= datetime.now(UTC):
        return False
    subject_value = {
        "user": context.user_id,
        "thread": context.thread_id,
        "agent": context.agent_id,
        "skill": context.skill_name,
    }.get(grant.subject_type)
    return subject_value is not None and str(subject_value) == grant.subject_id


def authorize_connector_action(
    *,
    connector_id: str | None = None,
    connector_policy: dict[str, Any],
    grants: list[ConnectorGrant],
    context: ConnectorRuntimeContext,
    capability: str,
    system_policy: dict[str, Any] | None = None,
    type_policy: dict[str, Any] | None = None,
    runtime_policy: dict[str, Any] | None = None,
    owner_id: str | None = None,
    allow_owner_bypass: bool = True,
) -> AuthorizationDecision:
    if context.connector_capabilities is not None:
        allowed = context.connector_capabilities.get(connector_id or "", [])
        # Release snapshots written before a capability was retired still grant
        # its replacement; canonicalization keeps the old Release working.
        if not capability_matches(capability, allowed):
            raise ConnectorAuthorizationError(
                f"未授权：当前发布版本未授予连接器 {connector_id} 的能力 {capability}。"
                "请在 Studio 为该 Agent 勾选此能力并重新发布后再使用。",
                recoverable=True,
            )
        # The Release/draft capability map is trusted, server-side authority
        # ("exact connector/capability pairs"). It already narrows the call, so
        # it is authoritative and does not additionally require a grant row.
        return AuthorizationDecision(
            allow=True,
            effective_policy=merge_connector_policies(system_policy, type_policy, connector_policy, runtime_policy),
            reason="release capability map matched",
        )

    if allow_owner_bypass and owner_id and context.user_id == owner_id:
        return AuthorizationDecision(
            allow=True,
            effective_policy=merge_connector_policies(system_policy, type_policy, connector_policy, runtime_policy),
            reason="connector owner matched",
        )

    matching_grants = [grant for grant in grants if _grant_matches(grant, context, capability)]
    if not matching_grants:
        raise ConnectorAuthorizationError(
            f"未授权：当前上下文缺少连接器 {connector_id or ''} 的能力 {capability}。"
            "请让连接器所有者为当前用户 / Skill / Agent 添加包含该能力的授权。",
            recoverable=True,
        )

    if len(matching_grants) == 1:
        grant = matching_grants[0]
        return AuthorizationDecision(
            allow=True,
            effective_policy=merge_connector_policies(system_policy, type_policy, connector_policy, grant.policy_override, runtime_policy),
            reason=f"{grant.subject_type} grant matched",
            matched_grant_id=grant.id,
        )

    # Merge policy overrides from all matching grants so the most restrictive composite applies.
    merged_override: dict[str, Any] = {}
    for grant in matching_grants:
        merged_override = merge_connector_policies(merged_override, grant.policy_override)
    return AuthorizationDecision(
        allow=True,
        effective_policy=merge_connector_policies(system_policy, type_policy, connector_policy, merged_override, runtime_policy),
        reason=f"multiple grants matched ({len(matching_grants)})",
        matched_grant_id=matching_grants[0].id,
    )
