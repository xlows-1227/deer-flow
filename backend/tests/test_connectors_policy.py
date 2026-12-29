import pytest

from deerflow.connectors.errors import ConnectorAuthorizationError, ConnectorSqlSafetyError
from deerflow.connectors.policy import authorize_connector_action, merge_connector_policies, merge_database_policies
from deerflow.connectors.schemas import ConnectorGrant, ConnectorRuntimeContext
from deerflow.connectors.sql_safety import validate_read_only_sql


def test_merge_database_policies_takes_stricter_values():
    policy = merge_database_policies(
        {"allowed_schemas": ["mart", "public"], "blocked_tables": ["secret"], "max_rows": 10000},
        {"allowed_schemas": ["mart"], "blocked_tables": ["cards"], "max_rows": 100},
    )

    assert policy.allowed_schemas == ["mart"]
    assert policy.blocked_tables == ["cards", "secret"]
    assert policy.max_rows == 100
    assert policy.allow_write is False


def test_merge_database_policies_keeps_the_row_bound_sticky():
    # ``require_limit`` may only tighten: a narrower layer cannot switch the
    # LIMIT enforcement off.
    policy = merge_database_policies({"require_limit": True}, {"require_limit": False})

    assert policy.require_limit is True


def test_merge_database_policies_keeps_the_account_gate_sticky():
    policy = merge_database_policies({"require_read_only_account": True}, {"require_read_only_account": False})

    assert policy.require_read_only_account is True


def test_merge_database_policies_keeps_non_database_keys():
    policy = merge_connector_policies(
        {"allowed_spaces": ["kb", "ops"], "export_enabled": False, "max_documents_per_query": 20},
        {"allowed_spaces": ["kb"], "export_enabled": True, "max_documents_per_query": 5},
    )

    assert policy["allowed_spaces"] == ["kb"]
    assert policy["export_enabled"] is False
    assert policy["max_documents_per_query"] == 5


def test_empty_allowlist_intersection_stays_a_deny_all_posture():
    # A narrower layer that configures an empty allowlist must not widen the
    # effective policy back to "unrestricted".
    policy = merge_connector_policies({"allowed_schemas": ["sales"]}, {"allowed_schemas": []})

    assert policy["allowed_schemas"] == []

    merged = merge_database_policies({"allowed_schemas": ["sales"]}, {"allowed_schemas": []})

    assert merged.allowed_schemas == []

    with pytest.raises(ConnectorSqlSafetyError):
        validate_read_only_sql(
            "SELECT * FROM hr.secrets",
            policy=merged,
            dialect="postgres",
        )


def test_merge_database_policies_lets_a_larger_row_ceiling_win():
    # The model default is a fallback, not a ceiling: an explicit larger
    # ``max_rows`` (e.g. the platform-wide policy) must not be capped back to
    # 10000 by the merge.
    policy = merge_database_policies({"max_rows": 50000}, {"allowed_schemas": ["mart"]})

    assert policy.max_rows == 50000


def test_merge_database_policies_still_keeps_the_narrowest_row_ceiling():
    policy = merge_database_policies({"max_rows": 50000}, {"max_rows": 1000})

    assert policy.max_rows == 1000


def test_merge_database_policies_has_no_multi_statement_switch():
    # The SQL guard only ever allows a single statement, so the policy model
    # must not expose a switch that nothing reads.
    policy = merge_database_policies({"allow_multi_statement": True})

    assert "allow_multi_statement" not in policy.model_dump()
    assert not hasattr(policy, "allow_multi_statement")



    decision = authorize_connector_action(
        connector_policy={},
        grants=[],
        context=ConnectorRuntimeContext(user_id="u1"),
        capability="database.query",
        owner_id="u1",
    )

    assert decision.allow is True
    assert decision.reason == "connector owner matched"
    assert isinstance(decision.effective_policy, dict)


def test_published_runtime_owner_is_limited_to_release_connector_capability():
    context = ConnectorRuntimeContext(
        user_id="owner",
        connector_capabilities={"conn-1": ["database.query"]},
    )

    decision = authorize_connector_action(
        connector_id="conn-1",
        connector_policy={},
        grants=[],
        context=context,
        capability="database.query",
        owner_id="owner",
    )
    assert decision.allow is True

    with pytest.raises(ConnectorAuthorizationError):
        authorize_connector_action(
            connector_id="conn-1",
            connector_policy={},
            grants=[],
            context=context,
            capability="database.schema.inspect",
            owner_id="owner",
        )


def test_authorize_non_database_policy_does_not_require_database_shape():
    decision = authorize_connector_action(
        connector_policy={"allowed_spaces": ["product_kb"], "max_documents_per_query": 20},
        grants=[ConnectorGrant(id="g1", connector_id="c1", subject_type="skill", subject_id="doc-reader", capabilities=["document.read"])],
        context=ConnectorRuntimeContext(skill_name="doc-reader"),
        capability="document.read",
    )

    assert decision.effective_policy["allowed_spaces"] == ["product_kb"]
    assert decision.effective_policy["max_documents_per_query"] == 20


def test_authorize_denies_without_matching_grant():
    with pytest.raises(ConnectorAuthorizationError):
        authorize_connector_action(
            connector_policy={},
            grants=[ConnectorGrant(id="g1", connector_id="c1", subject_type="skill", subject_id="analysis", capabilities=["database.query"])],
            context=ConnectorRuntimeContext(skill_name="other"),
            capability="database.query",
        )
