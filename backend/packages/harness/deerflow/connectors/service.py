from __future__ import annotations

import importlib
import re
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from deerflow.config.app_config import AppConfig, get_app_config
from deerflow.connectors.audit import write_connector_audit
from deerflow.connectors.errors import (
    ConnectorAuthorizationError,
    ConnectorCapabilityError,
    ConnectorDisabledError,
    ConnectorError,
    ConnectorNotFoundError,
    ConnectorValidationError,
)
from deerflow.connectors.policy import authorize_connector_action, merge_connector_policies, merge_database_policies
from deerflow.connectors.registry import ConnectorRegistry, get_capability_definition, get_connector_registry
from deerflow.connectors.resources import connector_safe_summary
from deerflow.connectors.schemas import (
    CONNECTOR_ACTION_GENERIC,
    CONNECTOR_LIST,
    DATABASE_CONNECT_TEST,
    DATABASE_EXPORT_RESULT,
    DATABASE_QUERY,
    DATABASE_QUERY_SYSTEM_CATALOG,
    DATABASE_SCHEMA_INSPECT,
    DATABASE_TABLE_SAMPLE,
    ONEDATA_CALL_API,
    ONEDATA_GET_PARAMS,
    ONEDATA_LIST_APIS,
    ConnectorCredentialRef,
    ConnectorGrant,
    ConnectorInstance,
    ConnectorMetadata,
    ConnectorRuntimeContext,
    ConnectorTestResult,
    DatabasePolicy,
    QueryResult,
    capability_matches,
)
from deerflow.connectors.secrets import MultiSecretStore, SecretStore
from deerflow.connectors.sql_safety import analyze_read_only_sql, finalize_read_only_sql
from deerflow.persistence.connector import ConnectorRepository
from deerflow.persistence.engine import get_session_factory

_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Capabilities that have a dedicated service path and therefore may be invoked
# through ``call_connector_action``. Every other capability is routed to the
# adapter, but only if the connector type declares it. ``database.table.sample``
# is accepted only for legacy callers; it is no longer a catalog capability and
# is authorized as ``database.query``.
_DATABASE_ROUTES = {
    DATABASE_QUERY: "query",
    DATABASE_SCHEMA_INSPECT: "introspect",
    DATABASE_TABLE_SAMPLE: "sample",
}
# Capabilities that are internal gates, not callable actions.
_NON_CALLABLE_CAPABILITIES = frozenset(
    {
        CONNECTOR_LIST,
        DATABASE_QUERY_SYSTEM_CATALOG,
        DATABASE_EXPORT_RESULT,
        DATABASE_CONNECT_TEST,
    }
)
_ADAPTER_CAPABILITIES = frozenset(
    {
        ONEDATA_LIST_APIS,
        ONEDATA_GET_PARAMS,
        ONEDATA_CALL_API,
        CONNECTOR_ACTION_GENERIC,
    }
)


def _assert_safe_identifier(value: str) -> None:
    if not _SAFE_IDENTIFIER_RE.match(value):
        raise ConnectorValidationError(f"Invalid SQL identifier: {value}")


def _load_adapter(adapter_path: str):
    module_name, class_name = adapter_path.split(":", 1)
    module = importlib.import_module(module_name)
    cls = getattr(module, class_name)
    return cls()


def _serialize_credential_for_storage(credential: dict[str, Any] | None, *, inline_store) -> dict[str, Any] | None:
    """Normalize a credential dict before it hits the repository.

    Inline credentials are encrypted into the ``ref`` slot so the database
    never sees a plaintext password. The ``username`` field is kept on the
    credential dict (and persisted to its own column by the repository) so
    the edit form can show who this connector connects as without having to
    decrypt the secret blob. We deliberately strip ``password`` so it
    cannot leak via debug dumps.

    Callers that update an existing inline connector may legitimately omit
    ``password`` (they want to keep the stored secret). In that case the
    repository needs the existing ``ref`` to persist alongside the new
    username; we therefore accept the previous credential and merge it
    here so the final dict is always complete.
    """
    if not credential:
        return credential
    data = dict(credential)
    provider = data.get("provider") or "env"
    if provider == "inline":
        password = data.get("password")
        if password:
            payload = {"username": data.get("username") or "", "password": password}
            data["ref"] = inline_store.encrypt(payload)
            data.pop("password", None)
    else:
        # Non-inline providers (env, encrypted_db) have no username column.
        data.pop("username", None)
    return data


def _merge_credential_with_existing(
    new_credential: dict[str, Any] | None,
    existing: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Carry the stored ``ref`` (and other internal fields) when the client
    sends an incomplete update.

    The repository stores the encrypted password under ``ref`` for inline
    credentials, and the only way to keep that secret across a PATCH is for
    the service to merge the new credential with the previously persisted
    one. The edit form intentionally omits the password (the placeholder
    dots tell the user "leave empty to keep") so this merge is the common
    case rather than an edge case.
    """
    if not new_credential:
        return new_credential
    merged = dict(new_credential)
    provider = merged.get("provider") or "env"
    if provider == "inline":
        if not merged.get("ref") and existing and existing.get("provider") == "inline":
            # Carry the encrypted blob forward so the inline secret survives.
            merged["ref"] = existing.get("ref")
        # Username may also be omitted; fall back to the stored value.
        if merged.get("username") is None and existing and existing.get("provider") == "inline":
            merged["username"] = existing.get("username")
    return merged


class ConnectorService:
    def __init__(
        self,
        repository: ConnectorRepository,
        *,
        registry: ConnectorRegistry | None = None,
        secret_store: SecretStore | None = None,
        app_config: AppConfig | None = None,
    ) -> None:
        self.repository = repository
        self.registry = registry or get_connector_registry()
        # Default to a multi-provider store so env refs and inline (encrypted)
        # credentials can coexist without callers having to wire two stores.
        self.secret_store = secret_store or MultiSecretStore()
        self.app_config = app_config or get_app_config()
        self._adapters: dict[str, Any] = {}

    def _adapter_for(self, type_name: str):
        self._ensure_type_enabled(type_name)
        definition = self.registry.get(type_name)
        adapter = self._adapters.get(type_name)
        if adapter is None:
            adapter = _load_adapter(definition.adapter)
            self._adapters[type_name] = adapter
        return adapter

    def _inline_store(self):
        """Return the InlineSecretStore used to encrypt inline credentials.

        If the service was constructed with a custom store (e.g. in tests) we
        still want to encrypt through a real Fernet instance so the stored
        ref is round-trippable by the default MultiSecretStore.
        """
        from deerflow.connectors.secrets import InlineSecretStore

        return InlineSecretStore()

    def _enabled_types(self) -> set[str]:
        return set(self.app_config.connectors.enabled_types or [])

    def _ensure_type_enabled(self, type_name: str) -> None:
        self.registry.get(type_name)
        enabled = self._enabled_types()
        if enabled and type_name not in enabled:
            raise ConnectorDisabledError(f"Connector type is disabled: {type_name}", recoverable=True)

    def _system_database_policy(self) -> dict[str, Any]:
        return self.app_config.connectors.default_policy.database.model_dump()

    def _system_policy_for(self, category: str) -> dict[str, Any]:
        if category == "database":
            return self._system_database_policy()
        return {}

    def _merged_default_policy_for(self, definition, instance_policy: dict[str, Any]) -> dict[str, Any]:
        if definition.category == "database":
            # Only the explicitly configured values are stored.  Materializing
            # the model defaults here would bake the default row ceiling into
            # the instance and make a larger platform-level ``max_rows``
            # unreachable, because the merge keeps the narrowest value.
            merged = merge_connector_policies(definition.default_policy, instance_policy)
            merged["mode"] = "read_only"
            merged["allow_write"] = False
            merged["allow_ddl"] = False
            return merged
        return merge_connector_policies(definition.default_policy, instance_policy)

    def _overlaid_policy(self, existing_policy: dict[str, Any] | None, submitted_policy: dict[str, Any] | None) -> dict[str, Any]:
        """Overlay a submitted policy on top of the instance's stored policy.

        The stored policy already carries the connector type's floor, so a
        partial update must keep the fields the caller did not mention instead
        of dropping them back to the type default. Explicitly submitted values
        replace the stored ones; ``None`` means "not specified" and is ignored.
        """
        overlay = dict(existing_policy or {})
        for key, value in (submitted_policy or {}).items():
            if value is None:
                continue
            overlay[key] = value
        return overlay

    def _policy_summary_for(self, category: str, policy: dict[str, Any]) -> dict[str, Any]:
        if category == "database":
            db_policy = DatabasePolicy.model_validate(policy)
            return {
                "mode": db_policy.mode,
                "max_rows": db_policy.max_rows,
                "allowed_schemas": db_policy.allowed_schemas,
                "require_read_only_account": db_policy.require_read_only_account,
            }
        return {key: value for key, value in policy.items() if key.startswith(("allowed_", "max_")) or key in {"mode"}}

    async def create_connector(self, values: dict[str, Any], *, owner_id: str | None) -> ConnectorInstance:
        type_name = str(values["type"])
        self._ensure_type_enabled(type_name)
        validated_config = self.registry.validate_config(type_name, dict(values.get("config") or {}))
        definition = self.registry.get(type_name)
        policy = self._merged_default_policy_for(definition, values.get("default_policy") or {})
        credential = _serialize_credential_for_storage(values.get("credential"), inline_store=self._inline_store())
        created = await self.repository.create_instance(
            {
                **values,
                "owner_id": owner_id,
                "config": validated_config,
                "default_policy": policy,
                "credential": credential,
            }
        )
        return ConnectorInstance.model_validate(created)

    async def list_connector_types(self) -> list[dict[str, Any]]:
        enabled = set(self.app_config.connectors.enabled_types or [])
        return [definition.safe_dump() for definition in self.registry.list() if not enabled or definition.type in enabled]

    async def get_connector_type(self, type_name: str) -> dict[str, Any]:
        self._ensure_type_enabled(type_name)
        return self.registry.get(type_name).safe_dump()

    async def get_connector(self, connector_id: str, *, owner_id: str | None | object = ...) -> ConnectorInstance:
        row = await self.repository.get_instance(connector_id, owner_id=owner_id)
        if row is None:
            raise ConnectorNotFoundError(f"Connector not found: {connector_id}")
        return ConnectorInstance.model_validate(row)

    async def list_connectors(self, *, owner_id: str | None | object = ..., include_disabled: bool = True) -> list[ConnectorInstance]:
        return [ConnectorInstance.model_validate(item) for item in await self.repository.list_instances(owner_id=owner_id, include_disabled=include_disabled)]

    async def update_connector(self, connector_id: str, values: dict[str, Any], *, owner_id: str | None | object = ...) -> ConnectorInstance:
        existing = await self.repository.get_instance(connector_id, owner_id=owner_id)
        if existing is None:
            raise ConnectorNotFoundError(f"Connector not found: {connector_id}")
        instance = ConnectorInstance.model_validate(existing)
        if values.get("status") == "active":
            self._ensure_type_enabled(instance.type)
        if "config" in values:
            values["config"] = self.registry.validate_config(instance.type, dict(values.get("config") or {}))
        if "default_policy" in values:
            definition = self.registry.get(instance.type)
            # A partial update keeps the fields the caller did not mention:
            # the stored policy is the base, the submitted values override it.
            merged_input = self._overlaid_policy(instance.default_policy, values.get("default_policy") or {})
            values["default_policy"] = self._merged_default_policy_for(definition, merged_input)
        if "credential" in values:
            # Merge with the existing credential so a partial update (e.g.
            # "rotate only the username", or "leave the password alone")
            # keeps the encrypted ref instead of dropping it on the floor.
            existing_cred = existing.get("credential") if isinstance(existing, dict) else None
            merged = _merge_credential_with_existing(values.get("credential"), existing_cred)
            if merged is not None and not merged.get("ref"):
                raise ConnectorValidationError(
                    "Inline connector requires a password (or a previously stored secret).",
                    recoverable=True,
                )
            values["credential"] = _serialize_credential_for_storage(merged, inline_store=self._inline_store())
        row = await self.repository.update_instance(connector_id, values, owner_id=owner_id)
        if row is None:
            raise ConnectorNotFoundError(f"Connector not found: {connector_id}")
        return ConnectorInstance.model_validate(row)

    async def delete_connector(self, connector_id: str, *, owner_id: str | None | object = ...) -> bool:
        if not await self.repository.soft_delete_instance(connector_id, owner_id=owner_id):
            raise ConnectorNotFoundError(f"Connector not found: {connector_id}")
        return True

    async def create_grant(self, connector_id: str, values: dict[str, Any], *, created_by: str | None, owner_id: str | None | object = ...) -> ConnectorGrant:
        await self.get_connector(connector_id, owner_id=owner_id)
        grant = await self.repository.create_grant({"connector_id": connector_id, "created_by": created_by, **values})
        return ConnectorGrant.model_validate(grant)

    async def list_grants(self, connector_id: str, *, owner_id: str | None | object = ...) -> list[ConnectorGrant]:
        await self.get_connector(connector_id, owner_id=owner_id)
        return [ConnectorGrant.model_validate(item) for item in await self.repository.list_grants(connector_id)]

    async def update_grant(self, connector_id: str, grant_id: str, values: dict[str, Any], *, owner_id: str | None | object = ...) -> ConnectorGrant:
        await self.get_connector(connector_id, owner_id=owner_id)
        row = await self.repository.update_grant(grant_id, values, connector_id=connector_id)
        if row is None:
            raise ConnectorNotFoundError(f"Connector grant not found: {grant_id}")
        return ConnectorGrant.model_validate(row)

    async def delete_grant(self, connector_id: str, grant_id: str, *, owner_id: str | None | object = ...) -> bool:
        await self.get_connector(connector_id, owner_id=owner_id)
        if not await self.repository.delete_grant(grant_id, connector_id=connector_id):
            raise ConnectorNotFoundError(f"Connector grant not found: {grant_id}")
        return True

    async def _load_instance_and_grants(self, connector_id: str) -> tuple[ConnectorInstance, list[ConnectorGrant]]:
        instance = await self.get_connector(connector_id, owner_id=...)
        self._ensure_type_enabled(instance.type)
        if instance.status != "active":
            raise ConnectorDisabledError(f"Connector is not active: {connector_id}", recoverable=True)
        grants = [ConnectorGrant.model_validate(item) for item in await self.repository.list_grants(connector_id)]
        return instance, grants

    def _resolve_secret(self, credential: ConnectorCredentialRef, context: ConnectorRuntimeContext) -> dict[str, Any]:
        secret = self.secret_store.get_secret(credential, context)
        value = secret.value
        # Support structured secrets (JSON dict with username/password) in addition to plain URL strings.
        if value.strip().startswith(("{", "[")):
            try:
                import json

                parsed = json.loads(value)
                if isinstance(parsed, dict):
                    return parsed
            except (json.JSONDecodeError, ValueError):
                pass
        return {"value": value}

    def _transient_instance(
        self,
        *,
        type_name: str,
        config: dict[str, Any],
        credential: dict[str, Any] | ConnectorCredentialRef,
        default_policy: dict[str, Any] | None = None,
        existing: ConnectorInstance | None = None,
    ) -> ConnectorInstance:
        self._ensure_type_enabled(type_name)
        validated_config = self.registry.validate_config(type_name, dict(config or {}))
        definition = self.registry.get(type_name)
        policy = self._merged_default_policy_for(definition, default_policy or {})
        return ConnectorInstance(
            id=existing.id if existing else "conn_draft",
            tenant_id=existing.tenant_id if existing else None,
            owner_id=existing.owner_id if existing else None,
            name=existing.name if existing else "draft",
            display_name=existing.display_name if existing else None,
            type=type_name,
            status=existing.status if existing else "active",
            config=validated_config,
            credential=ConnectorCredentialRef.model_validate(credential),
            default_policy=policy,
        )

    async def test_connector_config(
        self,
        *,
        type_name: str,
        config: dict[str, Any],
        credential: dict[str, Any],
        default_policy: dict[str, Any] | None = None,
        context: ConnectorRuntimeContext,
    ) -> ConnectorTestResult:
        instance = self._transient_instance(type_name=type_name, config=config, credential=credential, default_policy=default_policy)
        secrets = self._resolve_secret(instance.credential, context)
        return await self._adapter_for(instance.type).test(instance, secrets)

    async def test_connector_config_for_instance(
        self,
        connector_id: str,
        *,
        values: dict[str, Any],
        context: ConnectorRuntimeContext,
        owner_id: str | None | object = ...,
    ) -> ConnectorTestResult:
        existing = await self.get_connector(connector_id, owner_id=owner_id)
        definition = self.registry.get(existing.type)
        if definition.category == "database":
            await self.authorize_capability(connector_id, DATABASE_CONNECT_TEST, context=context)
        instance = self._transient_instance(
            type_name=existing.type,
            config=dict(values.get("config") or existing.config),
            credential=values.get("credential") or existing.credential,
            default_policy=values.get("default_policy") or existing.default_policy,
            existing=existing,
        )
        secrets = self._resolve_secret(instance.credential, context)
        return await self._adapter_for(instance.type).test(instance, secrets)

    async def test_connector(self, connector_id: str, *, context: ConnectorRuntimeContext) -> ConnectorTestResult:
        start = time.perf_counter()
        instance, grants = await self._load_instance_and_grants(connector_id)
        definition = self.registry.get(instance.type)
        try:
            # Testing a saved database connection is an explicit capability, not
            # an implicit side effect of being able to see the connector.
            if definition.category == "database":
                authorize_connector_action(
                    connector_id=connector_id,
                    connector_policy=instance.default_policy,
                    grants=grants,
                    context=context,
                    capability=DATABASE_CONNECT_TEST,
                    system_policy=self._system_policy_for(definition.category),
                    type_policy=definition.default_policy,
                    owner_id=instance.owner_id,
                )
            adapter = self._adapter_for(instance.type)
            secrets = self._resolve_secret(instance.credential, context)
            result = await adapter.test(instance, secrets)
            await self.repository.update_instance(connector_id, {"health": result.model_dump(), "status": instance.status, "last_tested_at": datetime.now(UTC)}, owner_id=...)
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=DATABASE_CONNECT_TEST if definition.category == "database" else CONNECTOR_LIST,
                operation="test",
                decision="allow",
                result_summary=result.model_dump(),
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
            return result
        except ConnectorError as exc:
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=DATABASE_CONNECT_TEST if definition.category == "database" else CONNECTOR_LIST,
                operation="test",
                decision="deny" if exc.status_code in (400, 403) else "error",
                error_code=exc.code,
                error_message=exc.message,
            )
            raise

    async def authorize_capability(
        self,
        connector_id: str,
        capability: str,
        *,
        context: ConnectorRuntimeContext,
    ):
        """Authorize one capability on a connector using the full grant chain."""
        instance, grants = await self._load_instance_and_grants(connector_id)
        definition = self.registry.get(instance.type)
        return authorize_connector_action(
            connector_id=connector_id,
            connector_policy=instance.default_policy,
            grants=grants,
            context=context,
            capability=capability,
            system_policy=self._system_policy_for(definition.category),
            type_policy=definition.default_policy,
            owner_id=instance.owner_id,
        )

    async def can_export_result(self, connector_id: str, *, context: ConnectorRuntimeContext) -> bool:
        """Return True when oversized results may be spilled to the workspace."""
        try:
            await self.authorize_capability(connector_id, DATABASE_EXPORT_RESULT, context=context)
        except ConnectorError:
            return False
        return True

    async def introspect_connector(self, connector_id: str, *, context: ConnectorRuntimeContext) -> ConnectorMetadata:
        instance, grants = await self._load_instance_and_grants(connector_id)
        start = time.perf_counter()
        try:
            definition = self.registry.get(instance.type)
            decision = authorize_connector_action(
                connector_id=connector_id,
                connector_policy=instance.default_policy,
                grants=grants,
                context=context,
                capability=DATABASE_SCHEMA_INSPECT,
                system_policy=self._system_policy_for(definition.category),
                type_policy=definition.default_policy,
                owner_id=instance.owner_id,
            )
            secrets = self._resolve_secret(instance.credential, context)
            metadata = await self._adapter_for(instance.type).introspect(instance, secrets)
            await self.repository.put_metadata(connector_id, "schema", metadata.model_dump())
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=DATABASE_SCHEMA_INSPECT,
                operation="introspect",
                decision="allow",
                result_summary={"schemas": len(metadata.schemas), "tables": len(metadata.tables), "policy": decision.reason},
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
            return metadata
        except ConnectorError as exc:
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=DATABASE_SCHEMA_INSPECT,
                operation="introspect",
                decision=("deny" if exc.status_code in (400, 403) else "error"),
                error_code=exc.code,
                error_message=exc.message,
            )
            raise

    async def get_cached_schema(
        self,
        connector_id: str,
        *,
        owner_id: str | None | object = ...,
        context: ConnectorRuntimeContext | None = None,
    ) -> dict[str, Any] | None:
        if context is not None:
            instance, grants = await self._load_instance_and_grants(connector_id)
            definition = self.registry.get(instance.type)
            authorize_connector_action(
                connector_id=connector_id,
                connector_policy=instance.default_policy,
                grants=grants,
                context=context,
                capability=DATABASE_SCHEMA_INSPECT,
                system_policy=self._system_policy_for(definition.category),
                type_policy=definition.default_policy,
                owner_id=instance.owner_id,
            )
        else:
            instance = await self.get_connector(connector_id, owner_id=owner_id)
        self._ensure_type_enabled(instance.type)
        if instance.status != "active":
            raise ConnectorDisabledError(f"Connector is not active: {connector_id}", recoverable=True)
        return await self.repository.get_metadata(connector_id, "schema")

    async def _execute_database_query(
        self,
        connector_id: str,
        sql: str,
        *,
        reason: str,
        context: ConnectorRuntimeContext,
        capability: str,
        operation: str,
    ) -> QueryResult:
        instance, grants = await self._load_instance_and_grants(connector_id)
        start = time.perf_counter()
        safety = None
        try:
            definition = self.registry.get(instance.type)
            system_policy = self._system_policy_for(definition.category)

            decisions_by_capability: dict[str, Any] = {}

            def _authorize(required: str):
                decision = decisions_by_capability.get(required)
                if decision is None:
                    decision = authorize_connector_action(
                        connector_id=connector_id,
                        connector_policy=instance.default_policy,
                        grants=grants,
                        context=context,
                        capability=required,
                        system_policy=system_policy,
                        type_policy=definition.default_policy,
                        owner_id=instance.owner_id,
                    )
                    decisions_by_capability[required] = decision
                return decision

            # Cheap authorization *before* parsing. Parsing an unauthorized
            # caller's SQL would (a) let them use "does it parse?" as an oracle
            # and (b) spend parser CPU on their behalf. A statement always needs
            # either the requested capability or the system-catalog capability,
            # so requiring one of the two up front is exact and keeps the
            # catalog-only path working.
            try:
                _authorize(capability)
            except ConnectorAuthorizationError:
                _authorize(DATABASE_QUERY_SYSTEM_CATALOG)

            # Parse/classify to learn whether the statement touches business
            # tables, system catalogs, or both. The write/DDL switches are
            # always false after the merge, but the guard still reads them so a
            # future policy change cannot silently turn writes on.
            instance_policy = merge_database_policies(definition.default_policy, instance.default_policy)
            analysis = analyze_read_only_sql(
                sql,
                dialect=instance.type,
                default_schema=instance.config.get("database"),
                allow_write=instance_policy.allow_write,
                allow_ddl=instance_policy.allow_ddl,
            )
            required_capabilities = self._required_query_capabilities(analysis, capability)

            decisions = [_authorize(required) for required in required_capabilities]
            policy = merge_database_policies(*[decision.effective_policy for decision in decisions])
            safety = finalize_read_only_sql(analysis, policy=policy)

            secrets = self._resolve_secret(instance.credential, context)
            result = await self._adapter_for(instance.type).query(instance, safety.sql, policy, context, secrets=secrets)
            await self.repository.update_instance(connector_id, {"last_used_at": datetime.now(UTC)}, owner_id=...)
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=capability,
                operation=operation,
                decision="allow",
                request_summary={
                    "sql_hash": safety.sql_hash,
                    "sql_preview": safety.normalized_preview,
                    "tables": safety.tables,
                    "system_catalog_tables": safety.system_catalog_tables,
                    "server_metadata_tables": safety.server_metadata_tables,
                    "required_capabilities": required_capabilities,
                    "reason": reason,
                },
                result_summary={"row_count": result.row_count, "truncated": result.truncated},
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
            return result
        except ConnectorError as exc:
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=capability,
                operation=operation,
                decision="deny" if exc.status_code in (400, 403) else "error",
                request_summary={"sql_hash": safety.sql_hash, "tables": safety.tables} if safety else {},
                error_code=exc.code,
                error_message=exc.message,
            )
            raise

    @staticmethod
    def _required_query_capabilities(analysis, requested_capability: str) -> list[str]:
        """Map AST table references to the capabilities a query needs.

        Per-database catalog references (``information_schema``,
        ``pg_catalog``) require ``database.query.system_catalog``. Whole-server
        metadata schemas (``mysql``, ``performance_schema``, ``sys``) describe
        the server rather than the connected database and can carry rows that
        are not metadata of that database, so they require both the
        system-catalog capability and the requested query capability. Business
        tables require the requested query capability. A query with no table
        references (``SELECT 1``) keeps the requested capability as the
        baseline gate.
        """
        required: list[str] = []
        if analysis.system_catalog_tables or analysis.server_metadata_tables:
            required.append(DATABASE_QUERY_SYSTEM_CATALOG)
        if analysis.business_tables or analysis.server_metadata_tables or not analysis.tables:
            required.append(requested_capability)
        return list(dict.fromkeys(required))

    async def query_database(self, connector_id: str, sql: str, *, reason: str, context: ConnectorRuntimeContext) -> QueryResult:
        """Execute an explicitly authorized read-only database query."""
        return await self._execute_database_query(
            connector_id,
            sql,
            reason=reason,
            context=context,
            capability=DATABASE_QUERY,
            operation="query",
        )

    async def sample_database_table(self, connector_id: str, *, schema: str, table: str, limit: int, context: ConnectorRuntimeContext) -> QueryResult:
        _assert_safe_identifier(schema)
        _assert_safe_identifier(table)
        sql = f"SELECT * FROM `{schema}`.`{table}` LIMIT {max(1, min(limit, 100))}"
        # Sampling is a plain ``SELECT * ... LIMIT n`` with safe identifiers, so
        # it adds no restriction over ``database.query``.  It is nevertheless
        # requested as its own narrow capability: a grant that names only
        # ``database.table.sample`` authorizes sampling and nothing else,
        # while a ``database.query`` grant covers sampling as well.
        return await self._execute_database_query(
            connector_id,
            sql,
            reason=f"Sample table {schema}.{table}",
            context=context,
            capability=DATABASE_TABLE_SAMPLE,
            operation="sample",
        )

    async def record_result_spill(
        self,
        connector_id: str,
        *,
        context: ConnectorRuntimeContext,
        capability: str,
        operation: str,
        request_summary: dict[str, Any],
        result_summary: dict[str, Any],
    ) -> None:
        """Audit that an oversized connector result was written to a thread file."""
        await write_connector_audit(
            self.repository,
            connector_id=connector_id,
            connector_type=None,
            context=context,
            capability=capability,
            operation="result_spill",
            decision="allow",
            request_summary={**request_summary, "source_operation": operation},
            result_summary=result_summary,
        )

    async def execute_connector_action(
        self,
        connector_id: str,
        *,
        capability: str,
        args: dict[str, Any],
        reason: str,
        context: ConnectorRuntimeContext,
    ) -> Any:
        """Execute one connector capability through an explicit whitelist.

        Callers can no longer name an arbitrary capability: it must be declared
        by the connector type, and internal gates (list/export/connect/system
        catalog) are not directly callable.
        """
        instance, grants = await self._load_instance_and_grants(connector_id)
        definition = self.registry.get(instance.type)
        # ``capability_matches`` lets a legacy ``database.table.sample`` call
        # through even though only ``database.query`` is declared now.
        if not capability_matches(capability, definition.capabilities):
            supported = ", ".join(definition.capabilities) or "(none)"
            raise ConnectorCapabilityError(
                f"连接器 {connector_id}（{instance.type}）不支持能力 {capability}。支持的能力：{supported}",
                recoverable=True,
            )

        route = _DATABASE_ROUTES.get(capability)
        if route == "query":
            return await self.query_database(connector_id, str(args.get("sql", "")), reason=reason, context=context)
        if route == "introspect":
            return await self.introspect_connector(connector_id, context=context)
        if route == "sample":
            return await self.sample_database_table(
                connector_id,
                schema=str(args.get("schema") or args.get("schema_name") or ""),
                table=str(args.get("table") or ""),
                limit=int(args.get("limit") or 20),
                context=context,
            )
        if capability in _NON_CALLABLE_CAPABILITIES:
            raise ConnectorCapabilityError(
                f"能力 {capability} 不能通过 call_connector_action 直接调用，请使用对应的专用入口。",
                recoverable=True,
            )
        if capability not in _ADAPTER_CAPABILITIES and get_capability_definition(capability) is not None:
            # Built-in metadata marks this as a non-action capability.
            raise ConnectorCapabilityError(
                f"能力 {capability} 不是动作型能力，不能通过 call_connector_action 调用。",
                recoverable=True,
            )

        start = time.perf_counter()
        try:
            decision = authorize_connector_action(
                connector_id=connector_id,
                connector_policy=instance.default_policy,
                grants=grants,
                context=context,
                capability=capability,
                system_policy=self._system_policy_for(definition.category),
                type_policy=definition.default_policy,
                owner_id=instance.owner_id,
                # ``connector.action.generic`` is never implied by ownership; it
                # needs an explicit grant or published-release grant.
                allow_owner_bypass=capability != CONNECTOR_ACTION_GENERIC,
            )
            secrets = self._resolve_secret(instance.credential, context)
            result = await self._adapter_for(instance.type).execute(
                instance,
                capability,
                args,
                decision.effective_policy,
                context,
                secrets=secrets,
            )
            result_summary = result.model_dump() if hasattr(result, "model_dump") else {"result_type": type(result).__name__}
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=capability,
                operation="action",
                decision="allow",
                request_summary={"reason": reason, "arg_keys": sorted(args.keys())},
                result_summary=result_summary if isinstance(result_summary, dict) else {},
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
            return result
        except ConnectorError as exc:
            await write_connector_audit(
                self.repository,
                connector_id=connector_id,
                connector_type=instance.type,
                context=context,
                capability=capability,
                operation="action",
                decision="deny" if exc.status_code in (400, 403) else "error",
                request_summary={"reason": reason, "arg_keys": sorted(args.keys())},
                error_code=exc.code,
                error_message=exc.message,
            )
            raise

    async def list_available_summaries(self, *, context: ConnectorRuntimeContext, capability: str | None = None) -> list[dict[str, Any]]:
        instances = await self.list_connectors(owner_id=..., include_disabled=False)
        selected_ids = set(context.connector_ids or [])
        if selected_ids:
            instances = [instance for instance in instances if instance.id in selected_ids]
        grants_map = await self.repository.list_grants_for_connectors([i.id for i in instances])
        summaries: list[dict[str, Any]] = []
        for instance in instances:
            grants = [ConnectorGrant.model_validate(item) for item in grants_map.get(instance.id, [])]
            try:
                self._ensure_type_enabled(instance.type)
                definition = self.registry.get(instance.type)
            except ConnectorError:
                continue
            try:
                allowed_capabilities = None if context.connector_capabilities is None else context.connector_capabilities.get(instance.id, [])
                requested = capability or CONNECTOR_LIST
                decision = None
                try:
                    decision = self._authorize_for_summary(definition, instance, grants, context, requested)
                except ConnectorError:
                    if capability:
                        raise
                    # Backward compatibility: a grant naming any supported
                    # capability still makes the connector discoverable, so
                    # existing deployments do not need a ``connector.list``
                    # grant before they can list anything.
                    for candidate in definition.capabilities:
                        if candidate in (CONNECTOR_LIST, CONNECTOR_ACTION_GENERIC):
                            continue
                        if allowed_capabilities is not None and not capability_matches(candidate, allowed_capabilities):
                            continue
                        try:
                            decision = self._authorize_for_summary(definition, instance, grants, context, candidate)
                            break
                        except ConnectorError:
                            continue
                    if decision is None:
                        continue
            except ConnectorError:
                continue
            visible_capabilities = self._visible_capabilities(definition, allowed_capabilities)
            summaries.append(
                connector_safe_summary(
                    instance,
                    visible_capabilities,
                    self._policy_summary_for(definition.category, decision.effective_policy),
                )
            )
        return summaries

    def _authorize_for_summary(self, definition, instance, grants, context, capability: str):
        return authorize_connector_action(
            connector_id=instance.id,
            connector_policy=instance.default_policy,
            grants=grants,
            context=context,
            capability=capability,
            system_policy=self._system_policy_for(definition.category),
            type_policy=definition.default_policy,
            owner_id=instance.owner_id,
        )

    @staticmethod
    def _visible_capabilities(definition, allowed_capabilities: list[str] | None) -> list[str]:
        """Capabilities the model may see, never advertising non-default gates."""
        visible: list[str] = []
        for item in definition.capabilities:
            if allowed_capabilities is not None:
                if not capability_matches(item, allowed_capabilities):
                    continue
            elif item == CONNECTOR_ACTION_GENERIC:
                continue
            visible.append(item)
        return visible

    async def list_audit(self, *, connector_id: str | None = None, user_id: str | None = None, owner_id: str | None | object = ..., limit: int = 100) -> list[dict[str, Any]]:
        if connector_id is not None:
            await self.get_connector(connector_id, owner_id=owner_id)
            return await self.repository.list_audit(connector_id=connector_id, limit=limit)
        return await self.repository.list_audit(user_id=user_id, limit=limit)


def make_connector_service(session_factory: async_sessionmaker[AsyncSession] | None = None, *, app_config: AppConfig | None = None) -> ConnectorService:
    sf = session_factory or get_session_factory()
    if sf is None:
        raise ConnectorValidationError("Connector persistence is not available when database.backend=memory")
    return ConnectorService(ConnectorRepository(sf), app_config=app_config)
