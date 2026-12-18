"""Fail-closed parsing of ``SHOW GRANTS`` output for read-only enforcement.

Some engines (notably StarRocks) cannot make a session read-only, so the
database connector falls back to verifying that the *account itself* is
read-only. That verification must never guess: any write privilege, unknown
privilege, role grant, or unparseable line means "not proven read-only".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Privileges that can modify data, structure, accounts, or server files.
_WRITE_PRIVILEGES = frozenset(
    {
        "ALL",
        "ALL PRIVILEGES",
        "INSERT",
        "UPDATE",
        "DELETE",
        "CREATE",
        "DROP",
        "ALTER",
        "TRUNCATE",
        "LOAD",
        "EXPORT",
        "EXECUTE",
        "EVENT",
        "TRIGGER",
        "INDEX",
        "FILE",
        "SUPER",
        "SHUTDOWN",
        "RELOAD",
        "CREATE USER",
        "CREATE ROLE",
        "CREATE TABLESPACE",
        "GRANT OPTION",
        "BACKUP_ADMIN",
        "ROLE_ADMIN",
        "SET_USER_ID",
        "SYSTEM_USER",
        "SYSTEM_VARIABLES_ADMIN",
        "PERSIST_RO_VARIABLES_ADMIN",
    }
)

# Privileges that only expose data or metadata. Anything not listed here and
# not recognized as a write privilege is treated as unresolved (fail closed).
_SAFE_PRIVILEGES = frozenset(
    {
        "SELECT",
        "SHOW VIEW",
        "SHOW DATABASES",
        "USAGE",
        "REFERENCES",
        "REPLICATION CLIENT",
    }
)

# Read-only in the literal sense, but they expose other sessions or replication
# streams and therefore cannot be considered safe for a connector account:
# - ``PROCESS``: ``SHOW PROCESSLIST`` reveals every other session's running SQL
#   (including literals and therefore business data another account typed).
# - ``LOCK TABLES``: lets the connection take table locks and stall production
#   writers, i.e. a denial-of-service capability.
# - ``REPLICATION SLAVE`` / ``REPLICATION REPLICA``: can stream the binary log,
#   which contains every write statement on the server.
# They are kept out of ``_SAFE_PRIVILEGES`` and rejected by
# ``require_read_only_account`` (reported separately so the operator gets an
# actionable reason instead of "unknown privilege").
_ELEVATED_PRIVILEGES = frozenset(
    {
        "PROCESS",
        "LOCK TABLES",
        "REPLICATION SLAVE",
        "REPLICATION REPLICA",
    }
)

_WRITE_PREFIXES = ("CREATE ", "ALTER ", "DROP ", "TRUNCATE ")
_WITH_GRANT_OPTION_RE = re.compile(r"\bWITH\s+GRANT\s+OPTION\b", re.IGNORECASE)
_TO_RE = re.compile(r"\s+TO\s+", re.IGNORECASE)
_ON_RE = re.compile(r"\s+ON\s+", re.IGNORECASE)


@dataclass(frozen=True)
class GrantAssessment:
    """Structured result of parsing ``SHOW GRANTS`` rows."""

    grants: tuple[str, ...] = ()
    write_privileges: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()
    privileges: tuple[str, ...] = ()
    # Privileges that do not write but still expose other sessions, locks, or
    # the replication stream. Rejected by the read-only account gate.
    elevated: tuple[str, ...] = ()

    @property
    def is_read_only(self) -> bool:
        return bool(self.grants) and not self.write_privileges and not self.unresolved and not self.elevated


def _split_lines(lines) -> list[str]:
    result: list[str] = []
    for raw in lines or ():
        for line in str(raw).splitlines():
            normalized = " ".join(line.split()).strip().rstrip(";")
            if normalized:
                result.append(normalized)
    return result


def assess_grant_lines(lines) -> GrantAssessment:
    """Parse ``SHOW GRANTS`` output and classify privileges.

    Supported shapes:
    - ``GRANT SELECT ON db.* TO 'u'@'%'``
    - ``GRANT SELECT ON TABLE db.t TO 'u'@'%'`` (StarRocks)
    - ``GRANT SELECT, SHOW VIEW ON *.* TO 'u'@'%'``
    - ``GRANT ALL PRIVILEGES ON *.* TO 'u'@'%' WITH GRANT OPTION``

    Anything else (role grants without an ``ON`` clause, unknown privileges,
    malformed rows, empty output) is reported as ``unresolved`` so the caller
    can reject instead of assuming read-only.
    """

    grants: list[str] = []
    write_privileges: list[str] = []
    unresolved: list[str] = []
    all_privileges: list[str] = []
    elevated: list[str] = []

    for line in _split_lines(lines):
        grants.append(line)
        upper = line.upper()
        if not upper.startswith("GRANT "):
            unresolved.append(f"not a GRANT statement: {line[:160]}")
            continue

        body = line[len("GRANT ") :]
        grant_option = bool(_WITH_GRANT_OPTION_RE.search(body))
        body = _WITH_GRANT_OPTION_RE.sub("", body).strip()

        to_match = _TO_RE.search(body)
        if to_match is None:
            # Typical of MySQL 8 / StarRocks role grants: GRANT 'role' TO 'user'.
            unresolved.append(f"role grant or missing TO clause: {line[:160]}")
            continue
        before_to = body[: to_match.start()]

        on_match = _ON_RE.search(before_to)
        if on_match is None:
            unresolved.append(f"role grant or missing ON clause: {line[:160]}")
            continue

        privilege_text = before_to[: on_match.start()]
        target = before_to[on_match.end() :].strip()
        if not target:
            unresolved.append(f"missing privilege target: {line[:160]}")
            continue

        privileges = [item.strip().upper() for item in privilege_text.split(",") if item.strip()]
        if not privileges:
            unresolved.append(f"missing privilege list: {line[:160]}")
            continue
        all_privileges.extend(privileges)

        if grant_option:
            write_privileges.append("GRANT OPTION")

        for privilege in privileges:
            if privilege in _WRITE_PRIVILEGES or privilege.startswith(_WRITE_PREFIXES):
                write_privileges.append(privilege)
            elif privilege in _ELEVATED_PRIVILEGES:
                elevated.append(privilege)
            elif privilege not in _SAFE_PRIVILEGES:
                unresolved.append(f"unrecognized privilege {privilege} in: {line[:160]}")

    return GrantAssessment(
        grants=tuple(grants),
        write_privileges=tuple(dict.fromkeys(write_privileges)),
        unresolved=tuple(unresolved),
        privileges=tuple(dict.fromkeys(all_privileges)),
        elevated=tuple(dict.fromkeys(elevated)),
    )
