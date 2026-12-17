"""Database adapter read-only session and privilege-probe behaviour."""

from __future__ import annotations

import pytest

from deerflow.connectors.adapters.mysql import MySQLConnectorAdapter
from deerflow.connectors.adapters.starrocks import StarRocksConnectorAdapter
from deerflow.connectors.errors import (
    ConnectorSqlReadOnlyAccountError,
    ConnectorSqlReadOnlyPrivilegeParseError,
    ConnectorSqlReadOnlySessionError,
)
from deerflow.connectors.schemas import ConnectorCredentialRef, ConnectorInstance, DatabasePolicy


class _FakeConnection:
    def __init__(self, *, fail_read_only: bool = False, grants=None, fail_grants: bool = False) -> None:
        self.fail_read_only = fail_read_only
        self.grants = grants
        self.fail_grants = fail_grants
        self.statements: list[str] = []
        self.committed = False

    async def execute(self, statement):
        sql = str(statement)
        self.statements.append(sql)
        if self.fail_read_only and "SET SESSION TRANSACTION READ ONLY" in sql:
            raise RuntimeError("statement is not supported by this engine")
        if "SHOW GRANTS" in sql:
            if self.fail_grants:
                raise RuntimeError("SHOW GRANTS is not supported")
            return self.grants or []
        return []

    async def commit(self):
        self.committed = True


@pytest.mark.asyncio
async def test_read_only_session_failure_rejects_the_query():
    conn = _FakeConnection(fail_read_only=True)

    with pytest.raises(ConnectorSqlReadOnlySessionError) as denied:
        await MySQLConnectorAdapter().before_query(conn, DatabasePolicy())

    assert denied.value.code == "connector.sql.read_only_session_failed"
    assert "只读会话" in denied.value.message
    assert conn.committed is False


@pytest.mark.asyncio
async def test_successful_read_only_session_is_committed_before_the_select():
    conn = _FakeConnection()

    await MySQLConnectorAdapter().before_query(conn, DatabasePolicy())

    assert conn.statements == ["SET SESSION TRANSACTION READ ONLY"]
    assert conn.committed is True


@pytest.mark.asyncio
async def test_privilege_probe_reports_write_access():
    adapter = MySQLConnectorAdapter()

    granted = await adapter.probe_account_privileges(
        _FakeConnection(grants=[["GRANT ALL PRIVILEGES ON *.* TO 'app'@'%'"]])
    )
    read_only = await adapter.probe_account_privileges(
        _FakeConnection(grants=[["GRANT SELECT ON `orders`.* TO 'app'@'%'"]])
    )
    unknown = await adapter.probe_account_privileges(_FakeConnection(fail_grants=True))

    assert granted["write_access"] == "granted"
    assert "ALL PRIVILEGES" in granted["markers"]
    assert read_only["write_access"] == "read_only"
    assert unknown["write_access"] == "unknown"


@pytest.mark.asyncio
async def test_starrocks_default_mode_skips_the_unsupported_session_statement():
    conn = _FakeConnection(grants=[["GRANT ALL PRIVILEGES ON `orders`.* TO 'rw'@'%'"]])

    await StarRocksConnectorAdapter().before_query(conn, DatabasePolicy())

    assert conn.statements == []
    assert conn.committed is False


@pytest.mark.asyncio
async def test_starrocks_optional_gate_allows_a_read_only_account():
    conn = _FakeConnection(grants=[["GRANT SELECT ON `orders`.* TO 'ro'@'%'"]])

    await StarRocksConnectorAdapter().before_query(conn, DatabasePolicy(require_read_only_account=True))

    assert any(statement.startswith("SHOW GRANTS") for statement in conn.statements)
    assert not any("SET SESSION TRANSACTION READ ONLY" in statement for statement in conn.statements)


@pytest.mark.asyncio
async def test_starrocks_optional_gate_rejects_a_writable_account():
    conn = _FakeConnection(grants=[["GRANT ALL PRIVILEGES ON `orders`.* TO 'rw'@'%'"]])

    with pytest.raises(ConnectorSqlReadOnlyAccountError) as denied:
        await StarRocksConnectorAdapter().before_query(conn, DatabasePolicy(require_read_only_account=True))

    assert denied.value.code == "connector.sql.read_only_account_not_read_only"
    assert "只读账号" in denied.value.message


@pytest.mark.asyncio
async def test_starrocks_optional_gate_rejects_unparseable_grants():
    conn = _FakeConnection(grants=[["GRANT 'readonly_role'@'%' TO 'u'@'%'"]])

    with pytest.raises(ConnectorSqlReadOnlyPrivilegeParseError) as denied:
        await StarRocksConnectorAdapter().before_query(conn, DatabasePolicy(require_read_only_account=True))

    assert denied.value.code == "connector.sql.read_only_privileges_unparseable"


@pytest.mark.asyncio
async def test_starrocks_optional_gate_rejects_when_show_grants_fails():
    conn = _FakeConnection(fail_grants=True)

    with pytest.raises(ConnectorSqlReadOnlyPrivilegeParseError):
        await StarRocksConnectorAdapter().before_query(conn, DatabasePolicy(require_read_only_account=True))


@pytest.mark.asyncio
async def test_mysql_optional_gate_still_sets_the_session_and_then_checks_the_account():
    conn = _FakeConnection(grants=[["GRANT SELECT ON `orders`.* TO 'ro'@'%'"]])

    await MySQLConnectorAdapter().before_query(conn, DatabasePolicy(require_read_only_account=True))

    assert conn.statements[0] == "SET SESSION TRANSACTION READ ONLY"
    assert conn.committed is True
    assert any(statement.startswith("SHOW GRANTS") for statement in conn.statements)


class _FakeEngine:
    def __init__(self, conn: _FakeConnection) -> None:
        self._conn = conn

    def connect(self):
        conn = self._conn

        class _Context:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *args):
                return False

        return _Context()

    async def dispose(self):
        return None


def _instance(*, type_name: str, require_read_only_account: bool) -> ConnectorInstance:
    config = {"host": "db", "database": "orders"}
    if type_name == "starrocks":
        config["query_port"] = 9030
    return ConnectorInstance(
        id="conn_probe",
        owner_id="u1",
        name="probe",
        type=type_name,
        config=config,
        credential=ConnectorCredentialRef(provider="inline"),
        default_policy={"require_read_only_account": require_read_only_account},
    )


@pytest.mark.asyncio
async def test_connection_test_reports_mode_and_writable_account_hint():
    conn = _FakeConnection(grants=[["GRANT ALL PRIVILEGES ON `orders`.* TO 'rw'@'%'"]])
    adapter = StarRocksConnectorAdapter(engine_factory=lambda url: _FakeEngine(conn))

    result = await adapter.test(_instance(type_name="starrocks", require_read_only_account=False), {"url": "mysql+asyncmy://u:p@db/orders"})

    assert result.read_only_enforcement == "account_privileges"
    assert result.read_only_enforced is None
    assert result.account_privileges["write_access"] == "granted"
    assert "读写账号" in (result.message or "")
    assert "require_read_only_account" in (result.message or "")


@pytest.mark.asyncio
async def test_connection_test_reports_strict_gate_rejection():
    conn = _FakeConnection(grants=[["GRANT ALL PRIVILEGES ON `orders`.* TO 'rw'@'%'"]])
    adapter = StarRocksConnectorAdapter(engine_factory=lambda url: _FakeEngine(conn))

    result = await adapter.test(_instance(type_name="starrocks", require_read_only_account=True), {"url": "mysql+asyncmy://u:p@db/orders"})

    assert result.read_only_enforcement == "account_privileges"
    assert result.read_only_enforced is False
    assert "已开启 require_read_only_account" in (result.message or "")


@pytest.mark.asyncio
async def test_connection_test_reports_mysql_session_guarantee():
    conn = _FakeConnection(grants=[["GRANT SELECT ON `orders`.* TO 'ro'@'%'"]])
    adapter = MySQLConnectorAdapter(engine_factory=lambda url: _FakeEngine(conn))

    result = await adapter.test(_instance(type_name="mysql", require_read_only_account=False), {"url": "mysql+asyncmy://u:p@db/orders"})

    assert result.read_only_enforcement == "session_transaction"
    assert result.read_only_enforced is True
