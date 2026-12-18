from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from deerflow.connectors.errors import (
    ConnectorError,
    ConnectorExecutionError,
    ConnectorSqlReadOnlyAccountError,
    ConnectorSqlReadOnlyPrivilegeParseError,
    ConnectorSqlReadOnlySessionError,
    ConnectorValidationError,
)
from deerflow.connectors.privileges import GrantAssessment, assess_grant_lines
from deerflow.connectors.schemas import (
    CONNECTOR_LIST,
    DATABASE_CONNECT_TEST,
    DATABASE_EXPORT_RESULT,
    DATABASE_QUERY,
    DATABASE_QUERY_SYSTEM_CATALOG,
    DATABASE_SCHEMA_INSPECT,
    ConnectorInstance,
    ConnectorMetadata,
    ConnectorRuntimeContext,
    ConnectorTestResult,
    DatabasePolicy,
    QueryColumn,
    QueryResult,
)
from deerflow.connectors.secrets import redact_secret_text

EngineFactory = Callable[[str], AsyncEngine]
logger = logging.getLogger(__name__)

# Statements that turn the session's *default* transaction mode read-only.
# MySQL applies this to subsequent transactions, so ``before_query`` commits the
# autobegun transaction afterwards and the actual SELECT starts read-only.
_READ_ONLY_SESSION_STATEMENTS: tuple[str, ...] = ("SET SESSION TRANSACTION READ ONLY",)


class BaseMySQLProtocolDatabaseAdapter:
    type = "database"
    display_name = "Database"
    sqlalchemy_driver = "mysql+asyncmy"
    default_port_key = "port"
    default_port = 3306
    dialect = "mysql"
    # ``session_transaction``: enforce SET SESSION TRANSACTION READ ONLY.
    # ``account_privileges``: the engine has no usable read-only transaction, so
    # no session statement is executed; the SQL guard is the primary gate and the
    # ``require_read_only_account`` account check defaults to ON for these engines
    # (see ``_require_read_only_account``), because otherwise the connector would
    # ship without any database-level read-only guarantee.
    read_only_enforcement = "session_transaction"

    def __init__(self, *, engine_factory: EngineFactory | None = None) -> None:
        self._engine_factory = engine_factory or self._default_engine_factory
        self._engines: dict[str, AsyncEngine] = {}

    def _default_engine_factory(self, url: str) -> AsyncEngine:
        return create_async_engine(url, pool_pre_ping=True)

    def _get_engine(self, url: str) -> AsyncEngine:
        if url not in self._engines:
            self._engines[url] = self._engine_factory(url)
        return self._engines[url]

    def build_url(self, instance: ConnectorInstance, secrets: dict[str, Any]) -> str:
        if secrets.get("url"):
            return str(secrets["url"])
        username = secrets.get("username")
        password = secrets.get("password")
        if not username or not password:
            raise ConnectorValidationError("Database connector requires either a URL secret or username/password secrets")
        host = instance.config.get("host")
        database = instance.config.get("database")
        if not host or not database:
            raise ConnectorValidationError("Database connector requires host and database config")
        port = int(instance.config.get(self.default_port_key) or self.default_port)
        return f"{self.sqlalchemy_driver}://{quote(str(username), safe='')}:{quote(str(password), safe='')}@{host}:{port}/{database}"

    def _secret_payload(self, secrets: dict[str, Any]) -> dict[str, Any]:
        if "url" in secrets:
            return {"url": secrets["url"]}
        if "value" in secrets:
            return {"url": secrets["value"]}
        return secrets

    async def test(self, instance: ConnectorInstance, secrets: dict[str, Any]) -> ConnectorTestResult:
        start = time.perf_counter()
        engine = self._engine_factory(self.build_url(instance, self._secret_payload(secrets)))
        require_read_only_account = self._require_read_only_account(instance)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                privileges = await self.probe_account_privileges(conn)
                enforced, check_message = await self._probe_read_only_enforcement(conn, require_read_only_account)
            messages = [item for item in (self._privilege_message(privileges, require_read_only_account), check_message) if item]
            return ConnectorTestResult(
                status="ok",
                latency_ms=int((time.perf_counter() - start) * 1000),
                message=" ".join(messages) or None,
                capabilities=self.supported_capabilities(),
                read_only_enforcement=self.read_only_enforcement,
                read_only_enforced=enforced,
                account_privileges=privileges,
            )
        except Exception as exc:  # noqa: BLE001
            raise ConnectorExecutionError(redact_secret_text(str(exc)), recoverable=True) from exc
        finally:
            await engine.dispose()

    def _require_read_only_account(self, instance: ConnectorInstance) -> bool:
        """Whether the account-level gate applies to this instance.

        ``account_privileges`` engines (StarRocks) have no transaction-level
        read-only guarantee, so the gate defaults to ON for them and an explicit
        policy value can only keep it on (the merge is sticky-OR). Engines with a
        real read-only session keep the historical opt-in default of OFF.
        """
        default = self.read_only_enforcement == "account_privileges"
        return bool((instance.default_policy or {}).get("require_read_only_account", default))

    async def _probe_read_only_enforcement(self, conn: Any, require_read_only_account: bool) -> tuple[bool | None, str | None]:
        """Report whether this connection has a real read-only guarantee.

        Never raises: a failed guarantee is reported in the test response so the
        operator can decide, while queries still follow the configured mode.
        """
        if self.read_only_enforcement == "session_transaction":
            try:
                for statement in self.read_only_session_statements():
                    await conn.execute(text(statement))
            except Exception as exc:  # noqa: BLE001
                return False, f"只读事务设置失败，查询将被拒绝：{redact_secret_text(str(exc))[:300]}"
            if require_read_only_account:
                try:
                    await self.assert_read_only_account(conn)
                except ConnectorError as exc:
                    return False, exc.message
            return True, None
        # account_privileges: no transaction-level guarantee exists.
        if require_read_only_account:
            try:
                await self.assert_read_only_account(conn)
            except ConnectorError as exc:
                return False, exc.message
            return True, None
        return None, None

    def _privilege_message(self, privileges: dict[str, Any], require_read_only_account: bool) -> str | None:
        write_access = privileges.get("write_access")
        if write_access == "granted":
            if require_read_only_account:
                return (
                    "该连接使用的是读写账号，且已开启 require_read_only_account："
                    "查询会被拒绝，请改用只读账号。"
                )
            return (
                "该连接使用的是读写账号，语句层已将操作限制为只读。"
                "如需账号级强制只读，请开启 require_read_only_account。"
            )
        if write_access == "unknown":
            return "无法确认数据库账号权限；语句层已将操作限制为只读。"
        return None

    def supported_capabilities(self) -> list[str]:
        """Capabilities a database connector type supports, for test reports."""
        return [
            CONNECTOR_LIST,
            DATABASE_QUERY,
            DATABASE_QUERY_SYSTEM_CATALOG,
            DATABASE_SCHEMA_INSPECT,
            DATABASE_EXPORT_RESULT,
            DATABASE_CONNECT_TEST,
        ]

    async def probe_account_privileges(self, conn: Any) -> dict[str, Any]:
        """Best-effort ``SHOW GRANTS`` hint for the connection test.

        Uses the same fail-closed parser as the query-time gate
        (``privileges.assess_grant_lines``) instead of substring matching:
        ``GRANT SELECT, FILE ON *.*`` is writable and a SELECT grant on a table
        named ``update_log`` is not, and substring matching gets both backwards.

        The result is advisory: accounts with write privileges are allowed to
        run SELECT by default, and this probe never blocks saving.
        Set ``require_read_only_account`` to turn it into a query-time gate.
        """
        try:
            result = await conn.execute(text("SHOW GRANTS"))
            rows = [" ".join(str(value) for value in row) for row in result]
        except Exception as exc:  # noqa: BLE001 - probe must not break the test
            return {
                "write_access": "unknown",
                "detail": f"无法通过 SHOW GRANTS 判断账号权限：{redact_secret_text(str(exc))[:300]}",
            }
        assessment = assess_grant_lines(rows)
        if assessment.write_privileges:
            return {
                "write_access": "granted",
                "markers": list(assessment.write_privileges),
                "detail": f"SHOW GRANTS 显示账号具备写相关权限：{', '.join(assessment.write_privileges)}",
            }
        if assessment.elevated:
            return {
                "write_access": "unknown",
                "elevated": list(assessment.elevated),
                "detail": (
                    "SHOW GRANTS 显示账号具备高权限（"
                    f"{', '.join(assessment.elevated)}），可观察他人会话 / 加锁 / 读取 binlog，"
                    "无法视为只读账号。"
                ),
            }
        if assessment.unresolved or not assessment.grants:
            return {
                "write_access": "unknown",
                "detail": "SHOW GRANTS 输出无法判定账号是否只读：" + ("; ".join(assessment.unresolved)[:300] or "没有任何授权记录"),
            }
        return {
            "write_access": "read_only",
            "detail": "SHOW GRANTS 未发现 INSERT/UPDATE/DELETE/CREATE/DROP 等写权限。",
        }

    async def introspect(self, instance: ConnectorInstance, secrets: dict[str, Any]) -> ConnectorMetadata:
        engine = self._engine_factory(self.build_url(instance, self._secret_payload(secrets)))
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(text(self.introspection_sql(instance)))
                tables: list[dict[str, Any]] = []
                schemas: dict[str, dict[str, Any]] = {}
                for row in rows.mappings():
                    schema_name = str(row.get("table_schema"))
                    table_name = str(row.get("table_name"))
                    column = {
                        "name": row.get("column_name"),
                        "type": self.normalize_type(row.get("data_type")),
                        "nullable": row.get("is_nullable"),
                        "comment": row.get("column_comment"),
                    }
                    schema_entry = schemas.setdefault(schema_name, {"name": schema_name, "tables": []})
                    table_entry = next((item for item in schema_entry["tables"] if item["name"] == table_name), None)
                    if table_entry is None:
                        table_entry = {"schema": schema_name, "name": table_name, "columns": []}
                        schema_entry["tables"].append(table_entry)
                        tables.append({"schema": schema_name, "name": table_name})
                    table_entry["columns"].append(column)
                return ConnectorMetadata(schemas=list(schemas.values()), tables=tables)
        except Exception as exc:  # noqa: BLE001
            raise ConnectorExecutionError(redact_secret_text(str(exc)), recoverable=True) from exc
        finally:
            await engine.dispose()

    def introspection_sql(self, instance: ConnectorInstance) -> str:
        database = str(instance.config.get("database") or "").replace("'", "''")
        return f"SELECT table_schema, table_name, column_name, data_type, is_nullable, column_comment FROM information_schema.columns WHERE table_schema = '{database}' ORDER BY table_schema, table_name, ordinal_position"

    def normalize_type(self, value: Any) -> str | None:
        return str(value).lower() if value is not None else None

    async def execute(
        self,
        instance: ConnectorInstance,
        capability: str,
        args: dict[str, Any],
        policy: DatabasePolicy | dict[str, Any],
        context: ConnectorRuntimeContext,
        *,
        secrets: dict[str, Any] | None = None,
    ) -> QueryResult | ConnectorMetadata:
        if capability == DATABASE_QUERY:
            # There is deliberately no raw-SQL path through ``execute()``: it
            # would run ``args["sql"]`` without the AST guard or policy merge.
            # ``database.query`` is routed to ``ConnectorService.query_database``
            # (see ``_DATABASE_ROUTES``), so reaching this line is a programming
            # error we refuse instead of honouring.
            raise ConnectorValidationError(
                "database.query 不能通过 execute() 执行：必须经过 ConnectorService.query_database() 的只读 SQL 守卫。",
                recoverable=True,
            )
        if capability == "database.schema.inspect":
            return await self.introspect(instance, secrets or dict(args.get("secrets") or {}))
        raise ConnectorValidationError(f"Unsupported database capability: {capability}")

    async def query(
        self,
        instance: ConnectorInstance,
        sql: str,
        policy: DatabasePolicy,
        context: ConnectorRuntimeContext,  # noqa: ARG002
        *,
        secrets: dict[str, Any] | None = None,
    ) -> QueryResult:
        start = time.perf_counter()
        url = self.build_url(instance, self._secret_payload(secrets or {}))
        engine = self._get_engine(url)
        try:
            async with engine.connect() as conn:
                await self.before_query(conn, policy)
                # ``exec_driver_sql`` sends the statement verbatim. ``text(sql)``
                # would treat a literal such as ``SELECT ':foo'`` as a bind
                # parameter and fail (or worse, silently rebind) even though the
                # guard already validated the text.
                result = await asyncio.wait_for(conn.exec_driver_sql(sql), timeout=policy.statement_timeout_ms / 1000)
                columns = [QueryColumn(name=str(col), type=None) for col in result.keys()]
                rows: list[list[Any]] = []
                truncated = False
                for row in result:
                    if len(rows) >= policy.max_rows:
                        truncated = True
                        break
                    rows.append([self._coerce_cell(value) for value in row])
                return QueryResult(columns=columns, rows=rows, row_count=len(rows), truncated=truncated, elapsed_ms=int((time.perf_counter() - start) * 1000))
        except ConnectorError:
            # Preserve connector-level codes (notably the hard read-only
            # session failure) instead of flattening them into a 502.
            raise
        except Exception as exc:  # noqa: BLE001
            raise ConnectorExecutionError(redact_secret_text(str(exc)), recoverable=True) from exc

    async def before_query(self, conn: Any, policy: DatabasePolicy) -> None:
        """Apply the engine's read-only enforcement before running a SELECT.

        - ``session_transaction``: the read-only session statement must succeed;
          failure is rejected (hard guarantee).
        - ``statement_only``: never execute the engine's unsupported statement;
          the SQL guard remains the primary control.
        - ``require_read_only_account``: additionally require the account's
          ``SHOW GRANTS`` output to prove it has no write (or elevated)
          privileges. Default ON for ``account_privileges`` engines through the
          registry policy; checked on every query with no cache, so a DBA
          revocation takes effect on the next query.
        """
        if self.read_only_enforcement == "session_transaction":
            for statement in self.read_only_session_statements():
                try:
                    await conn.execute(text(statement))
                except Exception as exc:  # noqa: BLE001 - hard requirement, fail closed
                    raise ConnectorSqlReadOnlySessionError(
                        f"无法建立只读会话（`{statement}` 执行失败），已拒绝执行该 SQL。"
                        "请确认数据库引擎与账号支持只读事务（MySQL 5.7+）。",
                        recoverable=True,
                    ) from exc
            # ``SET SESSION TRANSACTION READ ONLY`` applies to subsequent
            # transactions; end the autobegun one so the SELECT starts read-only.
            commit = getattr(conn, "commit", None)
            if commit is not None:
                await commit()

        if policy.require_read_only_account:
            await self.assert_read_only_account(conn)

    def read_only_session_statements(self) -> tuple[str, ...]:
        """Session statements that must succeed before any SELECT runs."""
        if self.read_only_enforcement != "session_transaction":
            return ()
        return _READ_ONLY_SESSION_STATEMENTS

    async def fetch_grants(self, conn: Any) -> list[str]:
        """Return ``SHOW GRANTS`` rows or raise a fail-closed error."""
        errors: list[str] = []
        for statement in ("SHOW GRANTS", "SHOW GRANTS FOR CURRENT_USER"):
            try:
                result = await conn.execute(text(statement))
                rows = [" ".join(str(value) for value in row) for row in result]
            except Exception as exc:  # noqa: BLE001 - try the next compatible form
                errors.append(f"`{statement}`: {redact_secret_text(str(exc))[:200]}")
                continue
            if rows:
                return rows
            errors.append(f"`{statement}` returned no rows")
        raise ConnectorSqlReadOnlyPrivilegeParseError(
            "无法读取数据库账号权限，已按 fail-closed 拒绝执行。"
            f"SHOW GRANTS 失败详情：{'; '.join(errors)[:400]}。请确认账号可执行 SHOW GRANTS，或改用只读账号。",
            recoverable=True,
        )

    async def assert_read_only_account(self, conn: Any) -> GrantAssessment:
        """Require the account itself to be read-only; otherwise refuse to run."""
        assessment = assess_grant_lines(await self.fetch_grants(conn))
        if assessment.write_privileges:
            raise ConnectorSqlReadOnlyAccountError(
                "只读账号校验失败：当前数据库账号具备写权限（"
                f"{', '.join(assessment.write_privileges)}），已拒绝执行。"
                "请为该 Connector 配置仅含 SELECT 权限的账号，或将 require_read_only_account 关闭。",
                recoverable=True,
            )
        if assessment.elevated:
            # PROCESS / LOCK TABLES / REPLICATION SLAVE do not write, but they
            # expose other sessions' SQL, allow blocking production writers, or
            # stream the binlog. None of that belongs to a read-only connector.
            raise ConnectorSqlReadOnlyAccountError(
                "只读账号校验失败：当前数据库账号具备高权限（"
                f"{', '.join(assessment.elevated)}），已拒绝执行。"
                "PROCESS 会泄露其他会话正在执行的 SQL，LOCK TABLES 可能造成阻塞，"
                "REPLICATION SLAVE/REPLICA 可读取 binlog。请改用仅含 SELECT 权限的账号。",
                recoverable=True,
            )
        if assessment.unresolved:
            raise ConnectorSqlReadOnlyPrivilegeParseError(
                "只读账号校验失败：无法确认账号权限（"
                f"{'; '.join(assessment.unresolved)[:400]}），已按 fail-closed 拒绝执行。"
                "请改用仅含 SELECT 权限的只读账号。",
                recoverable=True,
            )
        if not assessment.grants:
            raise ConnectorSqlReadOnlyPrivilegeParseError(
                "只读账号校验失败：SHOW GRANTS 未返回任何授权记录，已按 fail-closed 拒绝执行。请改用只读账号。",
                recoverable=True,
            )
        return assessment

    def _coerce_cell(self, value: Any) -> Any:
        if value is None or isinstance(value, (str, int, float, bool)):
            if isinstance(value, str) and len(value) > 4096:
                return value[:4096]
            return value
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value)
