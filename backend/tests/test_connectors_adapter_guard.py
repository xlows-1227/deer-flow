"""Database adapter read-only session and privilege-probe behaviour."""

from __future__ import annotations

import pytest

from deerflow.connectors.adapters.mysql import MySQLConnectorAdapter
from deerflow.connectors.adapters.starrocks import StarRocksConnectorAdapter
from deerflow.connectors.errors import (
    ConnectorSqlReadOnlyAccountError,
    ConnectorSqlReadOnlyPrivilegeParseError,
    ConnectorSqlReadOnlySessionError,
    ConnectorValidationError,
)
from deerflow.connectors.schemas import (
    ConnectorCredentialRef,
    ConnectorInstance,
    ConnectorRuntimeContext,
    DatabasePolicy,
)


class _ScalarRow:
    """Minimal ``CursorResult`` stand-in for ``SELECT @@SESSION.sql_mode``."""

    def __init__(self, value: str) -> None:
        self._value = value

    def first(self):
        return (self._value,)


class _FakeConnection:
    def __init__(
        self,
        *,
        fail_read_only: bool = False,
        grants=None,
        fail_grants: bool = False,
        fail_sql_mode: bool = False,
    ) -> None:
        self.fail_read_only = fail_read_only
        self.grants = grants
        self.fail_grants = fail_grants
        self.fail_sql_mode = fail_sql_mode
        self.statements: list[str] = []
        self.committed = False
        # A mode that must be stripped before the query is allowed to run.
        self.sql_mode = "STRICT_TRANS_TABLES,NO_BACKSLASH_ESCAPES"

    async def execute(self, statement):
        sql = str(statement)
        self.statements.append(sql)
        if "SELECT @@SESSION.sql_mode" in sql:
            return _ScalarRow(self.sql_mode)
        if sql.startswith("SET SESSION sql_mode"):
            if self.fail_sql_mode:
                raise RuntimeError("sql_mode cannot be changed")
            self.sql_mode = sql.split("'")[1] if "'" in sql else ""
            return []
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

    # The escape semantics are pinned first, then the read-only transaction.
    assert conn.statements[0] == "SELECT @@SESSION.sql_mode"
    assert conn.statements[1] == "SET SESSION sql_mode = 'STRICT_TRANS_TABLES'"
    assert conn.statements[-1] == "SET SESSION TRANSACTION READ ONLY"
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
async def test_privilege_probe_uses_the_same_parser_as_the_gate():
    adapter = MySQLConnectorAdapter()

    # ``FILE`` is a write privilege: substring matching on "ALL PRIVILEGES" /
    # "INSERT" ... used to classify this account as read-only.
    file_grant = await adapter.probe_account_privileges(
        _FakeConnection(grants=[["GRANT SELECT, FILE ON *.* TO 'app'@'%'"]])
    )
    # A table whose name contains "update" is not a write privilege; the old
    # substring probe reported "granted" here.
    update_log = await adapter.probe_account_privileges(
        _FakeConnection(grants=[["GRANT SELECT ON `update_log`.* TO 'app'@'%'"]])
    )
    elevated = await adapter.probe_account_privileges(
        _FakeConnection(grants=[["GRANT SELECT, PROCESS ON *.* TO 'app'@'%'"]])
    )

    assert file_grant["write_access"] == "granted"
    assert "FILE" in file_grant["markers"]
    assert update_log["write_access"] == "read_only"
    assert elevated["write_access"] == "unknown"
    assert elevated["elevated"] == ["PROCESS"]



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

    assert "SET SESSION TRANSACTION READ ONLY" in conn.statements
    assert conn.committed is True
    assert any(statement.startswith("SHOW GRANTS") for statement in conn.statements)


@pytest.mark.asyncio
async def test_account_gate_rejects_elevated_privileges():
    conn = _FakeConnection(grants=[["GRANT SELECT, PROCESS ON *.* TO 'ro'@'%'"]])

    with pytest.raises(ConnectorSqlReadOnlyAccountError) as denied:
        await MySQLConnectorAdapter().assert_read_only_account(conn)

    assert denied.value.code == "connector.sql.read_only_account_not_read_only"
    assert "PROCESS" in denied.value.message


def test_account_privileges_engine_defaults_the_gate_to_on():
    # StarRocks has no read-only transaction, so the account gate must be the
    # default rather than an opt-in.
    bare = ConnectorInstance(
        id="conn_bare",
        name="bare",
        type="starrocks",
        config={"host": "db", "query_port": 9030, "database": "orders"},
        credential=ConnectorCredentialRef(provider="inline"),
        default_policy={},
    )

    assert StarRocksConnectorAdapter()._require_read_only_account(bare) is True
    assert MySQLConnectorAdapter()._require_read_only_account(bare) is False


class _Rows:
    def __init__(self, rows) -> None:
        self._rows = rows

    def keys(self) -> list[str]:
        return ["v"]

    def __iter__(self):
        return iter(self._rows)


class _QueryConnection(_FakeConnection):
    def __init__(self, rows, *, grants=None) -> None:
        super().__init__(grants=grants)
        self.rows = rows
        self.driver_sql: list[str] = []

    async def exec_driver_sql(self, sql):
        self.driver_sql.append(sql)
        return _Rows(self.rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("sql", ["SELECT ':foo'", "SELECT 'x:abc' AS v", "SELECT '?', ':b' FROM t"])
async def test_bound_parameter_lookalikes_are_executed_verbatim(sql: str):
    conn = _QueryConnection(rows=[["ok"]])
    adapter = MySQLConnectorAdapter(engine_factory=lambda url: _FakeEngine(conn))

    result = await adapter.query(
        _instance(type_name="mysql", require_read_only_account=False),
        sql,
        DatabasePolicy(),
        ConnectorRuntimeContext(user_id="u1"),
        secrets={"url": "mysql+asyncmy://u:p@db/orders"},
    )

    assert result.rows == [["ok"]]
    # ``exec_driver_sql`` bypasses SQLAlchemy's ``:name`` bind-parameter parsing.
    assert conn.driver_sql == [sql]
    # Only the session hardening statements go through ``execute``.
    assert conn.statements[0] == "SELECT @@SESSION.sql_mode"
    assert conn.statements[-1] == "SET SESSION TRANSACTION READ ONLY"


@pytest.mark.asyncio
async def test_execute_refuses_the_raw_query_capability():
    # ``execute()`` must never become a second, guard-free path to raw SQL.
    adapter = MySQLConnectorAdapter()

    with pytest.raises(ConnectorValidationError) as denied:
        await adapter.execute(
            _instance(type_name="mysql", require_read_only_account=False),
            "database.query",
            {"sql": "SELECT * FROM orders"},
            DatabasePolicy(),
            ConnectorRuntimeContext(user_id="u1"),
            secrets={"url": "mysql+asyncmy://u:p@db/orders"},
        )

    assert "query_database" in denied.value.message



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
