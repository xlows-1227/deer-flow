# Connector Platform

DeerFlow connectors are managed external resources. A connector stores metadata, policy, grant, health, cached resources, and a secret reference. It does not expose raw credentials to prompts, tools, audit logs, or API responses.

## Version 1 Scope

Supported connector types:

- `mysql` / `starrocks` — read-only database analysis
- `onedata` — OneData agent APIs (`list_apis` / `get_params` / `call_api`)

Only connector types listed in `connectors.enabled_types` can be discovered, created, enabled, tested, or used at runtime.

The platform shape is intentionally generic. Database logic lives in database adapters; registry, secret resolution, grants, policy, audit, API, and runtime tools are connector-type neutral so later document, HTTP/OpenAPI, object storage, or BI connectors can reuse the same control plane.

## Capabilities

Capabilities are enforced, not decorative. The registry exposes
`capability_definitions` on `GET /api/connector-types` so the frontend renders
labels/risk/default-granted from the backend instead of hardcoding them.

Database connectors (`mysql` / `starrocks`):

| Capability | Meaning |
| --- | --- |
| `connector.list` | Discover/list the connector |
| `database.query` | Read-only `SELECT` over business tables; also authorizes `sample_database_table` |
| `database.query.system_catalog` | Read-only `SELECT` over `information_schema`, `mysql`, `performance_schema`, `pg_catalog`, `sys` |
| `database.schema.inspect` | Read cached/introspected schema metadata |
| `database.export.result` | Spill oversized results to the thread workspace |
| `database.connect.test` | Test a saved connection |
| `connector.action.generic` | Generic adapter call; **not granted by default**, requires an explicit grant |

OneData connectors: `connector.list`, `onedata.list_apis`,
`onedata.get_params`, `onedata.call_api`, `connector.action.generic`.

Notes:

- `database.query` and `database.schema.inspect` still exist, so existing grants
  and Skills keep working.
- `database.table.sample` stays a narrow capability of its own: it authorizes
  sampling a table (`sample_database_table` is a `SELECT * FROM schema.table
  LIMIT n` with identifier checks) and nothing else. A `database.query` grant
  covers it, so existing grants and Skills keep working; a grant that names
  only `database.table.sample` does **not** authorize an arbitrary business
  data `SELECT` (`capability_covers` in `deerflow/connectors/schemas.py`).
- A query that references only system catalogs needs
  `database.query.system_catalog`; a query that references business tables needs
  `database.query`. A query that touches both needs both.
- `POST /api/connectors/{id}/test` requires `database.connect.test`, and
  `GET /api/connectors/{id}/schema` requires `database.schema.inspect`.
- `call_connector_action` only accepts capabilities declared by the connector
  type; internal gates (`connector.list`, `database.export.result`,
  `database.connect.test`, `database.query.system_catalog`) are not directly
  callable.
- Published Agents fail closed: a capability missing from the release's
  `agent_release_connector_grants` snapshot is denied with an actionable Chinese
  error naming the missing capability. There is no automatic migration; edit the
  draft in Studio and republish.
- `allow_write` and `allow_ddl` are read by the SQL guard and are always forced
  to `false` by policy merge, so they act as an extra explicit rejection layer.
- `pii_policy` is **not implemented** and has been removed from `DatabasePolicy`
  and the registry defaults; do not rely on it.

## Configuration

```yaml
connectors:
  enabled: true
  enabled_types:
    - mysql
    - starrocks
    - onedata
  secret_store:
    provider: env
  default_policy:
    database:
      mode: read_only
      max_rows: 10000
      statement_timeout_ms: 30000
      require_limit: true
```

With `provider: env`, create connector instances with `credential.ref` pointing to an environment variable name. Example:

```env
PROD_ORDERS_MYSQL_URL=mysql+asyncmy://readonly:password@mysql.internal:3306/orders
ADS_STARROCKS_URL=mysql+asyncmy://readonly:password@starrocks-fe.internal:9030/ads
```

> [!IMPORTANT]
> If you create database connectors with inline username/password credentials, set `DEERFLOW_CONNECTOR_KEY` in the backend environment before creating connectors. This Fernet key encrypts inline connector passwords at rest. Without it, DeerFlow falls back to a development-only fixed key, which is not safe for production.
>
> Generate a key:
>
> ```bash
> python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
> ```
>
> Set it in `.env` or the backend runtime environment:
>
> ```env
> DEERFLOW_CONNECTOR_KEY=your-generated-fernet-key
> ```
>
> Keep this key out of source control and shared logs. If you change it after creating inline connectors, existing encrypted passwords cannot be decrypted with the new key; re-enter the connector passwords or run a credential migration. Connectors that use `credential.ref` to point at environment variables do not store inline passwords, so `DEERFLOW_CONNECTOR_KEY` is specifically required for inline credential storage.


## OneData

Configure the discovery base URL in the backend environment:

```env
ONEDATA_API_BASE_URL=http://share-onedata-api-ent4.prd.yumc.local/v1
```

Create an `onedata` connector with inline `secretId` / `secretKey` (stored as credential username/password). Two connector options control deployed-version compatibility:

- `auth_mode`: `legacy_raw` (default, sends the raw `secretKey` as `sign`) or `hmac_sha256` (builds the sorted OneData canonical string and sends its Base64 HMAC-SHA256 signature).
- `response_mode`: `raw` (default, returns HTTP-200 business payloads unchanged) or `strict` (turns non-success `status` values into recoverable connector errors). Strict mode accepts `-9999800`, `0`, and `200` as success values.

Both options are available in the connector settings form. Existing connectors with an empty `config` keep the legacy defaults. Runtime:

1. `call_connector_action` + `onedata.list_apis`
2. `get_onedata_api_params` with the returned numeric `api_id`
3. `call_onedata_api` with `api_id` and `param_data`; the adapter resolves the URL automatically

The generic `call_connector_action` remains compatible with `onedata.get_params` and `onedata.call_api`. It accepts `apiId` / `api_id`, `callUrl` / `calUrl` / `call_url`, `paramData` / `param_data`, and camelCase or snake_case paging fields. It normalizes deployed `callUrl` / legacy `calUrl` discovery fields and can resolve the business URL automatically when an API id is supplied. `pageSize` and `pageNum` must be supplied together.

Discovery responses are treated as successful when their JSON `code` is either the legacy OneData code `-9999800` or the HTTP-style code `200`. In both cases, `list_apis` returns the response `result` as `apis` instead of treating a successful HTTP response as a connector health error.

Business calls POST directly to the resolved business URL. Field encryption/decryption is not implemented.

### Local mock (downstream unavailable)

When the real OneData discovery/business APIs are not reachable, start a local mock from `backend/`:

```bash
# Local `make dev` (Gateway on host):
PYTHONPATH=. uv run python scripts/mock_onedata_server.py

# Docker Compose Gateway (container must reach host mock):
PYTHONPATH=. uv run python scripts/mock_onedata_server.py \
  --public-base http://host.docker.internal:18087
```

Then set in `.env` (and restart Gateway so it reloads env):

```env
# Local Gateway:
# ONEDATA_API_BASE_URL=http://127.0.0.1:18087/v1

# Docker Compose Gateway:
ONEDATA_API_BASE_URL=http://host.docker.internal:18087/v1
```

Use connector credentials `secretId=mock-secret-id` and `secretKey=mock-secret-key`. The mock exposes two sample APIs (`1001` sales, `1002` store info); `get_params` returns `calUrl` pointing back at the same process. `--public-base` must match the URL Gateway can reach, otherwise business `call_api` will fail the same way as discovery.

## API

Connector type discovery:

```http
GET /api/connector-types
GET /api/connector-types/mysql
GET /api/connector-types/starrocks
```

Connector management:

```http
POST /api/connectors
GET /api/connectors
GET /api/connectors/{connector_id}
PATCH /api/connectors/{connector_id}
DELETE /api/connectors/{connector_id}
POST /api/connectors/{connector_id}/enable
POST /api/connectors/{connector_id}/disable
```

Management responses omit the `credential` field. The API accepts a credential reference during create/update, stores the reference, and never echoes env var names, tokens, passwords, or connection URLs back to the caller.

Runtime operations:

```http
POST /api/connectors/{connector_id}/test
POST /api/connectors/{connector_id}/introspect
GET /api/connectors/{connector_id}/schema
POST /api/connectors/{connector_id}/query
POST /api/connectors/{connector_id}/sample
```

Grants and audit:

```http
POST /api/connectors/{connector_id}/grants
GET /api/connectors/{connector_id}/grants
PATCH /api/connectors/{connector_id}/grants/{grant_id}
DELETE /api/connectors/{connector_id}/grants/{grant_id}
GET /api/connectors/{connector_id}/audit
GET /api/connector-audit
```

## Runtime Tools

When `connectors.enabled` is true, DeerFlow exposes:

- `list_connectors`
- `inspect_connector`
- `query_database`
- `sample_database_table`
- `call_connector_action`

These tools return only safe summaries and structured results. They never return host details, usernames, passwords, tokens, or full connection URLs.

`call_connector_action` is the generic extension point for future connector categories. It still goes through connector grants, policy merge, secret resolution, adapter execution, and audit logging. Database query/schema-inspect capabilities are automatically routed back through the dedicated database safety paths. The capability must be declared by the connector type; arbitrary caller-supplied capability strings are rejected, and `connector.action.generic` requires an explicit grant. A legacy `database.table.sample` call is accepted and routed to `sample_database_table`, which authorizes the narrow `database.table.sample` capability.

## SQL Safety

Database connectors are read-only. SQL is validated with an AST parser
(`sqlglot`, a harness dependency), not with keyword matching:

- exactly one `SELECT` statement is allowed; multi-statement input is rejected;
- any SQL the parser cannot understand is rejected (fail-closed);
- table references are taken from the AST, including subqueries, CTE expansion,
  and joins; CTE aliases are not mistaken for physical tables;
- MySQL executable comments (`/*!50000 ... */`) are rejected before parsing,
  because parsers treat them as comments while MySQL executes them;
- `SELECT ... INTO OUTFILE`, `SELECT ... INTO DUMPFILE`, `FOR UPDATE`, and
  `LOCK IN SHARE MODE` are rejected explicitly;
- function calls must be on a read-only allowlist (`COUNT`, `SUM`, `AVG`,
  `COALESCE`, `IFNULL`, `CAST`, common string/date/JSON functions, window
  functions, ...). Unknown/UDF calls such as `myfunc()` are rejected so a stored
  function body cannot perform DML; side-effecting built-ins (`LOAD_FILE`,
  `SLEEP`, `BENCHMARK`, `GET_LOCK`, ...) are never allowed. The call target must
  be a plain identifier: a quoted name (`` `SLEEP`(5) ``, `` `pwn`(1) ``) or a
  schema-qualified call (`evil.pwn(1)`, `` `evil`.`pwn`(1) ``) is rejected with
  `connector.sql.function_not_allowed`, because `sqlglot` drops backticks and the
  qualifier from the AST;
- `INSERT` / `UPDATE` / `DELETE` / `MERGE` are rejected with
  `connector.sql.write_disabled` (`allow_write=false`), and DDL with
  `connector.sql.ddl_disabled` (`allow_ddl=false`);
- blocked tables and schema/table allowlists are still applied.

Stable error codes (HTTP 400): `connector.sql.unparseable`,
`connector.sql.multiple_statements`, `connector.sql.statement_not_allowed`,
`connector.sql.write_disabled`, `connector.sql.ddl_disabled`,
`connector.sql.executable_comment`, `connector.sql.into_file`,
`connector.sql.locking_not_allowed`, `connector.sql.function_not_allowed`,
`connector.sql.read_only_session_failed`,
`connector.sql.read_only_account_not_read_only`,
`connector.sql.read_only_privileges_unparseable`.

Queries are bounded by `max_rows`, `statement_timeout_ms`, and result truncation
rules. When a top-level `LIMIT` is missing one is appended; a `LIMIT` that only
exists inside a subquery does not count. An explicit oversized `LIMIT` (including
MySQL's "no limit" idiom `LIMIT 18446744073709551615`) is shrunk to `max_rows` by
the AST guard, and a top-level `LIMIT` that is not a numeric constant is rejected.
`require_limit` only ever tightens: the policy merge is sticky-OR, so no instance
or grant override can switch the row bound off.

Before validation/execution, SQL comments are stripped (`--`, `#`, `/* ... */`)
while preserving comment-like text inside quoted string/identifier literals.
Whitespace is collapsed only outside quotes, so a literal such as `'a  b'` reaches
the database byte-for-byte unchanged.

### Read-only enforcement per engine

The SQL guard is the primary control for every database connector. The
transaction/account layer is defence in depth and depends on engine capability,
declared as `read_only_enforcement` on the connector type:

| Engine | `read_only_enforcement` | Query-time behaviour |
| --- | --- | --- |
| `mysql` | `session_transaction` | Executes `SET SESSION TRANSACTION READ ONLY` and commits before the `SELECT`. If the statement fails, the query is rejected with `connector.sql.read_only_session_failed`. |
| `starrocks` | `account_privileges` | Does **not** execute `SET SESSION TRANSACTION READ ONLY` (StarRocks does not support it; its `transaction_read_only` variable is a documented no-op). The SQL guard remains the primary control, so the account-level gate defaults to **on** for this engine (`require_read_only_account: true`). |

### Read-only account gate

`require_read_only_account` requires the database account itself to be read-only.
The default is the safest posture of the merged layers: `false` for engines with
a real read-only session (`mysql`), `true` for `account_privileges` engines
(`starrocks`), where the account is the only database-level guarantee. The merge
is sticky-OR, so the switch can be turned on but never off from a narrower
instance/grant layer.

When enabled, every query runs `SHOW GRANTS` (falling back to
`SHOW GRANTS FOR CURRENT_USER`) before the `SELECT`:

- any write privilege (`INSERT`/`UPDATE`/`DELETE`/`CREATE`/`DROP`/`ALTER`/
  `TRUNCATE`/`LOAD`/`FILE`/`GRANT OPTION`/`ALL PRIVILEGES`/...) → rejected with
  `connector.sql.read_only_account_not_read_only`;
- an "elevated" privilege (`PROCESS` exposes other sessions' SQL, `LOCK TABLES`
  can block production writers, `REPLICATION SLAVE`/`REPLICATION REPLICA` can read
  the binlog) → rejected with the same code;
- role grant, unknown privilege, empty output, or `SHOW GRANTS` failure →
  rejected with `connector.sql.read_only_privileges_unparseable` (fail-closed).

The parser is shared with the connection-test probe (`privileges.assess_grant_lines`),
so `GRANT SELECT, FILE ON *.*` counts as writable while a grant on a table that
happens to be named `update_log` counts as read-only.

There is **no cache**: the check runs on every query, so a DBA revoking
privileges takes effect on the next query. This costs one extra round trip per
query and is only paid when the switch is on.

When the switch is off (MySQL default), a writable account may still run `SELECT`;
the connection test reports `write_access: granted` plus a plain-language hint and
does not block queries or saving.

### Connection test privilege report

`test()` reports:

- `read_only_enforcement`: `session_transaction` (the engine supports a
  transaction-level read-only mode) or `account_privileges` (the account itself
  is the only guarantee);
- `read_only_enforced`: `true` when a transaction-level guarantee was verified,
  `false` when it failed, `null` when the engine has no transaction-level
  guarantee and `require_read_only_account` is off;
- `account_privileges.write_access`: `granted`, `read_only`, or `unknown`;
- a `message` hint such as "该连接使用的是读写账号，语句层已将操作限制为只读。"

The privilege report is advisory unless `require_read_only_account` is enabled;
it never blocks saving a connector.

## Skill Requirements

Skills can declare connector capability requirements without naming a concrete connector or secret:

```yaml
requires:
  connectors:
    - capability: database.query
      purpose: Analyze order, revenue, and fulfillment metrics
```

At runtime, the agent still discovers concrete connectors through `list_connectors` based on the current user, skill, agent, and thread grants.

## Audit Behavior

Connector calls write audit records with connector id, type, capability, operation, user/thread/run context, decision, elapsed time, row counts, SQL hash, SQL preview, and referenced tables.

Audit records do not store passwords, tokens, full connection URLs, or result rows.
