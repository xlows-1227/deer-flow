import pytest

from deerflow.connectors.errors import ConnectorSqlSafetyError
from deerflow.connectors.schemas import DatabasePolicy
from deerflow.connectors.sql_safety import validate_read_only_sql


def test_read_only_sql_adds_limit_and_extracts_tables():
    result = validate_read_only_sql(
        "select * from orders.fact_orders",
        policy=DatabasePolicy(allowed_schemas=["orders"], max_rows=50),
        dialect="mysql",
    )

    assert result.sql.endswith("LIMIT 50")
    assert result.tables == ["orders.fact_orders"]
    assert result.sql_hash.startswith("sha256:")


@pytest.mark.parametrize("sql", ["delete from t", "drop table t", "show tables", "select * from a; select * from b"])
def test_read_only_sql_rejects_unsafe_sql(sql):
    with pytest.raises(ConnectorSqlSafetyError):
        validate_read_only_sql(sql, policy=DatabasePolicy(), dialect="starrocks")


def test_read_only_sql_rejects_blocked_table():
    with pytest.raises(ConnectorSqlSafetyError):
        validate_read_only_sql(
            "select * from mart.payment_cards limit 10",
            policy=DatabasePolicy(allowed_schemas=["mart"], blocked_tables=["payment_cards"]),
            dialect="mysql",
        )


def test_read_only_sql_strips_line_and_block_comments():
    result = validate_read_only_sql(
        """
        -- monthly portal metrics
        SELECT
          visit_cnt, /* total */
          self_solve_rate
        FROM dws_suwen_portal_total_num_count
        WHERE dt BETWEEN '2026-06-01' AND '2026-06-30' -- june
        LIMIT 10
        """,
        policy=DatabasePolicy(require_limit=False),
        dialect="mysql",
    )

    assert "--" not in result.sql
    assert "/*" not in result.sql
    assert "*/" not in result.sql
    assert "monthly portal metrics" not in result.sql
    assert "SELECT visit_cnt, self_solve_rate FROM dws_suwen_portal_total_num_count" in result.sql
    assert "WHERE dt BETWEEN '2026-06-01' AND '2026-06-30' LIMIT 10" in result.sql


def test_read_only_sql_preserves_comment_like_text_inside_string_literals():
    result = validate_read_only_sql(
        "SELECT * FROM notes WHERE body = 'has -- dashes /* and block */ #hash' LIMIT 5",
        policy=DatabasePolicy(require_limit=False),
        dialect="mysql",
    )

    assert result.sql == "SELECT * FROM notes WHERE body = 'has -- dashes /* and block */ #hash' LIMIT 5"


def test_read_only_sql_strips_hash_comments():
    result = validate_read_only_sql(
        "SELECT id FROM orders # trailing comment\nWHERE status = 'open' LIMIT 5",
        policy=DatabasePolicy(require_limit=False),
        dialect="mysql",
    )

    assert "#" not in result.sql
    assert "trailing comment" not in result.sql
    assert result.sql == "SELECT id FROM orders WHERE status = 'open' LIMIT 5"


@pytest.mark.parametrize("sql", ["SELECT ':foo'", "SELECT 'x:abc' AS v", "SELECT * FROM t WHERE note = 'a: b'"])
def test_literals_that_look_like_bind_parameters_pass_the_guard(sql: str):
    # The guard must keep such a literal verbatim: the adapter executes it with
    # ``exec_driver_sql``, so ``:foo`` is data, not a bind parameter.
    result = validate_read_only_sql(sql, policy=DatabasePolicy(require_limit=False), dialect="mysql")

    assert result.sql == sql


def test_literal_internal_whitespace_is_not_normalized_away():
    result = validate_read_only_sql("SELECT 'a  b'", policy=DatabasePolicy(require_limit=False), dialect="mysql")

    assert result.sql == "SELECT 'a  b'"


# ── audit preview redaction (A-14) ───────────────────────────────────────────


def test_redacted_sql_preview_masks_string_literals():
    from deerflow.connectors.sql_safety import redacted_sql_preview

    preview = redacted_sql_preview("SELECT * FROM users WHERE email = 'alice@example.com'")

    assert "alice@example.com" not in preview
    assert "SELECT" in preview
    assert "users" in preview


def test_audit_preview_does_not_keep_caller_values():
    """The audit trail must not keep SQL literals verbatim (A-14)."""
    from deerflow.connectors.sql_safety import analyze_read_only_sql, finalize_read_only_sql
    from deerflow.connectors.schemas import DatabasePolicy

    analysis = analyze_read_only_sql(
        "SELECT id FROM users WHERE email = 'alice@example.com' LIMIT 10",
        dialect="postgresql",
    )
    policy = DatabasePolicy(max_rows=100, require_limit=False)
    safety = finalize_read_only_sql(analysis, policy=policy)

    assert "alice@example.com" not in safety.normalized_preview
    assert "alice@example.com" in safety.sql
