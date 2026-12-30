"""A Databricks SQL warehouse emulator for live tests, backed by DuckDB.

Databricks clients (the Python SQL connector, the Go driver that Sling uses,
SQLAlchemy through the connector) talk to a SQL warehouse with the HiveServer2
Thrift protocol over HTTPS, posting to ``/sql/1.0/warehouses/<id>``. No local
emulator of that protocol exists, so this one answers it: each statement is
translated from the Databricks dialect to DuckDB with sqlglot and run on one
shared in-memory DuckDB database, where a Unity Catalog catalogue is an attached
database.

It covers what a client needs to read and write tables: sessions with an
initial catalogue and schema, statements with native parameters, column-based
results, ``SHOW``/``DESCRIBE``/``USE`` and ``information_schema``. Volumes,
staging (``PUT``/``GET``) and cloud fetch are not emulated, so clients must
load with plain inserts (Sling's ``use_bulk: false``).

It needs ``duckdb``, ``sqlglot`` and ``databricks-sql-connector`` (for the
generated Thrift types), and is served by ``front.py`` beside it.
"""

from __future__ import annotations

import decimal
import re
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

import duckdb
import sqlglot
from databricks.sql.thrift_api.TCLIService import TCLIService
from databricks.sql.thrift_api.TCLIService import ttypes as t
from thrift.protocol import TBinaryProtocol
from thrift.transport import TTransport

#: Catalog a session starts in, as on a new Databricks workspace.
DEFAULT_CATALOG = "workspace"
DEFAULT_SCHEMA = "default"

_OK = t.TStatus(statusCode=t.TStatusCode.SUCCESS_STATUS)


def _error(message: str) -> t.TStatus:
    return t.TStatus(statusCode=t.TStatusCode.ERROR_STATUS, errorMessage=message, sqlState="42000")


@dataclass
class _Result:
    """One finished statement: its column names, Hive types and rows."""

    names: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    modified: int | None = None
    fetched: bool = False


class _Session:
    """One client session: a DuckDB cursor with its own current catalogue and schema."""

    def __init__(self, database: duckdb.DuckDBPyConnection, catalog: str, schema: str) -> None:
        self.cursor = database.cursor()
        self.lock = threading.Lock()
        self.catalog = catalog
        self.schema = schema
        self.use(catalog, schema)

    def use(self, catalog: str | None = None, schema: str | None = None) -> None:
        if catalog:
            _ensure_catalog(self.cursor, catalog)
            self.catalog = catalog.lower()
        if schema:
            self.schema = schema.lower()
            self.cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{self.catalog}"."{self.schema}"')
        self.cursor.execute(f'USE "{self.catalog}"."{self.schema}"')


def _ensure_catalog(cursor: duckdb.DuckDBPyConnection, catalog: str) -> None:
    name = catalog.lower()
    attached = {
        row[0] for row in cursor.execute("SELECT database_name FROM duckdb_databases()").fetchall()
    }
    if name not in attached:
        cursor.execute(f"ATTACH ':memory:' AS \"{name}\"")
        cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{name}"."{DEFAULT_SCHEMA}"')


_HIVE_TYPES: dict[str, str] = {
    "BOOLEAN": "BOOLEAN",
    "TINYINT": "TINYINT",
    "SMALLINT": "SMALLINT",
    "INTEGER": "INT",
    "BIGINT": "BIGINT",
    "HUGEINT": "BIGINT",
    "UBIGINT": "BIGINT",
    "UINTEGER": "BIGINT",
    "FLOAT": "FLOAT",
    "DOUBLE": "DOUBLE",
    "DATE": "DATE",
    "BLOB": "BINARY",
}


def _hive_type(duck_type: str) -> str:
    upper = duck_type.upper()
    if upper.startswith("DECIMAL"):
        return "DECIMAL" + upper[len("DECIMAL") :]
    if upper.startswith("TIMESTAMP"):
        return "TIMESTAMP"
    return _HIVE_TYPES.get(upper, "STRING")


_TYPE_IDS: dict[str, int] = {
    "BOOLEAN": t.TTypeId.BOOLEAN_TYPE,
    "TINYINT": t.TTypeId.TINYINT_TYPE,
    "SMALLINT": t.TTypeId.SMALLINT_TYPE,
    "INT": t.TTypeId.INT_TYPE,
    "BIGINT": t.TTypeId.BIGINT_TYPE,
    "FLOAT": t.TTypeId.FLOAT_TYPE,
    "DOUBLE": t.TTypeId.DOUBLE_TYPE,
    "DATE": t.TTypeId.DATE_TYPE,
    "TIMESTAMP": t.TTypeId.TIMESTAMP_TYPE,
    "BINARY": t.TTypeId.BINARY_TYPE,
    "STRING": t.TTypeId.STRING_TYPE,
}


def _type_desc(hive: str) -> t.TTypeDesc:
    if hive.startswith("DECIMAL"):
        match = re.match(r"DECIMAL\((\d+),\s*(\d+)\)", hive)
        precision, scale = (int(match.group(1)), int(match.group(2))) if match else (38, 18)
        qualifiers = t.TTypeQualifiers(
            qualifiers={
                "precision": t.TTypeQualifierValue(i32Value=precision),
                "scale": t.TTypeQualifierValue(i32Value=scale),
            }
        )
        entry = t.TPrimitiveTypeEntry(type=t.TTypeId.DECIMAL_TYPE, typeQualifiers=qualifiers)
    else:
        entry = t.TPrimitiveTypeEntry(type=_TYPE_IDS[hive])
    return t.TTypeDesc(types=[t.TTypeEntry(primitiveEntry=entry)])


def _nulls(values: list[Any]) -> bytes:
    bitmap = bytearray((len(values) + 7) // 8)
    for index, value in enumerate(values):
        if value is None:
            bitmap[index // 8] |= 1 << (index % 8)
    return bytes(bitmap)


def _column(hive: str, values: list[Any]) -> t.TColumn:
    nulls = _nulls(values)
    if hive == "BOOLEAN":
        return t.TColumn(
            boolVal=t.TBoolColumn([bool(v) if v is not None else False for v in values], nulls)
        )
    if hive == "TINYINT":
        return t.TColumn(byteVal=t.TByteColumn([v or 0 for v in values], nulls))
    if hive == "SMALLINT":
        return t.TColumn(i16Val=t.TI16Column([v or 0 for v in values], nulls))
    if hive == "INT":
        return t.TColumn(i32Val=t.TI32Column([v or 0 for v in values], nulls))
    if hive == "BIGINT":
        return t.TColumn(i64Val=t.TI64Column([int(v or 0) for v in values], nulls))
    if hive in ("FLOAT", "DOUBLE"):
        return t.TColumn(doubleVal=t.TDoubleColumn([float(v or 0) for v in values], nulls))
    if hive == "BINARY":
        return t.TColumn(binaryVal=t.TBinaryColumn([bytes(v or b"") for v in values], nulls))
    return t.TColumn(stringVal=t.TStringColumn([_text(v) for v in values], nulls))


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, decimal.Decimal):
        return format(value, "f")
    if hasattr(value, "isoformat"):
        text = value.isoformat(sep=" ") if hasattr(value, "hour") else value.isoformat()
        # Databricks prints timestamps without a UTC offset.
        return re.sub(r"[+-]00:00$", "", text)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _metadata(result: _Result) -> t.TGetResultSetMetadataResp:
    columns = [
        t.TColumnDesc(columnName=name, typeDesc=_type_desc(hive), position=index + 1)
        for index, (name, hive) in enumerate(zip(result.names, result.types, strict=True))
    ]
    return t.TGetResultSetMetadataResp(
        status=_OK,
        schema=t.TTableSchema(columns=columns),
        resultFormat=t.TSparkRowSetType.COLUMN_BASED_SET,
        lz4Compressed=False,
        isStagingOperation=False,
    )


_SHOW = re.compile(
    r"^\s*show\s+(catalogs|schemas|databases|tables)\b(?:\s+(?:in|from)\s+([`\w.]+))?",
    re.IGNORECASE,
)
_USE = re.compile(r"^\s*use\s+(catalog|schema|database)?\s*([`\w.]+)\s*;?\s*$", re.IGNORECASE)
_DESCRIBE = re.compile(
    r"^\s*(?:describe|desc)\s+(?:table\s+)?(?:extended\s+)?([`\w.]+)\s*;?\s*$", re.IGNORECASE
)
_SET = re.compile(r"^\s*(set|reset)\b", re.IGNORECASE)
_CREATE_CATALOG = re.compile(
    r"^\s*create\s+catalog\s+(?:if\s+not\s+exists\s+)?([`\w]+)", re.IGNORECASE
)
_CURRENT_CATALOG = re.compile(r"current_catalog\(\s*\)", re.IGNORECASE)
_OPTIMIZE = re.compile(r"^\s*(optimize|analyze|vacuum)\b", re.IGNORECASE)


def _bare(name: str) -> str:
    return name.replace("`", "").lower()


class DatabricksWarehouse(TCLIService.Iface):
    """The Thrift service: one DuckDB database, many sessions and operations."""

    def __init__(self) -> None:
        self.database = duckdb.connect()
        _ensure_catalog(self.database, DEFAULT_CATALOG)
        self.sessions: dict[bytes, _Session] = {}
        self.operations: dict[bytes, _Result] = {}
        self.statements: list[str] = []

    # Sessions

    def OpenSession(self, req: t.TOpenSessionReq) -> t.TOpenSessionResp:
        namespace = req.initialNamespace
        catalog = (namespace.catalogName if namespace else None) or DEFAULT_CATALOG
        schema = (namespace.schemaName if namespace else None) or DEFAULT_SCHEMA
        guid = uuid.uuid4().bytes
        try:
            self.sessions[guid] = _Session(self.database, catalog, schema)
        except duckdb.Error as exc:
            return t.TOpenSessionResp(status=_error(str(exc)))
        return t.TOpenSessionResp(
            status=_OK,
            serverProtocolVersion=t.TProtocolVersion.SPARK_CLI_SERVICE_PROTOCOL_V8,
            sessionHandle=t.TSessionHandle(
                sessionId=t.THandleIdentifier(guid=guid, secret=uuid.uuid4().bytes)
            ),
            canUseMultipleCatalogs=True,
            configuration={},
        )

    def CloseSession(self, req: t.TCloseSessionReq) -> t.TCloseSessionResp:
        session = self.sessions.pop(_session_id(req.sessionHandle), None)
        if session is not None:
            session.cursor.close()
        return t.TCloseSessionResp(status=_OK)

    def GetInfo(self, req: t.TGetInfoReq) -> t.TGetInfoResp:
        return t.TGetInfoResp(status=_OK, infoValue=t.TGetInfoValue(stringValue="Databricks"))

    # Statements

    def ExecuteStatement(self, req: t.TExecuteStatementReq) -> t.TExecuteStatementResp:
        session = self.sessions.get(_session_id(req.sessionHandle))
        if session is None:
            return t.TExecuteStatementResp(status=_error("Invalid SessionHandle"))
        statement = req.statement or ""
        self.statements.append(statement)
        try:
            with session.lock:
                result = self._run(session, statement, req.parameters or [])
        except (duckdb.Error, sqlglot.errors.SqlglotError, ValueError) as exc:
            return t.TExecuteStatementResp(status=_error(f"[EMULATOR] {exc}"))
        response = self._register(result)
        if req.getDirectResults:
            # Answer status, schema and rows at once, as a warehouse does for a
            # quick statement; drivers otherwise wait before polling.
            response.directResults = t.TSparkDirectResults(
                operationStatus=t.TGetOperationStatusResp(
                    status=_OK,
                    operationState=t.TOperationState.FINISHED_STATE,
                    hasResultSet=True,
                    numModifiedRows=result.modified,
                ),
                resultSetMetadata=_metadata(result),
                resultSet=self._fetch(result),
            )
        return response

    def _register(self, result: _Result) -> t.TExecuteStatementResp:
        guid = uuid.uuid4().bytes
        self.operations[guid] = result
        return t.TExecuteStatementResp(
            status=_OK,
            operationHandle=t.TOperationHandle(
                operationId=t.THandleIdentifier(guid=guid, secret=uuid.uuid4().bytes),
                operationType=t.TOperationType.EXECUTE_STATEMENT,
                hasResultSet=True,
                modifiedRowCount=float(result.modified) if result.modified is not None else None,
            ),
        )

    def GetOperationStatus(self, req: t.TGetOperationStatusReq) -> t.TGetOperationStatusResp:
        result = self.operations.get(_operation_id(req.operationHandle))
        if result is None:
            return t.TGetOperationStatusResp(status=_error("Invalid OperationHandle"))
        return t.TGetOperationStatusResp(
            status=_OK,
            operationState=t.TOperationState.FINISHED_STATE,
            hasResultSet=True,
            numModifiedRows=result.modified,
        )

    def GetResultSetMetadata(self, req: t.TGetResultSetMetadataReq) -> t.TGetResultSetMetadataResp:
        result = self.operations.get(_operation_id(req.operationHandle))
        if result is None:
            return t.TGetResultSetMetadataResp(status=_error("Invalid OperationHandle"))
        return _metadata(result)

    def FetchResults(self, req: t.TFetchResultsReq) -> t.TFetchResultsResp:
        result = self.operations.get(_operation_id(req.operationHandle))
        if result is None:
            return t.TFetchResultsResp(status=_error("Invalid OperationHandle"))
        return self._fetch(result)

    @staticmethod
    def _fetch(result: _Result) -> t.TFetchResultsResp:
        rows = [] if result.fetched else result.rows
        result.fetched = True
        columns = [
            _column(hive, [row[index] for row in rows]) for index, hive in enumerate(result.types)
        ]
        return t.TFetchResultsResp(
            status=_OK,
            hasMoreRows=False,
            results=t.TRowSet(startRowOffset=0, rows=[], columns=columns),
            resultSetMetadata=_metadata(result),
        )

    def CloseOperation(self, req: t.TCloseOperationReq) -> t.TCloseOperationResp:
        self.operations.pop(_operation_id(req.operationHandle), None)
        return t.TCloseOperationResp(status=_OK)

    def CancelOperation(self, req: t.TCancelOperationReq) -> t.TCancelOperationResp:
        return t.TCancelOperationResp(status=_OK)

    # Metadata calls clients make through the protocol rather than SQL

    def GetCatalogs(self, req: t.TGetCatalogsReq) -> t.TGetCatalogsResp:
        session = self.sessions[_session_id(req.sessionHandle)]
        result = self._query(session, self._catalogs_sql(), names=["TABLE_CAT"])
        return t.TGetCatalogsResp(
            status=_OK, operationHandle=self._register(result).operationHandle
        )

    def GetSchemas(self, req: t.TGetSchemasReq) -> t.TGetSchemasResp:
        session = self.sessions[_session_id(req.sessionHandle)]
        catalog = _bare(req.catalogName or session.catalog)
        sql = (
            "SELECT schema_name AS TABLE_SCHEM, catalog_name AS TABLE_CATALOG "
            f"FROM information_schema.schemata WHERE catalog_name = '{catalog}' "
            "AND schema_name <> 'main' ORDER BY 1"
        )
        result = self._query(session, sql)
        return t.TGetSchemasResp(status=_OK, operationHandle=self._register(result).operationHandle)

    def GetTables(self, req: t.TGetTablesReq) -> t.TGetTablesResp:
        session = self.sessions[_session_id(req.sessionHandle)]
        catalog = _bare(req.catalogName or session.catalog)
        sql = (
            "SELECT table_catalog AS TABLE_CAT, table_schema AS TABLE_SCHEM, "
            "table_name AS TABLE_NAME, CASE table_type WHEN 'VIEW' THEN 'VIEW' ELSE 'TABLE' END "
            "AS TABLE_TYPE, '' AS REMARKS FROM information_schema.tables "
            f"WHERE table_catalog = '{catalog}'"
        )
        if req.schemaName and req.schemaName != "%":
            sql += f" AND table_schema = '{_bare(req.schemaName)}'"
        if req.tableName and req.tableName != "%":
            sql += f" AND table_name = '{_bare(req.tableName)}'"
        result = self._query(session, sql + " ORDER BY 2, 3")
        return t.TGetTablesResp(status=_OK, operationHandle=self._register(result).operationHandle)

    def GetColumns(self, req: t.TGetColumnsReq) -> t.TGetColumnsResp:
        session = self.sessions[_session_id(req.sessionHandle)]
        catalog = _bare(req.catalogName or session.catalog)
        sql = (
            "SELECT table_catalog, table_schema, table_name, column_name, data_type, "
            "ordinal_position, is_nullable FROM information_schema.columns "
            f"WHERE table_catalog = '{catalog}'"
        )
        if req.schemaName and req.schemaName != "%":
            sql += f" AND table_schema = '{_bare(req.schemaName)}'"
        if req.tableName and req.tableName != "%":
            sql += f" AND table_name = '{_bare(req.tableName)}'"
        with session.lock:
            found = session.cursor.execute(sql + " ORDER BY 2, 3, 6").fetchall()
        # The JDBC-style columns Databricks answers GetColumns with.
        result = _Result(
            names=[
                "TABLE_CAT",
                "TABLE_SCHEM",
                "TABLE_NAME",
                "COLUMN_NAME",
                "TYPE_NAME",
                "NULLABLE",
                "REMARKS",
                "COLUMN_DEF",
                "ORDINAL_POSITION",
                "IS_NULLABLE",
            ],
            types=["STRING"] * 5 + ["INT", "STRING", "STRING", "INT", "STRING"],
            rows=[
                (
                    cat,
                    schema,
                    table,
                    column,
                    _hive_type(kind).replace(" ", ""),
                    1 if nullable == "YES" else 0,
                    "",
                    None,
                    position,
                    nullable,
                )
                for cat, schema, table, column, kind, position, nullable in found
            ],
        )
        return t.TGetColumnsResp(status=_OK, operationHandle=self._register(result).operationHandle)

    # SQL

    def _run(self, session: _Session, statement: str, parameters: list[Any]) -> _Result:
        text = statement.strip().rstrip(";")
        if match := _USE.match(text):
            kind, name = (match.group(1) or "schema").lower(), _bare(match.group(2))
            if kind == "catalog":
                session.use(catalog=name, schema=DEFAULT_SCHEMA)
            elif "." in name:
                catalog, schema = name.split(".", 1)
                session.use(catalog=catalog, schema=schema)
            else:
                session.use(schema=name)
            return _Result()
        if _SET.match(text) or _OPTIMIZE.match(text):
            return _Result()
        if match := _CREATE_CATALOG.match(text):
            _ensure_catalog(session.cursor, _bare(match.group(1)))
            return _Result()
        if match := _SHOW.match(text):
            return self._show(session, match.group(1).lower(), match.group(2))
        if match := _DESCRIBE.match(text):
            return self._describe(session, _bare(match.group(1)))
        values = [self._parameter(parameter) for parameter in parameters]
        names = [parameter.name for parameter in parameters if parameter.name]
        text = _CURRENT_CATALOG.sub(f"'{session.catalog}'", text)
        if names:
            text = re.sub(r":([A-Za-z_]\w*)", lambda m: f"${m.group(1)}", text)
        result = _Result()
        for expression in sqlglot.parse(text, read="databricks"):
            if expression is None:
                continue
            sql = expression.sql(dialect="duckdb")
            bound: Any = dict(zip(names, values, strict=True)) if names else values or None
            result = self._query(session, sql, bound=bound)
        return result

    @staticmethod
    def _parameter(parameter: t.TSparkParameter) -> Any:
        value = parameter.value.stringValue if parameter.value else None
        kind = (parameter.type or "STRING").upper()
        if value is None or kind == "VOID":
            return None
        if kind in ("INT", "INTEGER", "BIGINT", "SMALLINT", "TINYINT"):
            return int(value)
        if kind in ("FLOAT", "DOUBLE"):
            return float(value)
        if kind.startswith("DECIMAL"):
            return decimal.Decimal(value)
        if kind == "BOOLEAN":
            return value.lower() == "true"
        return value

    def _query(
        self,
        session: _Session,
        sql: str,
        *,
        bound: Any = None,
        names: list[str] | None = None,
    ) -> _Result:
        cursor = session.cursor
        cursor.execute(sql, bound) if bound else cursor.execute(sql)
        if cursor.description is None:
            return _Result()
        rows = cursor.fetchall()
        described = [column[0] for column in cursor.description]
        types = [_hive_type(str(column[1])) for column in cursor.description]
        modified = None
        if described == ["Count"] and re.match(
            r"^\s*(insert|update|delete|merge)\b", sql, re.IGNORECASE
        ):
            modified = int(rows[0][0]) if rows else 0
            described, types, rows = ["num_affected_rows"], ["BIGINT"], rows
        return _Result(names=names or described, types=types, rows=rows, modified=modified)

    @staticmethod
    def _catalogs_sql() -> str:
        return (
            "SELECT database_name AS catalog FROM duckdb_databases() "
            "WHERE NOT internal AND database_name NOT IN ('memory', 'temp', 'system') ORDER BY 1"
        )

    def _show(self, session: _Session, what: str, scope: str | None) -> _Result:
        if what == "catalogs":
            return self._query(session, self._catalogs_sql())
        if what in ("schemas", "databases"):
            catalog = _bare(scope) if scope else session.catalog
            return self._query(
                session,
                "SELECT schema_name AS databaseName FROM information_schema.schemata "
                f"WHERE catalog_name = '{catalog}' AND schema_name <> 'main' ORDER BY 1",
            )
        catalog, schema = session.catalog, session.schema
        if scope:
            parts = _bare(scope).split(".")
            catalog, schema = (parts[0], parts[1]) if len(parts) == 2 else (catalog, parts[0])
        return self._query(
            session,
            "SELECT table_schema AS database, table_name AS tableName, false AS isTemporary "
            f"FROM information_schema.tables WHERE table_catalog = '{catalog}' "
            f"AND table_schema = '{schema}' ORDER BY 2",
        )

    def _describe(self, session: _Session, name: str) -> _Result:
        parts = name.split(".")
        catalog, schema = session.catalog, session.schema
        if len(parts) == 3:
            catalog, schema = parts[0], parts[1]
        elif len(parts) == 2:
            schema = parts[0]
        rows = session.cursor.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_catalog = ? AND table_schema = ? AND table_name = ? "
            "ORDER BY ordinal_position",
            [catalog, schema, parts[-1]],
        ).fetchall()
        if not rows:
            raise ValueError(f"[TABLE_OR_VIEW_NOT_FOUND] The table or view {name} cannot be found.")
        return _Result(
            names=["col_name", "data_type", "comment"],
            types=["STRING", "STRING", "STRING"],
            rows=[(column, _hive_type(kind).lower(), None) for column, kind in rows],
        )


def _session_id(handle: Any) -> bytes:
    """The session a request names (Thrift types every field as optional)."""
    return handle.sessionId.guid


def _operation_id(handle: Any) -> bytes:
    """The operation a request names."""
    return handle.operationId.guid


class ThriftHandler:
    """Turns one HTTP request body into one Thrift response body."""

    def __init__(self, warehouse: DatabricksWarehouse | None = None) -> None:
        self.warehouse = warehouse or DatabricksWarehouse()
        self.processor = TCLIService.Processor(self.warehouse)

    def handle(self, body: bytes) -> bytes:
        incoming = TTransport.TMemoryBuffer(body)
        outgoing = TTransport.TMemoryBuffer()
        self.processor.process(
            TBinaryProtocol.TBinaryProtocol(incoming), TBinaryProtocol.TBinaryProtocol(outgoing)
        )
        return outgoing.getvalue()
