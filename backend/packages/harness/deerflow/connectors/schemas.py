from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

CONNECTOR_LIST = "connector.list"
DATABASE_QUERY = "database.query"
DATABASE_QUERY_SYSTEM_CATALOG = "database.query.system_catalog"
DATABASE_SCHEMA_INSPECT = "database.schema.inspect"
DATABASE_EXPORT_RESULT = "database.export.result"
DATABASE_CONNECT_TEST = "database.connect.test"

# The narrow sampling capability.  Sampling a table is a
# ``SELECT * FROM schema.table LIMIT n`` with identifier checks, so it adds no
# restriction over ``database.query`` — but a grant that names *only* this
# capability must not authorize arbitrary business-data SELECTs.  It therefore
# stays a capability of its own: ``database.query`` covers it, it covers
# nothing else.
DATABASE_TABLE_SAMPLE = "database.table.sample"

ONEDATA_LIST_APIS = "onedata.list_apis"
ONEDATA_GET_PARAMS = "onedata.get_params"
ONEDATA_CALL_API = "onedata.call_api"

CONNECTOR_ACTION_GENERIC = "connector.action.generic"

# Retired capability name -> the capability that now covers it.  Backward
# compatibility layer: grants, drafts, and Release snapshots written before
# the retirement are resolved through this map instead of being rejected.
#
# ``database.table.sample`` is deliberately *not* in this map: aliasing it to
# ``database.query`` would turn a narrow sampling grant into an arbitrary
# SELECT grant.  The narrow capability is kept instead and the broad one covers
# it (see ``CAPABILITY_COVERAGE``).
LEGACY_CAPABILITY_ALIASES: dict[str, str] = {}

# A granted capability covers the requested capabilities listed here.  The
# relation is one-directional: granting the broad capability covers the narrow
# one, never the other way round.
CAPABILITY_COVERAGE: dict[str, frozenset[str]] = {
    DATABASE_QUERY: frozenset({DATABASE_TABLE_SAMPLE}),
}


def canonical_capability(name: str) -> str:
    """Map a retired capability name to the capability that replaced it."""
    return LEGACY_CAPABILITY_ALIASES.get(name, name)


def capability_covers(granted: str, requested: str) -> bool:
    """Whether a granted capability covers a requested one.

    A capability covers itself, and the broad ``database.query`` covers the
    narrow ``database.table.sample``.  A narrow grant never covers the broad
    capability.
    """
    granted_canonical = canonical_capability(granted)
    requested_canonical = canonical_capability(requested)
    if granted_canonical == requested_canonical:
        return True
    return requested_canonical in CAPABILITY_COVERAGE.get(granted_canonical, frozenset())


def capability_matches(capability: str, candidates: Iterable[str]) -> bool:
    """Return True when ``capability`` is covered by any of ``candidates``.

    ``capability`` is the requested capability and ``candidates`` are the
    granted ones.  Both sides are canonicalized, so a legacy grant naming a
    retired capability still authorizes its replacement, and the broad
    ``database.query`` grant covers the narrow sampling capability.
    """
    return any(capability_covers(candidate, capability) for candidate in candidates)


class ConnectorCapabilityDefinition(BaseModel):
    """Frontend-facing metadata for one connector capability.

    The Studio renders capability checkboxes from ``capabilities`` today; once
    it consumes ``capability_definitions`` it no longer needs a hardcoded label
    map. ``default_granted=False`` means the capability is never implied by
    ownership and must be granted explicitly.

    ``display_name`` / ``description`` / ``category_label`` are locale maps so
    the UI always has an English and a Chinese wording. The technical
    ``name`` never changes.
    """

    name: str
    display_name: dict[str, str]
    description: dict[str, str]
    category: str
    # Localized display name for the ``category`` group. Keyed by locale so the
    # frontend does not have to hardcode a category -> label map.
    category_label: dict[str, str] = Field(default_factory=dict)
    default_granted: bool = True
    risk: Literal["low", "medium", "high"] = "low"


class ConnectorTypeDefinition(BaseModel):
    type: str
    category: str
    display_name: str
    adapter: str
    auth_modes: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    capability_definitions: list[ConnectorCapabilityDefinition] = Field(default_factory=list)
    # How this engine enforces read-only execution:
    # - ``session_transaction``: SET SESSION TRANSACTION READ ONLY must succeed.
    # - ``account_privileges``: engine has no usable read-only transaction; the
    #   SQL guard is the primary control and ``require_read_only_account``
    #   defaults to ON for these engines (the account is the only guarantee).
    read_only_enforcement: Literal["session_transaction", "account_privileges"] | None = None
    config_schema: dict[str, Any] = Field(default_factory=dict)
    credential_schema: dict[str, Any] = Field(default_factory=dict)
    default_policy: dict[str, Any] = Field(default_factory=dict)

    def safe_dump(self) -> dict[str, Any]:
        data = self.model_dump()
        data.pop("adapter", None)
        return data


class ConnectorCredentialRef(BaseModel):
    provider: Literal["env", "encrypted_db", "inline"] = "env"
    ref: str | None = None
    username: str | None = None
    password: str | None = None


class DatabasePolicy(BaseModel):
    mode: Literal["read_only"] = "read_only"
    allow_write: bool = False
    allow_ddl: bool = False
    allowed_schemas: list[str] | None = None
    allowed_tables: list[str] | None = None
    blocked_tables: list[str] = Field(default_factory=list)
    max_rows: int = Field(default=10000, ge=1)
    statement_timeout_ms: int = Field(default=30000, ge=1)
    # Row bound. Sticky-OR during merge (a narrower layer cannot disable it), and
    # an explicit oversized LIMIT is shrunk to ``max_rows`` by the SQL guard.
    require_limit: bool = True
    # Stricter account gate. When true, a writable (or unparseable, or elevated)
    # database account is rejected even though the SQL guard already only allows
    # SELECT. Registry default: false for engines with a real read-only session
    # (MySQL), true for ``account_privileges`` engines (StarRocks) where the
    # account is the only database-level guarantee. The merge is sticky-OR, so
    # this can only be turned on, never off from a narrower layer.
    require_read_only_account: bool = False
    # PII masking is NOT implemented. The old ``pii_policy`` field was removed
    # instead of being kept as a switch that nothing reads.


class ConnectorInstance(BaseModel):
    id: str
    tenant_id: str | None = None
    owner_id: str | None = None
    name: str
    display_name: str | None = None
    type: str
    status: str = "active"
    config: dict[str, Any] = Field(default_factory=dict)
    credential: ConnectorCredentialRef
    default_policy: dict[str, Any] = Field(default_factory=dict)
    health: dict[str, Any] = Field(default_factory=dict)
    last_tested_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ConnectorGrant(BaseModel):
    id: str
    connector_id: str
    subject_type: Literal["user", "skill", "agent", "thread"]
    subject_id: str
    capabilities: list[str]
    policy_override: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime | None = None
    created_by: str | None = None


class ConnectorRuntimeContext(BaseModel):
    user_id: str | None = None
    tenant_id: str | None = None
    thread_id: str | None = None
    run_id: str | None = None
    agent_id: str | None = None
    skill_name: str | None = None
    connector_ids: list[str] | None = None
    # ``None`` means an ordinary owner/grant-authorized runtime. A mapping is
    # trusted Release authority and restricts calls to exact connector/capability pairs.
    connector_capabilities: dict[str, list[str]] | None = None


class AuthorizationDecision(BaseModel):
    allow: bool
    effective_policy: dict[str, Any] = Field(default_factory=dict)
    reason: str
    matched_grant_id: str | None = None


class ConnectorTestResult(BaseModel):
    status: Literal["ok", "error"]
    latency_ms: int | None = None
    message: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    # Environment-level enforcement mode, for operators: whether this connection
    # has a transaction-level read-only guarantee or relies on the SQL guard only.
    read_only_enforcement: Literal["session_transaction", "account_privileges"] | None = None
    read_only_enforced: bool | None = None
    # Best-effort account privilege report, e.g.
    # ``{"write_access": "granted" | "read_only" | "unknown", "detail": "..."}``.
    # It is advisory only and never blocks saving a connector.
    account_privileges: dict[str, Any] = Field(default_factory=dict)


class ConnectorMetadata(BaseModel):
    schemas: list[dict[str, Any]] = Field(default_factory=list)
    tables: list[dict[str, Any]] = Field(default_factory=list)
    cached_at: datetime | None = None


class QueryColumn(BaseModel):
    name: str
    type: str | None = None


class QueryResult(BaseModel):
    columns: list[QueryColumn]
    rows: list[list[Any]]
    row_count: int
    truncated: bool = False
    elapsed_ms: int | None = None


class SqlAnalysis(BaseModel):
    """Structural classification of one SQL statement.

    Produced before policy is known (and therefore before table allow/deny
    checks) so the service can decide which capabilities the statement needs.
    """

    sql: str
    tables: list[str] = Field(default_factory=list)
    business_tables: list[str] = Field(default_factory=list)
    system_catalog_tables: list[str] = Field(default_factory=list)
    # Tables in whole-server metadata schemas (``mysql``, ``performance_schema``,
    # ``sys``). They describe the server rather than the connected database, so
    # they are gated separately from the per-database catalog.
    server_metadata_tables: list[str] = Field(default_factory=list)
    has_limit: bool = False
    # ``(start, end, rows)`` source span of every numeric LIMIT literal, so an
    # explicit huge LIMIT (``LIMIT 18446744073709551615``) can be shrunk to
    # ``max_rows`` without re-rendering the statement.
    limit_spans: list[tuple[int, int, int]] = Field(default_factory=list)


class SqlSafetyResult(BaseModel):
    sql: str
    tables: list[str] = Field(default_factory=list)
    business_tables: list[str] = Field(default_factory=list)
    system_catalog_tables: list[str] = Field(default_factory=list)
    server_metadata_tables: list[str] = Field(default_factory=list)
    requires_system_catalog: bool = False
    requires_server_metadata: bool = False
    sql_hash: str
    normalized_preview: str
