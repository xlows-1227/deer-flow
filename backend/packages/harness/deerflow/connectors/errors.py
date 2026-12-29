from __future__ import annotations


class ConnectorError(Exception):
    code = "connector.error"
    status_code = 500

    def __init__(self, message: str, *, recoverable: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.recoverable = recoverable


class ConnectorNotFoundError(ConnectorError):
    code = "connector.not_found"
    status_code = 404


class ConnectorDisabledError(ConnectorError):
    code = "connector.disabled"
    status_code = 400


class ConnectorValidationError(ConnectorError):
    code = "connector.validation"
    status_code = 400


class ConnectorAuthorizationError(ConnectorError):
    code = "connector.authorization.denied"
    status_code = 403


class ConnectorSecretError(ConnectorError):
    code = "connector.secret"
    status_code = 400


class ConnectorSqlSafetyError(ConnectorError):
    code = "connector.sql.denied"
    status_code = 400


class ConnectorSqlUnparseableError(ConnectorSqlSafetyError):
    """SQL could not be parsed; the guard fails closed."""

    code = "connector.sql.unparseable"


class ConnectorSqlMultipleStatementsError(ConnectorSqlSafetyError):
    code = "connector.sql.multiple_statements"


class ConnectorSqlStatementNotAllowedError(ConnectorSqlSafetyError):
    code = "connector.sql.statement_not_allowed"


class ConnectorSqlWriteDisabledError(ConnectorSqlSafetyError):
    code = "connector.sql.write_disabled"


class ConnectorSqlDdlDisabledError(ConnectorSqlSafetyError):
    code = "connector.sql.ddl_disabled"


class ConnectorSqlExecutableCommentError(ConnectorSqlSafetyError):
    code = "connector.sql.executable_comment"


class ConnectorSqlIntoFileError(ConnectorSqlSafetyError):
    code = "connector.sql.into_file"


class ConnectorSqlLockingError(ConnectorSqlSafetyError):
    code = "connector.sql.locking_not_allowed"


class ConnectorSqlFunctionNotAllowedError(ConnectorSqlSafetyError):
    code = "connector.sql.function_not_allowed"


class ConnectorSqlCredentialTableError(ConnectorSqlSafetyError):
    """The statement reads a system table that stores credentials or hashes."""

    code = "connector.sql.credential_table_denied"


class ConnectorSqlReadOnlySessionError(ConnectorSqlSafetyError):
    """The session/transaction could not be made read-only, so execution is denied."""

    code = "connector.sql.read_only_session_failed"


class ConnectorSqlReadOnlyAccountError(ConnectorSqlSafetyError):
    """The database account has write privileges, so execution is denied."""

    code = "connector.sql.read_only_account_not_read_only"


class ConnectorSqlReadOnlyPrivilegeParseError(ConnectorSqlSafetyError):
    """Account privileges could not be proven read-only (fail closed)."""

    code = "connector.sql.read_only_privileges_unparseable"


class ConnectorCapabilityError(ConnectorError):
    code = "connector.capability.unsupported"
    status_code = 400


class ConnectorExecutionError(ConnectorError):
    code = "connector.execution"
    status_code = 502
