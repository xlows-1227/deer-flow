"""Fail-closed parsing of SHOW GRANTS output."""

from __future__ import annotations

import pytest

from deerflow.connectors.privileges import assess_grant_lines


def test_safe_select_grant_is_read_only():
    result = assess_grant_lines(["GRANT SELECT ON `orders`.* TO 'ro'@'%'"])

    assert result.is_read_only is True
    assert result.write_privileges == ()
    assert result.unresolved == ()


def test_safe_table_level_wildcard_is_read_only():
    result = assess_grant_lines(
        [
            "GRANT SELECT, SHOW VIEW ON *.* TO 'ro'@'%'",
            "GRANT SELECT ON `orders`.`fact_orders` TO 'ro'@'%'",
            "GRANT USAGE ON *.* TO 'ro'@'%'",
        ]
    )

    assert result.is_read_only is True


def test_starrocks_table_syntax_is_read_only():
    result = assess_grant_lines(["GRANT SELECT ON TABLE `orders`.`t` TO 'ro'@'%'"])

    assert result.is_read_only is True


@pytest.mark.parametrize(
    ("grant", "marker"),
    [
        ("GRANT ALL PRIVILEGES ON *.* TO 'rw'@'%'", "ALL PRIVILEGES"),
        ("GRANT ALL ON `orders`.* TO 'rw'@'%'", "ALL"),
        ("GRANT INSERT ON `orders`.* TO 'rw'@'%'", "INSERT"),
        ("GRANT UPDATE, DELETE ON `orders`.* TO 'rw'@'%'", "UPDATE"),
        ("GRANT CREATE, DROP, ALTER ON `orders`.* TO 'rw'@'%'", "CREATE"),
        ("GRANT TRUNCATE ON `orders`.* TO 'rw'@'%'", "TRUNCATE"),
        ("GRANT LOAD ON `orders`.* TO 'rw'@'%'", "LOAD"),
        ("GRANT EXECUTE ON `orders`.* TO 'rw'@'%'", "EXECUTE"),
        ("GRANT CREATE TEMPORARY TABLES ON `orders`.* TO 'rw'@'%'", "CREATE TEMPORARY TABLES"),
        ("GRANT SELECT ON *.* TO 'rw'@'%' WITH GRANT OPTION", "GRANT OPTION"),
    ],
)
def test_write_privileges_are_detected(grant: str, marker: str):
    result = assess_grant_lines([grant])

    assert result.is_read_only is False
    assert marker in result.write_privileges


def test_role_grant_is_unresolved_and_fails_closed():
    result = assess_grant_lines(["GRANT 'readonly_role'@'%' TO 'u'@'%'"])

    assert result.is_read_only is False
    assert result.unresolved
    assert result.write_privileges == ()


def test_unknown_privilege_is_unresolved():
    result = assess_grant_lines(["GRANT SOMETHING_NEW ON `orders`.* TO 'u'@'%'"])

    assert result.is_read_only is False
    assert any("SOMETHING_NEW" in item for item in result.unresolved)


def test_malformed_rows_are_unresolved():
    result = assess_grant_lines(["GRANT SELECT", "not a grant statement"])

    assert result.is_read_only is False
    assert len(result.unresolved) == 2


def test_empty_grants_are_not_read_only():
    result = assess_grant_lines([])

    assert result.grants == ()
    assert result.is_read_only is False


def test_mixed_read_and_write_rows_detects_the_write():
    result = assess_grant_lines(
        [
            "GRANT SELECT ON `orders`.* TO 'u'@'%'",
            "GRANT INSERT ON `orders`.`audit` TO 'u'@'%'",
        ]
    )

    assert result.is_read_only is False
    assert result.write_privileges == ("INSERT",)


# ---------------------------------------------------------------------------
# Substring-matching regressions (the old SHOW GRANTS probe used ``in``)
# ---------------------------------------------------------------------------


def test_file_privilege_beside_select_is_write():
    result = assess_grant_lines(["GRANT SELECT, FILE ON *.* TO 'u'@'%'"])

    assert result.is_read_only is False
    assert "FILE" in result.write_privileges


def test_table_named_update_log_is_not_a_write_privilege():
    result = assess_grant_lines(["GRANT SELECT ON `update_log`.* TO 'u'@'%'"])

    assert result.is_read_only is True
    assert result.write_privileges == ()


@pytest.mark.parametrize("privilege", ["PROCESS", "LOCK TABLES", "REPLICATION SLAVE", "REPLICATION REPLICA"])
def test_elevated_privileges_are_not_read_only(privilege: str):
    result = assess_grant_lines([f"GRANT SELECT, {privilege} ON *.* TO 'u'@'%'"])

    assert result.is_read_only is False
    assert privilege in result.elevated
    assert result.write_privileges == ()
    assert result.unresolved == ()

