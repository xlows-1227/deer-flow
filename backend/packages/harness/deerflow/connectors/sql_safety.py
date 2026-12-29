"""Fail-closed SQL guard for read-only database connectors.

The guard is AST based (``sqlglot``) instead of keyword/regex based:

* exactly one ``SELECT`` statement is allowed; multi-statement input and any
  input the parser cannot understand is rejected;
* real table references are extracted from the AST (subqueries, CTE expansion,
  joins) and split into business tables vs. system catalogs;
* ``INTO OUTFILE`` / ``INTO DUMPFILE``, ``FOR UPDATE`` and
  ``LOCK IN SHARE MODE`` are rejected explicitly;
* every function call must be on a read-only allowlist (this closes the
  ``SELECT myfunc()`` side-effect hole); the call target must be a plain,
  unquoted, unqualified identifier — `` `SLEEP`(5) ``, `` `evil`.`pwn`(1) `` and
  ``db.pwn(1)`` are all rejected because ``sqlglot`` drops the backticks and the
  schema qualifier from the AST;
* MySQL executable comments (``/*!50000 ... */``) are rejected before parsing
  because parsers treat them as comments while MySQL executes them.
"""

from __future__ import annotations

import hashlib
import re

import sqlglot
from sqlglot import Dialect, exp
from sqlglot.errors import ParseError
from sqlglot.tokens import TokenType

from deerflow.connectors.errors import (
    ConnectorError,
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
from deerflow.connectors.schemas import DatabasePolicy, SqlAnalysis, SqlSafetyResult

# Schemas that describe the *connected database*: table names, column lists and
# similar per-database metadata.
SYSTEM_CATALOG_SCHEMAS = frozenset(
    {
        "information_schema",
        "pg_catalog",
    }
)

# Schemas that describe the *whole server*, not just the connected database:
# MySQL keeps the account and grant tables in ``mysql``, and exposes server
# wide instrumentation through ``performance_schema`` / ``sys``. A statement
# against them needs the business-query capability on top of the catalog
# capability, because they can carry rows of data that are not metadata of the
# connected database.
SERVER_METADATA_SCHEMAS = frozenset(
    {
        "mysql",
        "performance_schema",
        "sys",
    }
)

# Tables that store credentials, password hashes or authentication material.
# Reading them through an agent connector is never legitimate, so they are
# rejected outright instead of being gated by a capability.
CREDENTIAL_TABLES = frozenset(
    {
        "mysql.user",
        "mysql.global_priv",
        "mysql.password_history",
        "pg_catalog.pg_authid",
        "pg_catalog.pg_shadow",
    }
)

_READ_DIALECTS = {
    "mysql": "mysql",
    "starrocks": "starrocks",
}

# Read-only function allowlist. Keys are the rendered (dialect-correct)
# function names in upper case. Anything outside this list is rejected, which
# is what stops ``SELECT myfunc()`` from running an arbitrary stored
# function/UDF with DML in its body. Side-effecting built-ins (LOAD_FILE,
# SLEEP, BENCHMARK, GET_LOCK, ...) are deliberately absent.
_ALLOWED_FUNCTIONS = frozenset(
    {
        # Aggregates / window functions
        "ANY_VALUE",
        "APPROX_COUNT_DISTINCT",
        "APPROX_DISTINCT",
        "APPROX_PERCENTILE",
        "ARRAY_AGG",
        "AVG",
        "BIT_AND",
        "BIT_OR",
        "BIT_XOR",
        "COLLECT_LIST",
        "COLLECT_SET",
        "COUNT",
        "COUNT_IF",
        "CUME_DIST",
        "DENSE_RANK",
        "FIRST_VALUE",
        "GROUP_CONCAT",
        "HISTOGRAM",
        "LAG",
        "LAST_VALUE",
        "LEAD",
        "MAX",
        "MEDIAN",
        "MIN",
        "NTILE",
        "NTH_VALUE",
        "PERCENTILE_APPROX",
        "PERCENTILE_CONT",
        "PERCENTILE_DISC",
        "PERCENT_RANK",
        "RANK",
        "RETENTION",
        "ROW_NUMBER",
        "STDDEV",
        "STDDEV_POP",
        "STDDEV_SAMP",
        "STRING_AGG",
        "SUM",
        "VAR_POP",
        "VAR_SAMP",
        "VARIANCE",
        "WINDOW_FUNNEL",
        # Math
        "ABS",
        "CEIL",
        "CEILING",
        "E",
        "EXP",
        "FLOOR",
        "GREATEST",
        "LEAST",
        "LN",
        "LOG",
        "LOG10",
        "LOG2",
        "MOD",
        "PI",
        "POW",
        "POWER",
        "RAND",
        "ROUND",
        "SIGN",
        "SQRT",
        "TRUNCATE",
        # Strings
        "ASCII",
        "BIN",
        "BIT_LENGTH",
        "CHAR",
        "CHARACTER_LENGTH",
        "CHAR_LENGTH",
        "CONCAT",
        "CONCAT_WS",
        "CONTAINS",
        "CONV",
        "CRC32",
        "ELT",
        "ENDS_WITH",
        "FIELD",
        "FIND_IN_SET",
        "FORMAT",
        "FROM_BASE64",
        "HEX",
        "INSTR",
        "LCASE",
        "LEFT",
        "LENGTH",
        "LOCATE",
        "LOWER",
        "LPAD",
        "LTRIM",
        "MD5",
        "MID",
        "OCTET_LENGTH",
        "ORD",
        "POSITION",
        "REGEXP_EXTRACT",
        "REGEXP_LIKE",
        "REGEXP_REPLACE",
        "REGEXP_SUBSTR",
        "REPEAT",
        "REPLACE",
        "REVERSE",
        "RIGHT",
        "RPAD",
        "RTRIM",
        "SHA",
        "SHA1",
        "SHA2",
        "SPACE",
        "SPLIT",
        "SPLIT_PART",
        "STARTS_WITH",
        "SUBSTR",
        "SUBSTRING",
        "TO_BASE64",
        "TRIM",
        "UCASE",
        "UNHEX",
        "UPPER",
        # Date / time
        "ADDDATE",
        "ADDTIME",
        "CONVERT_TZ",
        "CURDATE",
        "CURRENT_DATE",
        "CURRENT_TIME",
        "CURRENT_TIMESTAMP",
        "CURTIME",
        "DATE",
        "DATE_ADD",
        "DATE_DIFF",
        "DATE_FORMAT",
        "DATE_SUB",
        "DATE_TRUNC",
        "DATEDIFF",
        "DAY",
        "DAYNAME",
        "DAYOFMONTH",
        "DAYOFWEEK",
        "DAYOFYEAR",
        "EXTRACT",
        "FROM_DAYS",
        "FROM_UNIXTIME",
        "HOUR",
        "LAST_DAY",
        "MAKEDATE",
        "MAKETIME",
        "MICROSECOND",
        "MINUTE",
        "MONTH",
        "MONTHNAME",
        "NOW",
        "PERIOD_ADD",
        "PERIOD_DIFF",
        "QUARTER",
        "SEC_TO_TIME",
        "SECOND",
        "STR_TO_DATE",
        "SUBDATE",
        "SUBTIME",
        "SYSDATE",
        "TIME",
        "TIMEDIFF",
        "TIMESTAMP",
        "TIMESTAMPADD",
        "TIMESTAMPDIFF",
        "TIME_FORMAT",
        "TIME_TO_SEC",
        "TO_DATE",
        "TO_DATETIME",
        "TO_DAYS",
        "TO_UNIXTIME",
        "UNIX_TIMESTAMP",
        "UTC_DATE",
        "UTC_TIME",
        "UTC_TIMESTAMP",
        "WEEK",
        "WEEKDAY",
        "WEEKOFYEAR",
        "YEAR",
        "YEARWEEK",
        # Conditional / conversion / JSON
        "CAST",
        "COALESCE",
        "CONVERT",
        "DECODE",
        "GET_JSON_OBJECT",
        "IF",
        "IFNULL",
        "ISNULL",
        "JSON_ARRAY",
        "JSON_CONTAINS",
        "JSON_CONTAINS_PATH",
        "JSON_EXTRACT",
        "JSON_KEYS",
        "JSON_LENGTH",
        "JSON_OBJECT",
        "JSON_QUOTE",
        "JSON_TYPE",
        "JSON_UNQUOTE",
        "JSON_VALID",
        "NULLIF",
        "NVL",
        "NVL2",
        "PARSE_JSON",
        "TO_CHAR",
        "TO_JSON",
        "TO_JSON_STRING",
        "TO_NUMBER",
        "TO_VARCHAR",
        "TRY_CAST",
        "TRY_PARSE_JSON",
        # Arrays / maps (StarRocks & friends)
        "ARRAY_APPEND",
        "ARRAY_AVG",
        "ARRAY_CONCAT",
        "ARRAY_CONTAINS",
        "ARRAY_DISTINCT",
        "ARRAY_JOIN",
        "ARRAY_LENGTH",
        "ARRAY_MAX",
        "ARRAY_MIN",
        "ARRAY_SLICE",
        "ARRAY_SUM",
        "CARDINALITY",
        "ELEMENT_AT",
        "MAP_KEYS",
        "MAP_SIZE",
        "MAP_VALUES",
        # Misc
        "UUID",
        "VERSION",
    }
)

# Statement / expression node names that can never appear inside a read-only
# SELECT. Names are compared on ``type(node).__name__`` so subclasses of
# ``exp.Create`` etc. are covered as well.
# ``Into`` covers ``SELECT ... INTO <table>`` (PostgreSQL / T-SQL table
# creation and MySQL's ``INTO @var`` assignment). sqlglot renders the
# PostgreSQL form as ``CREATE TABLE ... AS SELECT``, but the AST keeps a
# ``Select`` root with an ``Into`` child, so the write has to be caught by the
# node name as well.
_WRITE_NODE_NAMES = frozenset({"Insert", "Update", "Delete", "Merge", "Replace", "Into"})
_DDL_NODE_NAMES = frozenset({"Create", "Drop", "Alter", "TruncateTable", "RenameTable"})
_WRITE_KEYWORDS = frozenset({"INSERT", "UPDATE", "DELETE", "REPLACE", "MERGE"})
_DDL_KEYWORDS = frozenset({"CREATE", "DROP", "ALTER", "TRUNCATE", "RENAME"})
_KNOWN_STATEMENT_KEYWORDS = frozenset(
    {
        "ANALYZE",
        "BEGIN",
        "CALL",
        "COMMIT",
        "COPY",
        "DESC",
        "DESCRIBE",
        "EXPLAIN",
        "FLUSH",
        "GRANT",
        "KILL",
        "LOAD",
        "LOCK",
        "OPTIMIZE",
        "REVOKE",
        "ROLLBACK",
        "SELECT",
        "SET",
        "SHOW",
        "START",
        "UNLOCK",
        "USE",
        "WITH",
    }
)
_FORBIDDEN_STATEMENT_NODE_NAMES = frozenset(
    {
        "Analyze",
        "Call",
        "Cache",
        "Command",
        "Commit",
        "Copy",
        "Describe",
        "Explain",
        "Flush",
        "Grant",
        "Kill",
        "LoadData",
        "Optimize",
        "Purge",
        "Revoke",
        "Rollback",
        "Set",
        "Show",
        "Transaction",
        "Uncache",
        "Unlock",
        "Use",
    }
)

_SELECT_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)

_INTO_FILE_RE = re.compile(r"\binto\s+(?:out|dump)file\b", re.IGNORECASE)
_FOR_UPDATE_RE = re.compile(r"\bfor\s+update\b", re.IGNORECASE)
_LOCK_SHARE_RE = re.compile(r"\block\s+in\s+share\s+mode\b", re.IGNORECASE)
# Prefix of a rendered builtin call: ``DATE_FORMAT(...)`` / ``COUNT(*)``. Used
# only for sqlglot *node classes* (``exp.Count``), whose rendered name is
# generated by the library and therefore cannot be attacker-controlled.
_RENDERED_CALL_RE = re.compile(r"^([A-Za-z_][\w$]*)\s*\(")


def _read_dialect(dialect: str | None) -> str:
    return _READ_DIALECTS.get((dialect or "").strip().lower(), "mysql")


def _is_dash_comment(sql: str, index: int) -> bool:
    """MySQL requires whitespace/control character after ``--``."""
    if index + 1 >= len(sql) or sql[index] != "-" or sql[index + 1] != "-":
        return False
    if index + 2 >= len(sql):
        return True
    following = sql[index + 2]
    return following in " \t\n\r\f\v" or ord(following) < 32


def _contains_executable_comment(sql: str) -> bool:
    """Return True when a MySQL executable comment (``/*!...*/``) is present.

    The scan is quote-aware so ``'/*!'`` inside a string literal is ignored.
    """
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"', "`"):
            quote = ch
            i += 1
            while i < n:
                cur = sql[i]
                if cur == "\\" and i + 1 < n:
                    i += 2
                    continue
                if cur == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if _is_dash_comment(sql, i):
            i += 2
            while i < n and sql[i] not in ("\n", "\r"):
                i += 1
            continue
        if ch == "#":
            i += 1
            while i < n and sql[i] not in ("\n", "\r"):
                i += 1
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            if i + 2 < n and sql[i + 2] == "!":
                return True
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i = i + 2 if i + 1 < n else n
            continue
        i += 1
    return False


def _strip_sql_comments(sql: str) -> str:
    """Remove SQL comments while preserving comment-like text inside quoted literals.

    Supports ``--`` / ``#`` line comments and ``/* ... */`` block comments.
    Quoted regions cover single quotes, double quotes, and backtick identifiers,
    including MySQL backslash escapes.
    """
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                cur = sql[i]
                if cur == "\\" and i + 1 < n:
                    out.append(cur)
                    out.append(sql[i + 1])
                    i += 2
                    continue
                out.append(cur)
                if cur == quote:
                    # SQL escaped quote: '' or "" or ``
                    if i + 1 < n and sql[i + 1] == quote:
                        out.append(quote)
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if _is_dash_comment(sql, i):
            i += 2
            while i < n and sql[i] not in ("\n", "\r"):
                i += 1
            out.append(" ")
            continue
        if ch == "#":
            i += 1
            while i < n and sql[i] not in ("\n", "\r"):
                i += 1
            out.append(" ")
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i = i + 2 if i + 1 < n else n
            out.append(" ")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _mask_string_literals(sql: str) -> str:
    """Replace quoted literal *contents* with spaces, keeping length/quotes.

    Used only for keyword scanning; it never changes the SQL that is executed.
    """
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                cur = sql[i]
                if cur == "\\" and i + 1 < n:
                    out.append(" ")
                    out.append(" ")
                    i += 2
                    continue
                if cur == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        out.append(" ")
                        out.append(" ")
                        i += 2
                        continue
                    out.append(cur)
                    i += 1
                    break
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def redacted_sql_preview(sql: str, *, limit: int = 500) -> str:
    """Return a preview of *sql* whose string literals are masked.

    The audit trail must not keep caller data verbatim: the execution error
    path already redacts the statement, so a preview with the literals intact
    would put the sensitive part of the query into the audit log.  The
    structure of the statement stays readable, the values do not.
    """
    return _mask_string_literals(sql)[:limit]


def _normalize_sql(sql: str) -> str:
    """Collapse whitespace *outside* quoted regions only.

    The normalized text is the SQL that actually executes, so a blanket
    ``re.sub(r"\\s+", " ")`` is unsafe: it rewrites string literals
    (``SELECT 'a  b'`` would become ``SELECT 'a b'``) and silently changes the
    result. Quoted spans (``'``, ``"``, backtick) are copied byte-for-byte,
    including embedded newlines and doubled-quote escapes.
    """
    out: list[str] = []
    i = 0
    n = len(sql)
    pending_space = False
    while i < n:
        ch = sql[i]
        if ch in ("'", '"', "`"):
            if pending_space and out:
                out.append(" ")
            pending_space = False
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                cur = sql[i]
                if cur == "\\" and i + 1 < n:
                    out.append(cur)
                    out.append(sql[i + 1])
                    i += 2
                    continue
                out.append(cur)
                if cur == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        out.append(quote)
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if ch.isspace():
            pending_space = True
            i += 1
            continue
        if pending_space and out:
            out.append(" ")
        pending_space = False
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_semicolons(sql: str) -> str:
    stripped = sql.strip()
    while stripped.endswith(";"):
        stripped = stripped[:-1].rstrip()
    return stripped


def _leading_keyword(sql: str) -> str:
    match = re.match(r"^\s*([A-Za-z_]+)", sql)
    return match.group(1).upper() if match else ""


def _assert_single_select(
    tree: exp.Expression,
    *,
    raw_sql: str,
    allow_write: bool,
    allow_ddl: bool,
) -> None:
    root_name = type(tree).__name__
    leading = _leading_keyword(raw_sql)
    if leading in _WRITE_KEYWORDS:
        if not allow_write:
            raise ConnectorSqlWriteDisabledError(
                "写操作被拒绝：连接器策略 allow_write=false。数据库连接器只允许只读 SELECT。",
                recoverable=True,
            )
        raise ConnectorSqlStatementNotAllowedError("数据库连接器只允许只读 SELECT。", recoverable=True)
    if leading in _DDL_KEYWORDS:
        if not allow_ddl:
            raise ConnectorSqlDdlDisabledError(
                "DDL 被拒绝：连接器策略 allow_ddl=false。数据库连接器只允许只读 SELECT。",
                recoverable=True,
            )
        raise ConnectorSqlStatementNotAllowedError("数据库连接器只允许只读 SELECT。", recoverable=True)
    if not isinstance(tree, _SELECT_ROOTS):
        if leading not in _KNOWN_STATEMENT_KEYWORDS:
            raise ConnectorSqlUnparseableError(
                "SQL 无法解析为受支持的语句，已拒绝执行。",
                recoverable=True,
            )
        raise ConnectorSqlStatementNotAllowedError(
            f"只允许单条 SELECT 语句，收到的是 {root_name}。",
            recoverable=True,
        )

    # Defence in depth: reject forbidden nodes anywhere in the tree (CTE bodies,
    # subqueries, ...), even if the root happens to render as a SELECT.
    for node in tree.walk():
        name = type(node).__name__
        if name in _WRITE_NODE_NAMES:
            if not allow_write:
                raise ConnectorSqlWriteDisabledError(
                    "写操作被拒绝：连接器策略 allow_write=false。数据库连接器只允许只读 SELECT。",
                    recoverable=True,
                )
            raise ConnectorSqlStatementNotAllowedError("数据库连接器只允许只读 SELECT。", recoverable=True)
        if name in _DDL_NODE_NAMES:
            if not allow_ddl:
                raise ConnectorSqlDdlDisabledError(
                    "DDL 被拒绝：连接器策略 allow_ddl=false。数据库连接器只允许只读 SELECT。",
                    recoverable=True,
                )
            raise ConnectorSqlStatementNotAllowedError("数据库连接器只允许只读 SELECT。", recoverable=True)
        if name in _FORBIDDEN_STATEMENT_NODE_NAMES:
            raise ConnectorSqlStatementNotAllowedError(
                f"不允许的 SQL 语句类型：{name}。数据库连接器只允许只读 SELECT。",
                recoverable=True,
            )


def _assert_no_locking(tree: exp.Expression, masked_sql: str) -> None:
    if tree.find(exp.Lock) is not None or _FOR_UPDATE_RE.search(masked_sql) or _LOCK_SHARE_RE.search(masked_sql):
        raise ConnectorSqlLockingError(
            "检测到 FOR UPDATE / LOCK IN SHARE MODE：只读连接器禁止加锁查询。",
            recoverable=True,
        )


def _assert_unquoted_unqualified_calls(sql: str, *, dialect: str) -> None:
    """Reject call targets that are quoted or database-qualified.

    ``sqlglot`` normalizes ``SELECT `evil`.`pwn`(1)`` to an ``Anonymous`` node
    whose ``this`` is ``'pwn'``: the schema qualifier and the backticks are gone.
    The AST therefore cannot distinguish the stored function ``evil.pwn()`` from
    the builtin ``PWN()``, so the raw token stream (which still carries the
    original shape) is inspected here. This fails closed, matching the rule that
    only plain identifiers may name a call.
    """
    try:
        tokens = Dialect.get_or_raise(dialect).tokenizer().tokenize(sql)
    except Exception as exc:  # noqa: BLE001 - never let an untokenizable call through
        raise ConnectorSqlFunctionNotAllowedError(
            "无法静态确认函数调用是否只读，已拒绝执行。",
            recoverable=True,
        ) from exc
    for index, token in enumerate(tokens):
        if index + 1 >= len(tokens) or tokens[index + 1].token_type is not TokenType.L_PAREN:
            continue
        if token.token_type is TokenType.IDENTIFIER:
            raise ConnectorSqlFunctionNotAllowedError(
                f"函数名 {token.text!r} 使用了引号标识符，无法静态确认是否只读，已拒绝执行。",
                recoverable=True,
            )
        if (
            token.token_type is TokenType.VAR
            and index >= 1
            and tokens[index - 1].token_type is TokenType.DOT
        ):
            raise ConnectorSqlFunctionNotAllowedError(
                f"函数调用 {token.text!r} 带有库名限定，无法静态确认是否只读，已拒绝执行。",
                recoverable=True,
            )


def _function_name(func: exp.Func, *, dialect: str, sql: str) -> str | None:
    """Return the upper-case call target, or ``None`` for non-call forms.

    ``None`` is returned only for nodes sqlglot re-renders as an operator or a
    keyword expression (``a AND b``, ``CASE WHEN``, ``CURRENT_DATE``); those are
    not function calls and cannot trigger stored DML. Everything else fails
    closed when the name cannot be resolved.
    """
    if isinstance(func, exp.Anonymous):
        # ``Anonymous`` is what an unknown (i.e. possibly user-defined) function
        # parses into. The name must come from the AST, never from a rendered
        # string: rendering is what made `` `SLEEP`(5) `` slip through.
        target = func.args.get("this")
        if not isinstance(target, str) or not target.strip():
            raise ConnectorSqlFunctionNotAllowedError(
                "无法静态确认函数调用是否只读（函数名不是普通标识符），已拒绝执行。",
                recoverable=True,
            )
        # Second, AST-side signal for a lost schema qualifier (``db.pwn(1)``):
        # ``sqlglot`` keeps the source offset of the name, so a ``.`` right
        # before it means the call was qualified even though the parsed name no
        # longer shows it. Independent of the token-stream check.
        start = (func.meta or {}).get("start")
        if isinstance(start, int) and sql[:start].rstrip().endswith("."):
            raise ConnectorSqlFunctionNotAllowedError(
                f"函数调用 {target!r} 带有库名限定，无法静态确认是否只读，已拒绝执行。",
                recoverable=True,
            )
        return target.strip().upper()
    try:
        rendered = func.sql(dialect=dialect)
    except Exception as exc:  # noqa: BLE001 - never let an unrenderable call through
        raise ConnectorSqlFunctionNotAllowedError(
            "无法静态确认函数调用是否只读，已拒绝执行。",
            recoverable=True,
        ) from exc
    match = _RENDERED_CALL_RE.match(rendered)
    if match is None:
        return None
    return match.group(1).upper()


def _check_functions(tree: exp.Expression, *, dialect: str, sql: str) -> None:
    _assert_unquoted_unqualified_calls(sql, dialect=dialect)
    for func in tree.find_all(exp.Func):
        name = _function_name(func, dialect=dialect, sql=sql)
        if name is None:
            continue
        if name not in _ALLOWED_FUNCTIONS:
            raise ConnectorSqlFunctionNotAllowedError(
                f"函数 {name} 不在只读白名单内，已拒绝执行。"
                "只读连接器只允许聚合、字符串、日期、类型转换等无副作用函数。",
                recoverable=True,
            )


def _collect_limit_spans(tree: exp.Expression) -> list[tuple[int, int, int]]:
    """Locate numeric ``LIMIT`` literals so an oversized one can be shrunk.

    ``sqlglot`` re-renders ``LIMIT 5, 100000`` as ``LIMIT 100000`` (the offset is
    dropped), so the tree cannot be re-printed. The source span of the row-count
    literal is captured instead and spliced during finalization.

    A root ``LIMIT`` whose value cannot be resolved to an integer is rejected:
    the connector never binds parameters, so an opaque limit can only be an
    attempt to dodge the row bound.
    """
    root_limit = tree.args.get("limit")
    spans: list[tuple[int, int, int]] = []
    for limit in tree.find_all(exp.Limit):
        expression = limit.args.get("expression")
        meta = expression.meta if isinstance(expression, exp.Literal) else {}
        start, end = (meta or {}).get("start"), (meta or {}).get("end")
        rows: int | None = None
        if isinstance(expression, exp.Literal) and expression.is_int:
            try:
                rows = int(expression.this)
            except (TypeError, ValueError):
                rows = None
        if rows is None or start is None or end is None:
            if limit is root_limit:
                raise ConnectorSqlUnparseableError(
                    "无法静态确认顶层 LIMIT 的取值，已拒绝执行。请使用数字常量 LIMIT。",
                    recoverable=True,
                )
            continue
        spans.append((start, end, rows))
    return spans


def _classify_tables(
    tree: exp.Expression,
    *,
    default_schema: str | None,
) -> tuple[list[str], list[str], list[str], list[str]]:
    cte_names = {str(cte.alias_or_name).lower() for cte in tree.find_all(exp.CTE) if cte.alias_or_name}
    tables: list[str] = []
    business_tables: list[str] = []
    system_catalog_tables: list[str] = []
    server_metadata_tables: list[str] = []
    for table in tree.find_all(exp.Table):
        name = (table.name or "").strip()
        if not name:
            continue
        db = (table.db or "").strip()
        catalog = (table.catalog or "").strip()
        if not db and not catalog and name.lower() in cte_names:
            # Reference to a CTE alias, not a physical table.
            continue
        parts = [part for part in (catalog, db, name) if part]
        full = ".".join(parts)
        schema = (db or catalog).lower()
        resolved = full if (db or catalog or not default_schema) else f"{default_schema}.{name}"
        qualified = f"{schema}.{name.lower()}" if schema else name.lower()
        resolved_qualified = resolved.lower()
        if qualified in CREDENTIAL_TABLES or resolved_qualified in CREDENTIAL_TABLES:
            raise ConnectorSqlCredentialTableError(
                f"禁止读取保存账号凭据的系统表：{resolved}。该表包含口令散列或认证信息，"
                "连接器不会执行针对它的查询。",
                recoverable=True,
            )
        if schema in SYSTEM_CATALOG_SCHEMAS:
            if full not in system_catalog_tables:
                system_catalog_tables.append(full)
            if full not in tables:
                tables.append(full)
            continue
        if schema in SERVER_METADATA_SCHEMAS:
            if full not in server_metadata_tables:
                server_metadata_tables.append(full)
            if full not in tables:
                tables.append(full)
            continue
        if resolved not in business_tables:
            business_tables.append(resolved)
        if resolved not in tables:
            tables.append(resolved)
    return tables, business_tables, system_catalog_tables, server_metadata_tables


def analyze_read_only_sql(
    sql: str,
    *,
    dialect: str,
    default_schema: str | None = None,
    allow_write: bool = False,
    allow_ddl: bool = False,
) -> SqlAnalysis:
    """Parse and classify one SQL statement without applying table policy.

    Raises ``ConnectorSqlSafetyError`` (or a subclass) when the statement is
    not an unambiguously read-only single SELECT. The guard fails closed: any
    parser error rejects the query.
    """
    if not sql or not sql.strip():
        raise ConnectorSqlSafetyError("SQL 为空。", recoverable=True)
    if _contains_executable_comment(sql):
        raise ConnectorSqlExecutableCommentError(
            "检测到 MySQL 可执行注释 /*!...*/：解析器会把它当作注释而数据库会执行它，已拒绝执行。",
            recoverable=True,
        )

    cleaned = _strip_trailing_semicolons(_strip_sql_comments(sql))
    normalized = _normalize_sql(cleaned)
    if not normalized:
        raise ConnectorSqlUnparseableError("SQL 注释清理后为空，已拒绝执行。", recoverable=True)

    masked = _mask_string_literals(normalized)
    if _INTO_FILE_RE.search(masked):
        raise ConnectorSqlIntoFileError(
            "禁止 SELECT ... INTO OUTFILE / INTO DUMPFILE：只读连接器不允许写服务器文件。",
            recoverable=True,
        )

    read_dialect = _read_dialect(dialect)
    try:
        parsed = sqlglot.parse(normalized, read=read_dialect)
    except ParseError as exc:
        raise ConnectorSqlUnparseableError(
            f"SQL 无法解析，已拒绝执行：{str(exc).splitlines()[0][:300]}",
            recoverable=True,
        ) from exc

    statements = [statement for statement in parsed if statement is not None]
    if not statements:
        raise ConnectorSqlUnparseableError("SQL 无法解析为可执行语句，已拒绝执行。", recoverable=True)
    if len(statements) > 1:
        raise ConnectorSqlMultipleStatementsError(
            "只允许单条 SQL 语句，检测到多条语句，已拒绝执行。",
            recoverable=True,
        )

    tree = statements[0]
    _assert_single_select(tree, raw_sql=normalized, allow_write=allow_write, allow_ddl=allow_ddl)
    _assert_no_locking(tree, masked)
    _check_functions(tree, dialect=read_dialect, sql=normalized)
    tables, business_tables, system_catalog_tables, server_metadata_tables = _classify_tables(tree, default_schema=default_schema)

    return SqlAnalysis(
        sql=normalized,
        tables=tables,
        business_tables=business_tables,
        system_catalog_tables=system_catalog_tables,
        server_metadata_tables=server_metadata_tables,
        has_limit=tree.args.get("limit") is not None,
        limit_spans=_collect_limit_spans(tree),
    )


def _check_table_policy(tables: list[str], policy: DatabasePolicy, *, system_catalog_tables: list[str] | None = None) -> None:
    blocked = {item.lower() for item in policy.blocked_tables}
    # ``None`` means "the policy does not constrain this dimension".  An empty
    # list means "the allowlist was configured and is empty", which is a
    # deny-all posture: an empty intersection of two allowlists must never
    # degrade into "no restriction".
    allowed_schemas = None if policy.allowed_schemas is None else {item.lower() for item in policy.allowed_schemas}
    allowed_tables = None if policy.allowed_tables is None else {item.lower() for item in policy.allowed_tables}
    # The system catalog lives in its own schemas (``information_schema``,
    # ``pg_catalog``) and is gated by the ``database.query.system_catalog``
    # capability.  An allowlist that names the business schemas/tables must not
    # make the catalog unreachable, otherwise the capability is granted but no
    # query can use it.
    catalog_tables = {table.lower() for table in (system_catalog_tables or [])}
    for table in tables:
        lower = table.lower()
        short = lower.split(".")[-1]
        schema = lower.split(".")[0] if "." in lower else None
        if lower in blocked or short in blocked:
            raise ConnectorSqlSafetyError(f"Table is blocked by connector policy: {table}", recoverable=True)
        if allowed_schemas is not None and schema not in allowed_schemas and lower not in catalog_tables:
            raise ConnectorSqlSafetyError(f"Schema is not allowed by connector policy: {schema or '(unknown)'}", recoverable=True)
        if (
            allowed_tables is not None
            and lower not in allowed_tables
            and short not in allowed_tables
            and lower not in catalog_tables
        ):
            raise ConnectorSqlSafetyError(f"Table is not allowed by connector policy: {table}", recoverable=True)


def finalize_read_only_sql(analysis: SqlAnalysis, *, policy: DatabasePolicy) -> SqlSafetyResult:
    """Apply table allowlists and the row limit to an already analyzed query."""
    _check_table_policy(analysis.tables, policy, system_catalog_tables=analysis.system_catalog_tables)
    safe_sql = _cap_explicit_limits(analysis, max_rows=policy.max_rows)
    if not analysis.has_limit and policy.require_limit:
        safe_sql = f"{safe_sql} LIMIT {policy.max_rows}"
    return SqlSafetyResult(
        sql=safe_sql,
        tables=analysis.tables,
        business_tables=analysis.business_tables,
        system_catalog_tables=analysis.system_catalog_tables,
        server_metadata_tables=analysis.server_metadata_tables,
        # Both tiers need the ``database.query.system_catalog`` capability, so
        # the flag reports the capability requirement, not the tier.
        requires_system_catalog=bool(analysis.system_catalog_tables or analysis.server_metadata_tables),
        requires_server_metadata=bool(analysis.server_metadata_tables),
        normalized_preview=redacted_sql_preview(safe_sql),
        sql_hash="sha256:" + hashlib.sha256(safe_sql.encode("utf-8")).hexdigest(),
    )


def _cap_explicit_limits(analysis: SqlAnalysis, *, max_rows: int) -> str:
    """Shrink an explicit oversized ``LIMIT`` to ``max_rows``.

    ``SELECT ... LIMIT 18446744073709551615`` (MySQL's "no limit" idiom) would
    otherwise bypass ``max_rows`` completely. Spans are replaced from right to
    left so earlier offsets stay valid.
    """
    sql = analysis.sql
    for start, end, rows in sorted(analysis.limit_spans, reverse=True):
        if rows <= max_rows:
            continue
        sql = f"{sql[:start]}{max_rows}{sql[end + 1:]}"
    return sql


def validate_read_only_sql(
    sql: str,
    *,
    policy: DatabasePolicy,
    dialect: str,
    default_schema: str | None = None,
) -> SqlSafetyResult:
    """Parse, classify, policy-check and bound one read-only SQL statement."""
    analysis = analyze_read_only_sql(
        sql,
        dialect=dialect,
        default_schema=default_schema,
        allow_write=policy.allow_write,
        allow_ddl=policy.allow_ddl,
    )
    return finalize_read_only_sql(analysis, policy=policy)


def extract_tables(sql: str, *, default_schema: str | None = None) -> list[str]:
    """Best-effort AST table extraction for audit/spill metadata."""
    try:
        analysis = analyze_read_only_sql(sql, dialect="mysql", default_schema=default_schema)
    except ConnectorError:
        return []
    return analysis.tables
