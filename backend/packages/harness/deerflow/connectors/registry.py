from __future__ import annotations

from copy import deepcopy

from deerflow.connectors.errors import ConnectorValidationError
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
    ConnectorCapabilityDefinition,
    ConnectorTypeDefinition,
)

# Display names for the ``category`` grouping field, in every locale the UI
# supports. Kept separate from the per-capability catalog so labels stay
# consistent across capabilities in the same group. Wording is deliberately
# non-technical: the Studio is configured by people who are not DBAs.
CAPABILITY_CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "list": {"zh-CN": "有哪些数据库", "en-US": "Which databases"},
    "query": {"zh-CN": "查业务数据", "en-US": "Business data"},
    "schema": {"zh-CN": "看表结构", "en-US": "Table structure"},
    "export": {"zh-CN": "结果导出", "en-US": "Result export"},
    "connect": {"zh-CN": "连接测试", "en-US": "Connection test"},
    "api": {"zh-CN": "其他", "en-US": "Other"},
    "generic": {"zh-CN": "高危能力", "en-US": "High-risk"},
    "custom": {"zh-CN": "其他", "en-US": "Other"},
}


def category_labels(category: str) -> dict[str, str]:
    """Return a copy of the localized labels for one capability group."""
    return dict(CAPABILITY_CATEGORY_LABELS.get(category, {"zh-CN": category, "en-US": category}))


# Single source of truth for capability metadata. The API exposes this through
# ``/api/connector-types`` (``capability_definitions``) so the frontend does not
# hardcode labels. ``default_granted=False`` means ownership alone never grants
# the capability; an explicit grant (or published-release grant) is required.
CAPABILITY_CATALOG: dict[str, ConnectorCapabilityDefinition] = {
    CONNECTOR_LIST: ConnectorCapabilityDefinition(
        name=CONNECTOR_LIST,
        display_name={
            "zh-CN": "有哪些数据库",
            "en-US": "Which databases",
        },
        description={
            "zh-CN": "可以看到这个 Agent 能连哪几个数据库，以及它们的名字。",
            "en-US": "See which databases this Agent can connect to, and what they are called.",
        },
        category="list",
        default_granted=True,
        risk="low",
    ),
    DATABASE_QUERY: ConnectorCapabilityDefinition(
        name=DATABASE_QUERY,
        display_name={
            "zh-CN": "查业务数据",
            "en-US": "Query business data",
        },
        description={
            "zh-CN": "可以查表里的数据，只能看，不能改也不能删。",
            "en-US": "View the data in tables. Read-only: nothing can be changed or deleted.",
        },
        category="query",
        default_granted=True,
        risk="medium",
    ),
    DATABASE_QUERY_SYSTEM_CATALOG: ConnectorCapabilityDefinition(
        name=DATABASE_QUERY_SYSTEM_CATALOG,
        display_name={
            "zh-CN": "摸清整个数据库的家底",
            "en-US": "Map the whole database",
        },
        description={
            "zh-CN": "能看到所有库和表的名字、字段清单。一般不涉及业务数据，但等于把数据库全貌交出去。",
            "en-US": "See every database and table name plus column lists. Usually no business data, but it hands over the full picture of the database.",
        },
        category="query",
        default_granted=True,
        risk="high",
    ),
    DATABASE_TABLE_SAMPLE: ConnectorCapabilityDefinition(
        name=DATABASE_TABLE_SAMPLE,
        display_name={
            "zh-CN": "试看几行表数据",
            "en-US": "Preview a few rows",
        },
        description={
            "zh-CN": "只抽取单张表的少量样例行（只读，固定加 LIMIT）。它包含在“查业务数据”里，单独勾选时不会放开任意 SELECT。",
            "en-US": "Pull a small sample of rows from one table (read-only, always LIMITed). It is covered by \"Query business data\"; granting it alone does not open arbitrary SELECTs.",
        },
        category="query",
        # Deliberately not implied by ownership: the narrow capability must be
        # granted on purpose when the goal is sampling only.
        default_granted=False,
        risk="medium",
    ),
    DATABASE_SCHEMA_INSPECT: ConnectorCapabilityDefinition(
        name=DATABASE_SCHEMA_INSPECT,
        display_name={
            "zh-CN": "看表里有哪些字段",
            "en-US": "See table columns",
        },
        description={
            "zh-CN": "知道每张表有哪些列、什么类型、什么含义。",
            "en-US": "Know which columns each table has, their types, and what they mean.",
        },
        category="schema",
        default_granted=True,
        risk="low",
    ),
    DATABASE_EXPORT_RESULT: ConnectorCapabilityDefinition(
        name=DATABASE_EXPORT_RESULT,
        display_name={
            "zh-CN": "把结果存成文件",
            "en-US": "Save results to a file",
        },
        description={
            "zh-CN": "查出来的数据可以保存成表格供下载，而不只是在对话里看。",
            "en-US": "Query results can be saved as a downloadable spreadsheet instead of only being read in the chat.",
        },
        category="export",
        default_granted=True,
        risk="high",
    ),
    DATABASE_CONNECT_TEST: ConnectorCapabilityDefinition(
        name=DATABASE_CONNECT_TEST,
        display_name={
            "zh-CN": "试一试能不能连上",
            "en-US": "Test the connection",
        },
        description={
            "zh-CN": "只测连接通不通，不读取任何数据。",
            "en-US": "Only checks whether the connection works; it reads no data.",
        },
        category="connect",
        default_granted=True,
        risk="low",
    ),
    ONEDATA_LIST_APIS: ConnectorCapabilityDefinition(
        name=ONEDATA_LIST_APIS,
        display_name={
            "zh-CN": "有哪些取数接口",
            "en-US": "Available data APIs",
        },
        description={
            "zh-CN": "列出 OneData 上可用的数据接口。",
            "en-US": "List the data APIs available on OneData.",
        },
        category="api",
        default_granted=True,
        risk="low",
    ),
    ONEDATA_GET_PARAMS: ConnectorCapabilityDefinition(
        name=ONEDATA_GET_PARAMS,
        display_name={
            "zh-CN": "看接口要填什么参数",
            "en-US": "See API parameters",
        },
        description={
            "zh-CN": "查看某个接口需要哪些参数、什么格式。",
            "en-US": "See which parameters an API needs and in what format.",
        },
        category="api",
        default_granted=True,
        risk="low",
    ),
    ONEDATA_CALL_API: ConnectorCapabilityDefinition(
        name=ONEDATA_CALL_API,
        display_name={
            "zh-CN": "调 OneData 取数",
            "en-US": "Call OneData for data",
        },
        description={
            "zh-CN": "按参数调用 OneData 接口拿数据。",
            "en-US": "Call a OneData API with parameters to fetch data.",
        },
        category="api",
        default_granted=True,
        risk="high",
    ),
    CONNECTOR_ACTION_GENERIC: ConnectorCapabilityDefinition(
        name=CONNECTOR_ACTION_GENERIC,
        display_name={
            "zh-CN": "一个什么都能调的通道",
            "en-US": "An open channel to everything",
        },
        description={
            "zh-CN": "开了以后，上面没有单独开放的功能也可能被调用。范围最大、最容易越权。",
            "en-US": "Once enabled, capabilities that are not individually opened above may still be callable. Broadest scope and easiest to over-grant.",
        },
        category="generic",
        default_granted=False,
        risk="high",
    ),
}


for _capability in CAPABILITY_CATALOG.values():
    _capability.category_label = category_labels(_capability.category)


def get_capability_definition(name: str) -> ConnectorCapabilityDefinition | None:
    return CAPABILITY_CATALOG.get(name)


class ConnectorRegistry:
    def __init__(self) -> None:
        self._types: dict[str, ConnectorTypeDefinition] = {}

    def register(self, definition: ConnectorTypeDefinition) -> None:
        # Attach capability metadata from the catalog so API consumers get the
        # authoritative label/risk/default-granted information with the type.
        definitions: list[ConnectorCapabilityDefinition] = []
        for capability in definition.capabilities:
            metadata = CAPABILITY_CATALOG.get(capability)
            if metadata is None:
                # Custom connector types may declare capabilities the built-in
                # catalog does not know yet. Keep the extension point working
                # while still exposing metadata to the frontend.
                metadata = ConnectorCapabilityDefinition(
                    name=capability,
                    display_name={"zh-CN": capability, "en-US": capability},
                    description={"zh-CN": "", "en-US": ""},
                    category="custom",
                    category_label=category_labels("custom"),
                    default_granted=True,
                    risk="medium",
                )
            definitions.append(metadata.model_copy(deep=True))
        definition.capability_definitions = definitions
        self._types[definition.type] = definition

    def get(self, type_name: str) -> ConnectorTypeDefinition:
        try:
            return self._types[type_name]
        except KeyError as exc:
            raise ConnectorValidationError(f"Unknown connector type: {type_name}") from exc

    def list(self) -> list[ConnectorTypeDefinition]:
        return sorted(self._types.values(), key=lambda item: item.type)

    def validate_config(self, type_name: str, config: dict) -> dict:
        definition = self.get(type_name)
        result = deepcopy(config)
        for key, spec in definition.config_schema.items():
            required = bool(spec.get("required", False))
            if key not in result:
                if "default" in spec:
                    result[key] = spec["default"]
                elif required:
                    raise ConnectorValidationError(f"Missing required connector config field: {key}")
            if key in result and "enum" in spec and result[key] not in spec["enum"]:
                choices = ", ".join(str(item) for item in spec["enum"])
                raise ConnectorValidationError(f"Invalid connector config field {key}: expected one of {choices}")
        return result


def _database_config_schema(*, default_port: int, port_name: str = "port") -> dict:
    return {
        "host": {"type": "string", "required": True},
        port_name: {"type": "integer", "default": default_port},
        "database": {"type": "string", "required": True},
        "ssl": {"type": "boolean", "default": False},
    }


def _build_default_registry() -> ConnectorRegistry:
    registry = ConnectorRegistry()
    database_capabilities = [
        CONNECTOR_LIST,
        DATABASE_QUERY,
        DATABASE_QUERY_SYSTEM_CATALOG,
        DATABASE_TABLE_SAMPLE,
        DATABASE_SCHEMA_INSPECT,
        DATABASE_EXPORT_RESULT,
        DATABASE_CONNECT_TEST,
        CONNECTOR_ACTION_GENERIC,
    ]
    default_policy = {
        "mode": "read_only",
        "allow_write": False,
        "allow_ddl": False,
        # ``max_rows`` and ``statement_timeout_ms`` are owned by the
        # platform-level policy (``connectors.default_policy.database``): the
        # row/timeout ceilings are a deployment-wide knob, and a type-level
        # default would cap a larger platform value again.
        "require_limit": True,
        "require_read_only_account": False,
    }
    # StarRocks has no transaction-level read-only mode
    # (``transaction_read_only`` is a documented no-op), and its
    # ``read_only_session_statements()`` is therefore empty. The AST guard alone
    # cannot stop a stored function inside an otherwise read-only SELECT, so the
    # only real guarantee left is the account. Defaulting the gate to ON is the
    # fail-closed choice: the worst case is a connector that refuses to run until
    # a SELECT-only account is configured, whereas defaulting it OFF silently
    # ships a connector with no database-level read-only guarantee at all.
    # ``require_read_only_account`` merges sticky-OR, so a narrower grant cannot
    # turn it back off.
    account_privileges_default_policy = {
        **default_policy,
        "require_read_only_account": True,
    }
    credential_schema = {
        "url": {"type": "secret", "required": False},
        "username": {"type": "string", "required": False},
        "password": {"type": "secret", "required": False},
    }
    registry.register(
        ConnectorTypeDefinition(
            type="mysql",
            category="database",
            display_name="MySQL",
            adapter="deerflow.connectors.adapters.mysql:MySQLConnectorAdapter",
            auth_modes=["connection_url", "password"],
            capabilities=database_capabilities,
            read_only_enforcement="session_transaction",
            config_schema=_database_config_schema(default_port=3306),
            credential_schema=credential_schema,
            default_policy=default_policy,
        )
    )
    registry.register(
        ConnectorTypeDefinition(
            type="starrocks",
            category="database",
            display_name="StarRocks",
            adapter="deerflow.connectors.adapters.starrocks:StarRocksConnectorAdapter",
            auth_modes=["connection_url", "password"],
            capabilities=database_capabilities,
            read_only_enforcement="account_privileges",
            config_schema=_database_config_schema(default_port=9030, port_name="query_port"),
            credential_schema=credential_schema,
            default_policy=account_privileges_default_policy,
        )
    )
    registry.register(
        ConnectorTypeDefinition(
            type="onedata",
            category="api",
            display_name="OneData",
            adapter="deerflow.connectors.adapters.onedata:OneDataConnectorAdapter",
            auth_modes=["password"],
            capabilities=[
                CONNECTOR_LIST,
                ONEDATA_LIST_APIS,
                ONEDATA_GET_PARAMS,
                ONEDATA_CALL_API,
                CONNECTOR_ACTION_GENERIC,
            ],
            config_schema={
                "auth_mode": {
                    "type": "string",
                    "default": "legacy_raw",
                    "enum": ["legacy_raw", "hmac_sha256"],
                },
                "response_mode": {
                    "type": "string",
                    "default": "raw",
                    "enum": ["raw", "strict"],
                },
            },
            credential_schema={
                "secretId": {"type": "string", "required": True},
                "secretKey": {"type": "secret", "required": True},
            },
            default_policy={"request_timeout_ms": 30000},
        )
    )
    return registry


_registry = _build_default_registry()


def get_connector_registry() -> ConnectorRegistry:
    return _registry
