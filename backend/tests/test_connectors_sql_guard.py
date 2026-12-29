"""AST SQL guard corpus: every rule asserts both the decision and the error code."""

from __future__ import annotations

import pytest

from deerflow.connectors.errors import (
    ConnectorSqlCredentialTableError,
    ConnectorSqlDdlDisabledError,
    ConnectorSqlExecutableCommentError,
    ConnectorSqlFunctionNotAllowedError,
    ConnectorSqlIntoFileError,
    ConnectorSqlLockingError,
    ConnectorSqlMultipleStatementsError,
    ConnectorSqlSafetyError,
    ConnectorSqlStatementNotAllowedError,
    ConnectorSqlUnparseableError,
    ConnectorSqlWriteDisabledError,
)
from deerflow.connectors.schemas import DatabasePolicy
from deerflow.connectors.sql_safety import analyze_read_only_sql, validate_read_only_sql


def _validate(sql: str, **policy_kwargs):
    return validate_read_only_sql(sql, policy=DatabasePolicy(**policy_kwargs), dialect="mysql")


# ---------------------------------------------------------------------------
# Allowed statements
# ---------------------------------------------------------------------------


def test_business_table_select_is_allowed_and_bounded():
    result = _validate("SELECT id FROM orders WHERE status = 'open'", max_rows=25)

    assert result.tables == ["orders"]
    assert result.business_tables == ["orders"]
    assert result.system_catalog_tables == []
    assert result.sql.endswith("LIMIT 25")


def test_common_read_only_functions_are_allowlisted():
    result = _validate(
        "SELECT COUNT(*), SUM(x), COALESCE(y, 0), IFNULL(z, 0), "
        "DATE_FORMAT(d, '%Y-%m-%d'), CAST(a AS SIGNED), "
        "ROW_NUMBER() OVER (ORDER BY a), CASE WHEN a > 0 THEN 1 ELSE 0 END, "
        "SUBSTRING(s, 1, 2) FROM t",
        require_limit=False,
    )

    assert result.tables == ["t"]


def test_cte_reference_is_not_treated_as_a_physical_table():
    result = _validate("WITH c AS (SELECT * FROM orders) SELECT * FROM c")

    assert result.tables == ["orders"]


def test_subquery_and_join_tables_are_both_extracted():
    result = _validate("SELECT * FROM (SELECT id FROM orders) x JOIN users u ON x.id = u.id")

    assert set(result.tables) == {"orders", "users"}


def test_information_schema_is_classified_as_system_catalog():
    result = _validate("SELECT table_name FROM information_schema.columns")

    assert result.system_catalog_tables == ["information_schema.columns"]
    assert result.business_tables == []
    assert result.requires_system_catalog is True


@pytest.mark.parametrize("schema", ["information_schema", "pg_catalog"])
def test_every_per_database_catalog_schema_is_classified(schema: str):
    result = _validate(f"SELECT * FROM {schema}.some_table")

    assert result.requires_system_catalog is True
    assert result.server_metadata_tables == []


@pytest.mark.parametrize("schema", ["mysql", "performance_schema", "sys"])
def test_whole_server_metadata_schemas_are_classified_apart(schema: str):
    result = _validate(f"SELECT * FROM {schema}.some_table")

    assert result.server_metadata_tables == [f"{schema}.some_table"]
    assert result.system_catalog_tables == []
    assert result.business_tables == []
    # The capability gate is the catalog capability, plus the business query
    # capability because these schemas describe the server, not this database.
    assert result.requires_system_catalog is True
    assert result.requires_server_metadata is True


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM mysql.user",
        "SELECT host, authentication_string FROM mysql.user",
        "SELECT * FROM mysql.global_priv",
        "SELECT * FROM pg_catalog.pg_authid",
        "SELECT * FROM pg_catalog.pg_shadow",
    ],
)
def test_credential_tables_are_rejected(sql: str):
    with pytest.raises(ConnectorSqlCredentialTableError) as excinfo:
        _validate(sql)

    assert excinfo.value.code == "connector.sql.credential_table_denied"
    assert excinfo.value.status_code == 400


def test_case_and_backtick_variants_are_accepted():
    result = _validate("SeLeCt `a` FrOm `Orders`.`T`")

    assert result.tables == ["Orders.T"]


def test_hash_and_block_comments_are_ignored_but_preserved_in_literals():
    result = _validate(
        "SELECT id FROM orders # trailing comment\n/* block */ WHERE note = '/* keep */' LIMIT 5",
        require_limit=False,
    )

    assert result.tables == ["orders"]
    assert "'/* keep */'" in result.sql


def test_existing_limit_is_not_duplicated_and_subquery_limit_does_not_count():
    assert _validate("SELECT * FROM t LIMIT 5").sql.endswith("LIMIT 5")
    result = _validate("SELECT * FROM (SELECT * FROM t LIMIT 5) x", max_rows=10)
    assert result.sql.endswith(") x LIMIT 10")


def test_select_without_tables_keeps_the_requested_gate():
    result = _validate("SELECT 1", max_rows=7)

    assert result.tables == []
    assert result.sql.endswith("LIMIT 7")


def test_analyze_reports_business_and_system_tables_separately():
    analysis = analyze_read_only_sql(
        "SELECT c.table_name FROM information_schema.columns c JOIN orders o ON o.id = c.ordinal_position",
        dialect="mysql",
    )

    assert analysis.system_catalog_tables == ["information_schema.columns"]
    assert analysis.business_tables == ["orders"]


# ---------------------------------------------------------------------------
# Rejected statements — each asserts the exact error code
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "error", "code"),
    [
        ("UPDATE t SET a = 1", ConnectorSqlWriteDisabledError, "connector.sql.write_disabled"),
        ("DELETE FROM t", ConnectorSqlWriteDisabledError, "connector.sql.write_disabled"),
        ("INSERT INTO t SELECT * FROM u", ConnectorSqlWriteDisabledError, "connector.sql.write_disabled"),
        ("REPLACE INTO t VALUES (1)", ConnectorSqlWriteDisabledError, "connector.sql.write_disabled"),
        ("DROP TABLE t", ConnectorSqlDdlDisabledError, "connector.sql.ddl_disabled"),
        ("CREATE TABLE t (a INT)", ConnectorSqlDdlDisabledError, "connector.sql.ddl_disabled"),
        ("ALTER TABLE t ADD COLUMN b INT", ConnectorSqlDdlDisabledError, "connector.sql.ddl_disabled"),
        ("TRUNCATE TABLE t", ConnectorSqlDdlDisabledError, "connector.sql.ddl_disabled"),
        ("CALL some_procedure()", ConnectorSqlStatementNotAllowedError, "connector.sql.statement_not_allowed"),
        ("SHOW TABLES", ConnectorSqlStatementNotAllowedError, "connector.sql.statement_not_allowed"),
        ("DESCRIBE t", ConnectorSqlStatementNotAllowedError, "connector.sql.statement_not_allowed"),
        ("EXPLAIN SELECT * FROM t", ConnectorSqlStatementNotAllowedError, "connector.sql.statement_not_allowed"),
        ("SET @a = 1", ConnectorSqlStatementNotAllowedError, "connector.sql.statement_not_allowed"),
        ("USE mysql", ConnectorSqlStatementNotAllowedError, "connector.sql.statement_not_allowed"),
        ("SELECT 1; SELECT 2", ConnectorSqlMultipleStatementsError, "connector.sql.multiple_statements"),
        ("SELECT 1; DROP TABLE t", ConnectorSqlMultipleStatementsError, "connector.sql.multiple_statements"),
        ("SELEC * FROM t", ConnectorSqlUnparseableError, "connector.sql.unparseable"),
        ("this is not sql", ConnectorSqlUnparseableError, "connector.sql.unparseable"),
        ("SELECT * FROM", ConnectorSqlUnparseableError, "connector.sql.unparseable"),
        ("SELECT * FROM t INTO OUTFILE '/tmp/x'", ConnectorSqlIntoFileError, "connector.sql.into_file"),
        ("SELECT * FROM t INTO DUMPFILE '/tmp/x'", ConnectorSqlIntoFileError, "connector.sql.into_file"),
        ("SELECT * FROM t FOR UPDATE", ConnectorSqlLockingError, "connector.sql.locking_not_allowed"),
        # ``SELECT ... INTO <table>`` creates a table (PostgreSQL / T-SQL) or
        # assigns a variable (MySQL). The AST keeps a ``Select`` root with an
        # ``Into`` child, so the write has to be caught by the node name.
        ("SELECT * INTO newtbl FROM t", ConnectorSqlWriteDisabledError, "connector.sql.write_disabled"),
        ("SELECT a INTO @var FROM t", ConnectorSqlWriteDisabledError, "connector.sql.write_disabled"),
        ("SELECT * FROM t LOCK IN SHARE MODE", ConnectorSqlLockingError, "connector.sql.locking_not_allowed"),
        ("SELECT myfunc(a) FROM t", ConnectorSqlFunctionNotAllowedError, "connector.sql.function_not_allowed"),
        ("SELECT LOAD_FILE('/etc/passwd') FROM t", ConnectorSqlFunctionNotAllowedError, "connector.sql.function_not_allowed"),
        ("SELECT SLEEP(5) FROM t", ConnectorSqlFunctionNotAllowedError, "connector.sql.function_not_allowed"),
        ("SELECT BENCHMARK(1000000, MD5('x')) FROM t", ConnectorSqlFunctionNotAllowedError, "connector.sql.function_not_allowed"),
        ("/*!50000 SELECT 1 */", ConnectorSqlExecutableCommentError, "connector.sql.executable_comment"),
        ("SELECT 1 /*!50000 UNION SELECT 2 */", ConnectorSqlExecutableCommentError, "connector.sql.executable_comment"),
    ],
)
def test_unsafe_statements_are_rejected_with_stable_codes(sql: str, error: type[ConnectorSqlSafetyError], code: str):
    with pytest.raises(error) as excinfo:
        _validate(sql)

    assert excinfo.value.code == code
    assert excinfo.value.status_code == 400


def test_blocked_table_and_schema_policy_still_applies():
    with pytest.raises(ConnectorSqlSafetyError):
        _validate("SELECT * FROM mart.payment_cards", allowed_schemas=["mart"], blocked_tables=["payment_cards"])

    with pytest.raises(ConnectorSqlSafetyError):
        _validate("SELECT * FROM other.table_name", allowed_schemas=["mart"])


def test_empty_allowlist_is_a_deny_all_posture():
    # An empty allowlist means "nothing is allowed"; it must never be read as
    # "no restriction".
    with pytest.raises(ConnectorSqlSafetyError):
        _validate("SELECT * FROM hr.secrets", allowed_schemas=[])

    with pytest.raises(ConnectorSqlSafetyError):
        _validate("SELECT * FROM hr.secrets", allowed_tables=[])

    # ``None`` keeps the dimension unconstrained.
    assert _validate("SELECT * FROM hr.secrets", allowed_schemas=None, allowed_tables=None).tables == ["hr.secrets"]


def test_mysql_optimizer_hints_are_stripped_before_parsing():
    result = _validate("SELECT /*+ SET_VAR(sort_buffer_size = 16M) */ id FROM orders")

    assert result.tables == ["orders"]


# ---------------------------------------------------------------------------
# A2: quoted / schema-qualified call targets must not reach the allowlist
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT `SLEEP`(5)",
        "SELECT `SLEEP` (5)",
        "SELECT `evil`.`pwn`(1)",
        "SELECT `db` . `pwn` (1)",
        "SELECT `pwn`(1)",
        "SELECT evil.`pwn`(1)",
        "SELECT db.pwn(1)",
        "SELECT db.`pwn`(1)",
        "SELECT `evil`.`count`(*) FROM t",
    ],
)
def test_quoted_or_qualified_function_calls_are_rejected(sql: str):
    with pytest.raises(ConnectorSqlFunctionNotAllowedError) as denied:
        _validate(sql, require_limit=False)

    assert denied.value.code == "connector.sql.function_not_allowed"


def test_quoted_allowlisted_function_name_is_still_rejected():
    # Fail closed: a quoted identifier is never accepted even when the name is
    # on the allowlist, because the guard cannot prove what the engine resolves
    # it to.
    with pytest.raises(ConnectorSqlFunctionNotAllowedError):
        _validate("SELECT `ABS`(1)", require_limit=False)

    with pytest.raises(ConnectorSqlFunctionNotAllowedError):
        _validate("SELECT `evil`.`abs`(1)", require_limit=False)


# ---------------------------------------------------------------------------
# A1: normalization must never rewrite literal contents
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'a  b' AS v",
        'SELECT "a  b" AS v',
        "SELECT `a  b` FROM t",
        "SELECT 'line1\nline2' AS v",
        'SELECT "x\ty" AS v',
        "SELECT 'it''s   spaced' AS v",
    ],
)
def test_literal_whitespace_survives_normalization(sql: str):
    result = _validate(sql, require_limit=False)

    # The guarded SQL is what actually executes, so it must match the input
    # byte-for-byte (modulo nothing: whitespace collapsing happens only outside
    # quotes).
    assert result.sql == sql


def test_normalization_only_collapses_whitespace_outside_literals():
    result = _validate("  SELECT\n\tid,\n   'a  b'\n  FROM   orders  ", require_limit=False)

    assert result.sql == "SELECT id, 'a  b' FROM orders"


# ---------------------------------------------------------------------------
# A3: an explicit huge LIMIT is shrunk to max_rows
# ---------------------------------------------------------------------------


def test_mysql_no_limit_idiom_is_capped_to_max_rows():
    result = _validate("SELECT x FROM t LIMIT 18446744073709551615", max_rows=100)

    assert result.sql == "SELECT x FROM t LIMIT 100"


def test_offset_form_limit_is_capped_without_dropping_the_offset():
    result = _validate("SELECT x FROM t LIMIT 5, 100000", max_rows=100)

    assert result.sql == "SELECT x FROM t LIMIT 5, 100"


def test_limit_within_max_rows_is_left_alone():
    result = _validate("SELECT x FROM t LIMIT 10", max_rows=100)

    assert result.sql == "SELECT x FROM t LIMIT 10"


def test_nested_huge_limit_is_capped_as_well():
    result = _validate("SELECT * FROM (SELECT * FROM t LIMIT 999999) x", max_rows=100)

    assert "LIMIT 100" in result.sql
    assert "999999" not in result.sql


def test_top_level_limit_must_be_a_numeric_constant():
    with pytest.raises(ConnectorSqlUnparseableError):
        _validate("SELECT x FROM t LIMIT @n")



def test_allow_write_and_allow_ddl_switches_are_read_at_runtime():
    # The flags are always false after policy merge; passing them explicitly
    # proves the guard consults them and still refuses writes.
    with pytest.raises(ConnectorSqlWriteDisabledError):
        analyze_read_only_sql("UPDATE t SET a = 1", dialect="mysql", allow_write=False)
    with pytest.raises(ConnectorSqlDdlDisabledError):
        analyze_read_only_sql("DROP TABLE t", dialect="mysql", allow_ddl=False)


def test_system_catalog_survives_a_business_schema_allowlist():
    """The catalog has its own capability; a business schema allowlist must not lock it out."""
    result = _validate(
        "SELECT table_name FROM information_schema.columns",
        allowed_schemas=["orders"],
    )

    assert result.system_catalog_tables == ["information_schema.columns"]
    assert result.requires_system_catalog is True


def test_a_business_schema_allowlist_still_blocks_another_schema():
    with pytest.raises(ConnectorSqlSafetyError):
        _validate("SELECT id FROM hr.secrets", allowed_schemas=["orders"])


def test_a_blocked_table_wins_over_the_catalog_exemption():
    with pytest.raises(ConnectorSqlSafetyError):
        _validate(
            "SELECT table_name FROM information_schema.columns",
            allowed_schemas=["orders"],
            blocked_tables=["information_schema.columns"],
        )
