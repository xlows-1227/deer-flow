from deerflow.connectors.adapters.mysql import MySQLConnectorAdapter
from deerflow.connectors.schemas import ConnectorCredentialRef, ConnectorInstance


def test_mysql_adapter_builds_url_from_split_credentials():
    adapter = MySQLConnectorAdapter()
    instance = ConnectorInstance(
        id="c1",
        name="orders",
        type="mysql",
        config={"host": "mysql.local", "port": 3307, "database": "orders"},
        credential=ConnectorCredentialRef(ref="SECRET"),
    )

    url = adapter.build_url(instance, {"username": "app", "password": "pw"})

    assert url == "mysql+asyncmy://app:pw@mysql.local:3307/orders"


def test_mysql_adapter_uses_information_schema_for_introspection():
    adapter = MySQLConnectorAdapter()
    instance = ConnectorInstance(
        id="c1",
        name="orders",
        type="mysql",
        config={"host": "mysql.local", "database": "orders"},
        credential=ConnectorCredentialRef(ref="SECRET"),
    )

    sql = adapter.introspection_sql(instance)

    assert "information_schema.columns" in sql
    # The schema name is a bind parameter, never interpolated into the SQL.
    assert ":database" in sql
    assert "orders" not in sql
    assert adapter.introspection_params(instance) == {"database": "orders"}


def test_mysql_adapter_introspection_does_not_inline_the_schema_name():
    """A crafted schema name must not be able to change the statement."""
    adapter = MySQLConnectorAdapter()
    instance = ConnectorInstance(
        id="c1",
        name="orders",
        type="mysql",
        config={"host": "mysql.local", "database": "orders' OR '1'='1"},
        credential=ConnectorCredentialRef(ref="SECRET"),
    )

    sql = adapter.introspection_sql(instance)
    params = adapter.introspection_params(instance)

    assert "OR '1'='1" not in sql
    assert params["database"] == "orders' OR '1'='1"
