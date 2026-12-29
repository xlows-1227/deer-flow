"""Capability enforcement through the real ConnectorService execution paths."""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from deerflow.config.app_config import AppConfig
from deerflow.config.connectors_config import ConnectorsConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.connectors.adapters.mysql import MySQLConnectorAdapter
from deerflow.connectors.adapters.starrocks import StarRocksConnectorAdapter
from deerflow.connectors.errors import (
    ConnectorAuthorizationError,
    ConnectorCapabilityError,
    ConnectorSqlCredentialTableError,
    ConnectorSqlUnparseableError,
)
from deerflow.connectors.policy import merge_database_policies
from deerflow.connectors.registry import get_connector_registry
from deerflow.connectors.schemas import (
    CONNECTOR_ACTION_GENERIC,
    DATABASE_CONNECT_TEST,
    DATABASE_EXPORT_RESULT,
    DATABASE_QUERY,
    DATABASE_QUERY_SYSTEM_CATALOG,
    DATABASE_SCHEMA_INSPECT,
    DATABASE_TABLE_SAMPLE,
    ConnectorMetadata,
    ConnectorRuntimeContext,
    ConnectorTestResult,
    QueryColumn,
    QueryResult,
)
from deerflow.connectors.secrets import SecretValue
from deerflow.connectors.service import ConnectorService
from deerflow.persistence.base import Base
from deerflow.persistence.connector import ConnectorRepository


class FakeSecretStore:
    def get_secret(self, credential, context=None):  # noqa: ARG002
        return SecretValue("mysql://user:pw@db/orders")


class FakeAdapter:
    def __init__(self) -> None:
        self.executed: list[tuple[str, dict]] = []

    async def test(self, instance, secrets):  # noqa: ARG002
        return ConnectorTestResult(status="ok", capabilities=[DATABASE_QUERY], account_privileges={"write_access": "read_only"})

    async def introspect(self, instance, secrets):  # noqa: ARG002
        return ConnectorMetadata(schemas=[{"name": "orders", "tables": []}], tables=[])

    async def query(self, instance, sql, policy, context, *, secrets=None):  # noqa: ARG002
        return QueryResult(columns=[QueryColumn(name="n", type="integer")], rows=[[1]], row_count=1)

    async def execute(self, instance, capability, args, policy, context, *, secrets=None):  # noqa: ARG002
        self.executed.append((capability, dict(args)))
        return {"capability": capability, "args": args}


@pytest_asyncio.fixture()
async def service(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'connectors.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    repo = ConnectorRepository(async_sessionmaker(engine, expire_on_commit=False))
    app_config = AppConfig(sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"), connectors=ConnectorsConfig(enabled=True))
    instance = ConnectorService(repo, secret_store=FakeSecretStore(), app_config=app_config)
    instance._adapters["mysql"] = FakeAdapter()
    try:
        yield instance
    finally:
        await engine.dispose()


async def _mysql_connector(service: ConnectorService, *, owner: str = "owner"):
    return await service.create_connector(
        {
            "name": "orders",
            "type": "mysql",
            "config": {"host": "db", "database": "orders"},
            "credential": {"provider": "env", "ref": "MYSQL_URL"},
        },
        owner_id=owner,
    )


@pytest.mark.asyncio
async def test_information_schema_requires_system_catalog_capability(service: ConnectorService):
    connector = await _mysql_connector(service)
    context = ConnectorRuntimeContext(
        user_id="owner",
        connector_capabilities={connector.id: [DATABASE_QUERY]},
    )

    with pytest.raises(ConnectorAuthorizationError) as denied:
        await service.query_database(
            connector.id,
            "SELECT table_name FROM information_schema.columns",
            reason="inspect",
            context=context,
        )
    assert DATABASE_QUERY_SYSTEM_CATALOG in denied.value.message
    assert "重新发布" in denied.value.message

    # Granting the catalog capability unlocks the same query, still with only
    # the read-only guard in front of the adapter.
    allowed = context.model_copy(update={"connector_capabilities": {connector.id: [DATABASE_QUERY_SYSTEM_CATALOG]}})
    result = await service.query_database(
        connector.id,
        "SELECT table_name FROM information_schema.columns",
        reason="inspect",
        context=allowed,
    )
    assert result.rows == [[1]]


@pytest.mark.asyncio
async def test_system_catalog_capability_alone_cannot_read_business_tables(service: ConnectorService):
    connector = await _mysql_connector(service)
    context = ConnectorRuntimeContext(
        user_id="owner",
        connector_capabilities={connector.id: [DATABASE_QUERY_SYSTEM_CATALOG]},
    )

    with pytest.raises(ConnectorAuthorizationError) as denied:
        await service.query_database(connector.id, "SELECT * FROM orders.fact_orders", reason="x", context=context)
    assert DATABASE_QUERY in denied.value.message


@pytest.mark.asyncio
async def test_server_metadata_needs_catalog_and_query_capabilities(service: ConnectorService):
    connector = await _mysql_connector(service)
    # The catalog capability alone covers ``information_schema`` but not the
    # whole-server schemas: ``mysql`` / ``performance_schema`` / ``sys``
    # describe the server, so they need the business-query capability too.
    catalog_only = ConnectorRuntimeContext(
        user_id="owner",
        connector_capabilities={connector.id: [DATABASE_QUERY_SYSTEM_CATALOG]},
    )

    with pytest.raises(ConnectorAuthorizationError) as denied:
        await service.query_database(connector.id, "SELECT * FROM mysql.db", reason="x", context=catalog_only)
    assert DATABASE_QUERY in denied.value.message

    both = catalog_only.model_copy(
        update={"connector_capabilities": {connector.id: [DATABASE_QUERY_SYSTEM_CATALOG, DATABASE_QUERY]}}
    )
    result = await service.query_database(connector.id, "SELECT * FROM mysql.db", reason="x", context=both)
    assert result.rows == [[1]]


@pytest.mark.asyncio
async def test_credential_tables_are_denied_even_with_every_capability(service: ConnectorService):
    connector = await _mysql_connector(service)
    context = ConnectorRuntimeContext(
        user_id="owner",
        connector_capabilities={connector.id: [DATABASE_QUERY, DATABASE_QUERY_SYSTEM_CATALOG]},
    )

    with pytest.raises(ConnectorSqlCredentialTableError) as denied:
        await service.query_database(connector.id, "SELECT * FROM mysql.user", reason="x", context=context)
    assert denied.value.code == "connector.sql.credential_table_denied"


@pytest.mark.asyncio
async def test_saved_connection_test_requires_connect_test_capability(service: ConnectorService):
    connector = await _mysql_connector(service)
    context = ConnectorRuntimeContext(user_id="owner", connector_capabilities={connector.id: [DATABASE_QUERY]})

    with pytest.raises(ConnectorAuthorizationError) as denied:
        await service.test_connector(connector.id, context=context)
    assert DATABASE_CONNECT_TEST in denied.value.message

    allowed = context.model_copy(update={"connector_capabilities": {connector.id: [DATABASE_CONNECT_TEST]}})
    result = await service.test_connector(connector.id, context=allowed)
    assert result.status == "ok"
    audit = await service.repository.list_audit(connector_id=connector.id)
    assert audit[0]["capability"] == DATABASE_CONNECT_TEST
    assert audit[0]["operation"] == "test"


@pytest.mark.asyncio
async def test_generic_action_rejects_capabilities_the_type_does_not_declare(service: ConnectorService):
    connector = await _mysql_connector(service)

    with pytest.raises(ConnectorCapabilityError) as denied:
        await service.execute_connector_action(
            connector.id,
            capability="database.write",
            args={},
            reason="unknown",
            context=ConnectorRuntimeContext(user_id="owner"),
        )
    assert denied.value.code == "connector.capability.unsupported"
    assert "database.write" in denied.value.message


@pytest.mark.asyncio
async def test_internal_gate_capability_is_not_directly_callable(service: ConnectorService):
    connector = await _mysql_connector(service)

    with pytest.raises(ConnectorCapabilityError):
        await service.execute_connector_action(
            connector.id,
            capability=DATABASE_EXPORT_RESULT,
            args={},
            reason="not a callable action",
            context=ConnectorRuntimeContext(user_id="owner"),
        )


@pytest.mark.asyncio
async def test_generic_action_requires_an_explicit_grant_even_for_the_owner(service: ConnectorService):
    connector = await _mysql_connector(service)
    owner_context = ConnectorRuntimeContext(user_id="owner")

    with pytest.raises(ConnectorAuthorizationError) as denied:
        await service.execute_connector_action(
            connector.id,
            capability=CONNECTOR_ACTION_GENERIC,
            args={"document_id": "doc_1"},
            reason="generic",
            context=owner_context,
        )
    assert CONNECTOR_ACTION_GENERIC in denied.value.message

    await service.create_grant(
        connector.id,
        {"subject_type": "user", "subject_id": "owner", "capabilities": [CONNECTOR_ACTION_GENERIC]},
        created_by="owner",
    )
    result = await service.execute_connector_action(
        connector.id,
        capability=CONNECTOR_ACTION_GENERIC,
        args={"document_id": "doc_1"},
        reason="generic",
        context=owner_context,
    )
    assert result == {"capability": CONNECTOR_ACTION_GENERIC, "args": {"document_id": "doc_1"}}


@pytest.mark.asyncio
async def test_export_result_capability_gates_spilling(service: ConnectorService):
    connector = await _mysql_connector(service)

    assert await service.can_export_result(connector.id, context=ConnectorRuntimeContext(user_id="owner")) is True

    published_without_export = ConnectorRuntimeContext(
        user_id="owner",
        connector_capabilities={connector.id: [DATABASE_QUERY]},
    )
    assert await service.can_export_result(connector.id, context=published_without_export) is False

    published_with_export = published_without_export.model_copy(
        update={"connector_capabilities": {connector.id: [DATABASE_QUERY, DATABASE_EXPORT_RESULT]}}
    )
    assert await service.can_export_result(connector.id, context=published_with_export) is True


@pytest.mark.asyncio
async def test_cached_schema_read_requires_schema_inspect_capability(service: ConnectorService):
    connector = await _mysql_connector(service)
    context = ConnectorRuntimeContext(user_id="owner", connector_capabilities={connector.id: [DATABASE_QUERY]})

    with pytest.raises(ConnectorAuthorizationError):
        await service.get_cached_schema(connector.id, context=context)


@pytest.mark.asyncio
async def test_legacy_grants_still_make_connectors_listable(service: ConnectorService):
    connector = await _mysql_connector(service, owner="owner")
    await service.create_grant(
        connector.id,
        {"subject_type": "skill", "subject_id": "analysis", "capabilities": [DATABASE_QUERY]},
        created_by="owner",
    )

    summaries = await service.list_available_summaries(context=ConnectorRuntimeContext(skill_name="analysis"))

    assert [summary["id"] for summary in summaries] == [connector.id]
    # The generic escape hatch is never advertised unless explicitly granted.
    assert CONNECTOR_ACTION_GENERIC not in summaries[0]["capabilities"]


@pytest.mark.asyncio
async def test_published_context_without_grant_records_fails_closed(service: ConnectorService):
    connector = await _mysql_connector(service)
    # An empty release snapshot means "no recorded grants" for every connector.
    context = ConnectorRuntimeContext(user_id="owner", connector_capabilities={})

    with pytest.raises(ConnectorAuthorizationError) as denied:
        await service.query_database(connector.id, "SELECT * FROM orders.t", reason="x", context=context)

    assert "未授权" in denied.value.message
    assert connector.id in denied.value.message
    assert "重新发布" in denied.value.message


@pytest.mark.asyncio
async def test_unauthorized_caller_never_gets_a_parse_error(service: ConnectorService):
    """Authorization happens before parsing, so invalid SQL is not an oracle."""
    connector = await _mysql_connector(service)
    unauthenticated = ConnectorRuntimeContext(user_id="viewer", connector_capabilities={connector.id: []})

    with pytest.raises(ConnectorAuthorizationError):
        await service.query_database(connector.id, "SELEC * FROM orders", reason="probe", context=unauthenticated)

    # A statement no grant covers is denied for the same reason, so the error
    # code never distinguishes "unparseable" from "unauthorized".
    with pytest.raises(ConnectorAuthorizationError):
        await service.query_database(connector.id, "SELECT * FROM orders.t", reason="probe", context=unauthenticated)

    # Once authorized, the guard is still in front of the adapter.
    authorized = ConnectorRuntimeContext(user_id="owner")
    with pytest.raises(ConnectorSqlUnparseableError):
        await service.query_database(connector.id, "SELEC * FROM orders", reason="probe", context=authorized)


@pytest.mark.asyncio
async def test_published_map_with_any_capability_still_lists_the_connector(service: ConnectorService):
    connector = await _mysql_connector(service)
    context = ConnectorRuntimeContext(
        user_id="viewer",
        connector_capabilities={connector.id: [DATABASE_QUERY]},
    )

    summaries = await service.list_available_summaries(context=context)

    assert [summary["id"] for summary in summaries] == [connector.id]
    # ``database.query`` covers the narrow sampling capability, so both are
    # reported as visible for this connector.
    assert summaries[0]["capabilities"] == [DATABASE_QUERY, DATABASE_TABLE_SAMPLE]


def test_registry_declares_read_only_enforcement_per_engine():
    registry = get_connector_registry()
    assert registry.get("mysql").read_only_enforcement == "session_transaction"
    assert registry.get("starrocks").read_only_enforcement == "account_privileges"
    assert registry.get("mysql").default_policy["require_read_only_account"] is False
    # StarRocks has no read-only session, so the account gate is the only real
    # guarantee and therefore defaults to ON.
    assert registry.get("starrocks").default_policy["require_read_only_account"] is True
    assert MySQLConnectorAdapter.read_only_enforcement == registry.get("mysql").read_only_enforcement
    assert StarRocksConnectorAdapter.read_only_enforcement == registry.get("starrocks").read_only_enforcement


def test_account_privileges_engine_is_fail_closed_through_the_policy_merge():
    # A narrower (instance or grant) layer must not be able to turn the gate off.
    merged = merge_database_policies(
        get_connector_registry().get("starrocks").default_policy,
        {"require_read_only_account": False, "require_limit": False},
    )

    assert merged.require_read_only_account is True
    assert merged.require_limit is True


def test_registry_exposes_capability_metadata_to_the_frontend():
    definitions = {item["name"]: item for item in get_connector_registry().get("mysql").safe_dump()["capability_definitions"]}

    assert DATABASE_QUERY in definitions
    assert DATABASE_QUERY_SYSTEM_CATALOG in definitions
    assert DATABASE_CONNECT_TEST in definitions
    assert definitions[CONNECTOR_ACTION_GENERIC]["default_granted"] is False
    # Sampling is a narrow capability of its own: ``database.query`` covers it,
    # but a grant naming only sampling must not authorize arbitrary SELECTs, so
    # it is exposed (never implied by ownership) instead of being hidden.
    assert definitions[DATABASE_TABLE_SAMPLE]["default_granted"] is False
    assert DATABASE_TABLE_SAMPLE in get_connector_registry().get("mysql").capabilities
    for definition in definitions.values():
        assert definition["display_name"]["zh-CN"]
        assert definition["display_name"]["en-US"]
        assert definition["description"]["zh-CN"]
        assert definition["description"]["en-US"]


def test_high_risk_capabilities_and_category_labels_are_exposed():
    definitions = {item["name"]: item for item in get_connector_registry().get("mysql").safe_dump()["capability_definitions"]}

    assert definitions[DATABASE_QUERY_SYSTEM_CATALOG]["risk"] == "high"
    assert definitions[DATABASE_EXPORT_RESULT]["risk"] == "high"
    assert definitions[CONNECTOR_ACTION_GENERIC]["risk"] == "high"
    assert definitions[DATABASE_QUERY]["risk"] == "medium"
    assert definitions[DATABASE_SCHEMA_INSPECT]["risk"] == "low"

    for name, definition in definitions.items():
        label = definition["category_label"]
        assert label["zh-CN"], name
        assert label["en-US"], name
    assert definitions[DATABASE_QUERY_SYSTEM_CATALOG]["category_label"] == {
        "zh-CN": "查业务数据",
        "en-US": "Business data",
    }
