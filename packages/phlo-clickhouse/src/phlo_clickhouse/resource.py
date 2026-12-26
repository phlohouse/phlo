"""ClickHouse resource for executing queries.

This module provides the ClickHouseResource class for managing ClickHouse
database connections, executing queries, and handling data operations
including table creation and Parquet file ingestion.

Example:
    Basic resource usage:

    >>> from phlo_clickhouse.resource import ClickHouseResource
    >>> resource = ClickHouseResource()
    >>> resource.execute("SELECT 1")
    [[1]]


Re-exported as ClickHouseResource from the phlo_clickhouse package root; builds
on the capability contracts in phlo.capabilities.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import clickhouse_connect
import pandas as pd
import pyarrow as pa
from phlo.capabilities import CapabilitySupport
from phlo.capabilities.interfaces import (
    DroppedTable,
    EngineSession,
    QueryPreviewResult,
    QueryRows,
    TableColumn,
    TableDetails,
    TableStateObservation,
    TableStore,
)
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_clickhouse.dropped import dropped_tables, names_in_use, restore_dropped_table
from phlo_clickhouse.settings import get_settings as get_clickhouse_settings

if TYPE_CHECKING:
    from clickhouse_connect.driver import Client
    from pandera.pandas import DataFrameModel

logger = get_logger(__name__)

_TYPE_WRAPPERS = ("Nullable(", "LowCardinality(")
_RETENTION_HISTORY_DETAIL = (
    "ClickHouse keeps no table history: the retention delete already removed the rows from disk"
)


def takes_nulls(column_type: str) -> bool:
    """Whether a column of this ClickHouse type can be null."""
    return column_type.startswith(("Nullable(", "LowCardinality(Nullable("))


def plain_type(column_type: str) -> str:
    """The type inside ``Nullable(...)`` and ``LowCardinality(...)``."""
    while column_type.startswith(_TYPE_WRAPPERS):
        column_type = column_type.split("(", 1)[1][:-1]
    return column_type


def _refuse_ref(ref: str | None) -> None:
    if ref not in (None, "", "main"):
        raise PhloConfigError(
            message=f"ClickHouse table_store does not support refs; got override_ref={ref!r}"
        )


CLICKHOUSE_QUERY_ENGINE_SUPPORT = CapabilitySupport(
    supports_snapshots=False,
    supports_time_travel=False,
)


@dataclass
class ClickHouseResource(TableStore):
    """Resource wrapper for ClickHouse connections and query execution.

    Manages database connections, query execution, table management, and
    data ingestion. Every connection field falls back to the configured
    settings when left as None.

    Example:
        >>> resource = ClickHouseResource(host="localhost", database="test")
        >>> client = resource.get_client()

    """

    host: str | None = None
    port: int | None = None
    user: str | None = None
    password: str | None = None
    database: str | None = None
    secure: bool | None = None

    def _settings(self):
        """Return the ClickHouseSettings instance with configured defaults."""
        return get_clickhouse_settings()

    def get_client(self) -> Client:
        """Return a connected ClickHouse client built from the resource fields
        or settings defaults.

        Example:
            >>> resource = ClickHouseResource()
            >>> client = resource.get_client()
            >>> result = client.query("SELECT 1")

        """
        settings = self._settings()
        return clickhouse_connect.get_client(
            host=self.host or settings.clickhouse_host,
            port=self.port or settings.clickhouse_http_port,
            username=self.user or settings.clickhouse_user,
            password=self.password or settings.clickhouse_password,
            database=self.database or settings.clickhouse_db,
            secure=self.secure if self.secure is not None else settings.clickhouse_secure,
        )

    def execute(
        self, sql: str, params: Iterable[object] | None = None, schema: str | None = None
    ) -> list[list[Any]]:
        """Run a SQL query and return its rows, each a list of column values;
        the connection is closed afterwards.

        Example:
            >>> resource = ClickHouseResource()
            >>> rows = resource.execute("SELECT number FROM system.numbers LIMIT 3")
            >>> len(rows)
            3

        """
        client = self.get_client()
        try:
            if schema is not None:
                client.command(f"USE {self._escape_identifier(schema)}")
            result = client.query(sql, parameters=list(params or []))
            return [list(row) for row in result.result_rows]
        finally:
            client.close()

    def engine_session(self, *, read_only: bool = False, ref: str | None = None) -> EngineSession:
        """Describe the ClickHouse session another SQL tool opens (``SessionQueryEngine``).

        ClickHouse has databases, not catalogs, so the default database is a
        named option. ``read_only`` callers rely on the user's own grants.
        """
        del read_only
        if ref:
            raise PhloConfigError(message="ClickHouse keeps no private copies of the lake")
        settings = self._settings()
        secure = self.secure if self.secure is not None else settings.clickhouse_secure
        host = self.host or settings.clickhouse_host
        port = self.port or settings.clickhouse_http_port
        return EngineSession(
            dialect="clickhouse",
            endpoint=f"{'https' if secure else 'http'}://{host}:{port}",
            user=self.user or settings.clickhouse_user,
            password=self.password or settings.clickhouse_password or None,
            options={"database": self.database or settings.clickhouse_db},
        )

    def query(self, sql: str) -> QueryRows:
        """Run one statement and return its columns, ClickHouse type names and rows."""
        client = self.get_client()
        try:
            result = client.query(sql)
            return QueryRows(
                columns=list(result.column_names),
                column_types=[
                    getattr(dtype, "name", None) or str(dtype) for dtype in result.column_types
                ],
                rows=[tuple(row) for row in result.result_rows],
            )
        finally:
            client.close()

    def is_nan(self, expression: str) -> str:
        """ClickHouse's NaN predicate."""
        return f"isNaN({expression})"

    def preview(
        self, relation: str, *, limit: int, offset: int = 0, schema: str | None = None
    ) -> QueryPreviewResult:
        """Read a bounded relation page through the neutral query-engine contract."""
        page_size = max(1, min(limit, 500))
        database, table = self.escaped_name(relation)
        if schema is not None and "." not in relation:
            database = self._escape_identifier(schema)
        client = self.get_client()
        try:
            result = client.query(
                f"SELECT * FROM {database}.{table} LIMIT {page_size + 1} OFFSET {max(0, offset)}"
            )
            columns = list(result.column_names)
            return QueryPreviewResult(
                columns=columns,
                column_types=[str(dtype) for dtype in result.column_types],
                rows=[
                    dict(zip(columns, row, strict=True)) for row in result.result_rows[:page_size]
                ],
                has_more=len(result.result_rows) > page_size,
            )
        finally:
            client.close()

    def command(self, sql: str) -> Any:
        """Execute a DDL/DML statement (CREATE TABLE, INSERT, ALTER, ...) that
        returns a single value or None; the connection is closed afterwards.

        Example:
            >>> resource = ClickHouseResource()
            >>> result = resource.command("CREATE TABLE test (id Int32) ENGINE = Memory")

        """
        client = self.get_client()
        try:
            return client.command(sql)
        finally:
            client.close()

    def wait_ready(
        self,
        *,
        timeout: float = 60.0,
        interval: float = 1.0,
    ) -> None:
        """Poll with a health-check query until ClickHouse responds, retrying
        every interval seconds. Raises TimeoutError if not ready within
        timeout seconds (default 60.0).

        Example:
            >>> resource = ClickHouseResource()
            >>> resource.wait_ready(timeout=30.0)  # Blocks until ready

        """
        deadline = time.monotonic() + timeout
        last_error: Exception | None = None
        interval = max(interval, 0.0)
        settings = self._settings()
        while time.monotonic() < deadline:
            try:
                self.command("SELECT 1")
                logger.info(
                    "clickhouse_wait_ready_succeeded",
                    host=self.host or settings.clickhouse_host,
                    port=self.port or settings.clickhouse_http_port,
                )
                return
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.debug(
                    "clickhouse_wait_ready_retry",
                    host=self.host or settings.clickhouse_host,
                    port=self.port or settings.clickhouse_http_port,
                    retry_interval_seconds=interval,
                )
                time.sleep(interval)
        logger.error(
            "clickhouse_wait_ready_timeout",
            host=self.host or settings.clickhouse_host,
            port=self.port or settings.clickhouse_http_port,
            timeout_seconds=timeout,
        )
        raise TimeoutError(f"ClickHouse not ready after {timeout:.1f}s") from last_error

    def _escape_identifier(self, name: str) -> str:
        """Wrap an identifier in backticks, doubling any embedded backticks,
        for safe use in SQL statements.

        Example:
            >>> resource = ClickHouseResource()
            >>> resource._escape_identifier("my-table")
            '`my-table`'

        """
        return f"`{name.replace('`', '``')}`"

    def escaped_name(self, table_name: str) -> tuple[str, str]:
        """Split a possibly namespace-qualified table name into escaped
        ``(database, table)`` identifiers.

        Ingestion assets address tables as ``<namespace>.<table>`` (for
        example ``raw.platform_events``); the namespace selects the ClickHouse
        database so tables land where dbt sources expect them. A bare name
        falls back to the configured default database.

        Example:
            >>> resource.escaped_name("raw.platform_events")
            ('`raw`', '`platform_events`')

        """
        settings = self._settings()
        if "." in table_name:
            namespace, _, table = table_name.partition(".")
            database = namespace or settings.clickhouse_db
        else:
            database = settings.clickhouse_db
            table = table_name
        return self._escape_identifier(database), self._escape_identifier(table)

    def ensure_table(
        self,
        *,
        table_name: str,
        schema: Any,
        partition_spec: Any = None,
        override_ref: str | None = None,
    ) -> Any:
        """Create the destination table if it does not exist, with optional
        partitioning from (column_name, type) tuples.

        The table name may carry a ``<database>.<table>`` namespace; the
        database is created on demand so ingestion can land in namespaces
        other than the configured default.

        Example:
            >>> from pandera import Schema, Column, Int64
            >>> class MySchema(Schema):
            ...     id = Column(Int64)
            >>> resource = ClickHouseResource()
            >>> resource.ensure_table(table_name="raw.my_table", schema=MySchema)

        """
        database, table = self.escaped_name(table_name)
        if "." in table_name:
            # Ingestion namespaces may target databases that do not exist yet.
            namespace = table_name.partition(".")[0]
            self.command(f"CREATE DATABASE IF NOT EXISTS {self._escape_identifier(namespace)}")

        columns_def = self._schema_to_columns(schema)

        partition_by = ""
        if partition_spec:
            partition_cols = [self._escape_identifier(p[0]) for p in partition_spec]
            partition_by = f"PARTITION BY ({', '.join(partition_cols)})"

        sql = f"CREATE TABLE IF NOT EXISTS {database}.{table} ({columns_def}) ENGINE = MergeTree() {partition_by} ORDER BY tuple()"

        return self.command(sql)

    def columns(self, table_name: str) -> list[tuple[str, str]] | None:
        """Return the name and ClickHouse type of each column, or None without a table.

        ``EXISTS`` fails without permission to see the table, where the system
        tables would show nothing, so a hidden table never looks absent.
        """
        database, table = self.escaped_name(table_name)
        if not int(self.command(f"EXISTS TABLE {database}.{table}")):
            return None
        rows = self.query(f"DESCRIBE TABLE {database}.{table}").rows
        return [(str(row[0]), str(row[1])) for row in rows]

    def observe_table_state(
        self, *, table_name: str, override_ref: str | None = None
    ) -> TableStateObservation:
        """Report whether the table exists and a hash of its columns.

        ClickHouse keeps no table versions, so there is no revision.
        """
        columns = self.columns(table_name)
        if columns is None:
            return TableStateObservation(state="absent")
        return TableStateObservation(
            state="present",
            schema_hash=hashlib.sha256(
                json.dumps(columns, separators=(",", ":")).encode()
            ).hexdigest(),
            metadata={"table_store": "clickhouse"},
        )

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        """Return every table that the user may see as ``database.table``."""
        _refuse_ref(override_ref)
        rows = self.execute(
            "SELECT database, name FROM system.tables WHERE NOT is_temporary "
            "AND engine NOT LIKE '%View' AND lower(database) NOT IN "
            "('system', 'information_schema') ORDER BY database, name"
        )
        return [f"{database}.{table}" for database, table in rows]

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        """Say what a table is made of (``TableInventory``)."""
        _refuse_ref(override_ref)
        database, _, table = table_name.partition(".")
        [[engine, partition_key, sorting_key]] = self.execute(
            "SELECT engine, partition_key, sorting_key FROM system.tables "
            "WHERE database = %s AND name = %s",
            [database, table],
        )
        return TableDetails(
            columns=tuple(
                TableColumn(name, kind, not takes_nulls(kind))
                for name, kind in self.columns(table_name) or []
            ),
            partitioning=((partition_key, "identity"),) if partition_key else (),
            properties={
                "engine": engine,
                **({"sorting key": sorting_key} if sorting_key else {}),
            },
        )

    def append_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        override_ref: str | None = None,
    ) -> dict[str, int]:
        """Read a Parquet file and insert all of its rows into the table.
        Returns the inserted row count.

        Example:
            >>> resource = ClickHouseResource()
            >>> result = resource.append_parquet(
            ...     table_name="events",
            ...     data_path="/data/events.parquet"
            ... )
            >>> result["rows_inserted"]
            1000

        """
        database, table = self.escaped_name(table_name)

        data_path_str = str(data_path)
        df = pd.read_parquet(data_path_str)
        row_count = len(df)

        client = self.get_client()
        try:
            client.insert_df(f"{database}.{table}", df)
        finally:
            client.close()

        return {"rows_inserted": row_count}

    def merge_parquet(
        self,
        *,
        table_name: str,
        data_path: str | Path,
        unique_key: str,
        override_ref: str | None = None,
        deduplication_method: str | None = None,
        deduplication_order_by: str | None = None,
    ) -> dict[str, int]:
        """Upsert Parquet data: delete existing rows whose unique_key matches
        the incoming data, then insert it. Returns inserted and deleted row
        counts. The delete is a background mutation, so readers may
        transiently see both versions of a key. Batch-local duplicate keys
        are deduplicated deterministically before the write.

        Example:
            >>> resource = ClickHouseResource()
            >>> result = resource.merge_parquet(
            ...     table_name="events",
            ...     data_path="/data/events.parquet",
            ...     unique_key="event_id"
            ... )
            >>> result["rows_inserted"], result["rows_deleted"]
            (100, 100)

        """
        database, table = self.escaped_name(table_name)
        key = self._escape_identifier(unique_key)

        data_path_str = str(data_path)

        import pyarrow.parquet as pq
        from phlo.helpers import deduplicate_arrow_by_unique_key

        arrow_table = pq.read_table(data_path_str)
        if unique_key not in arrow_table.schema.names:
            raise ValueError(
                f"Unique key '{unique_key}' not found in data. "
                f"Available columns: {arrow_table.schema.names}"
            )
        arrow_table, _removed = deduplicate_arrow_by_unique_key(
            arrow_table,
            unique_key,
            method=deduplication_method or "last",
            order_by=deduplication_order_by,
        )
        df = arrow_table.to_pandas()
        row_count = len(df)

        unique_keys = df[unique_key].tolist()
        # ALTER TABLE ... DELETE is a background mutation and returns before
        # affected rows are actually removed (mutations_sync is left unset).
        # The insert below therefore races the delete: readers may transiently
        # observe both the old and the new version of a key.
        if unique_keys:
            keys_str = ", ".join(f"'{k}'" for k in unique_keys)
            delete_sql = f"ALTER TABLE {database}.{table} DELETE WHERE {key} IN ({keys_str})"
            self.command(delete_sql)

        client = self.get_client()
        try:
            client.insert_df(f"{database}.{table}", df)
        finally:
            client.close()

        return {"rows_inserted": row_count, "rows_deleted": len(unique_keys)}

    def _schema_to_columns(self, schema: Any) -> str:
        """Render a schema as comma-separated "name type" column definitions.
        Accepts Pandera-style schemas (``columns`` attribute), dataclass-like
        schemas (``fields`` attribute), and pyarrow schemas - the form
        produced by ``schema_from_validation_schema``. Raises TypeError for
        unsupported schema types.

        Example:
            >>> import pyarrow as pa
            >>> resource = ClickHouseResource()
            >>> resource._schema_to_columns(pa.schema([("id", pa.int64())]))
            '`id` Int64'

        """
        if isinstance(schema, pa.Schema):
            columns = [
                f"{self._escape_identifier(field.name)} "
                f"{self._arrow_type_to_clickhouse(field.type)}"
                for field in schema
            ]
            return ", ".join(columns)

        if hasattr(schema, "to_schema"):
            schema = schema.to_schema()

        if hasattr(schema, "columns"):
            columns = []
            for name, col in schema.columns.items():
                ch_type = self._pandas_type_to_clickhouse(col.dtype)
                columns.append(f"{name} {ch_type}")
            return ", ".join(columns)

        if hasattr(schema, "fields"):
            columns = []
            for field in schema.fields:
                ch_type = self._python_type_to_clickhouse(field.type)
                columns.append(f"{field.name} {ch_type}")
            return ", ".join(columns)

        raise TypeError(
            f"Unsupported schema type: {type(schema).__name__}. Expected a schema with 'columns' or 'fields' attribute."
        )

    def _arrow_type_to_clickhouse(self, arrow_type: Any) -> str:
        """Map an arrow type to its ClickHouse type name, defaulting to
        "String" for unrecognized types.

        Example:
            >>> import pyarrow as pa
            >>> resource = ClickHouseResource()
            >>> resource._arrow_type_to_clickhouse(pa.int64())
            'Int64'

        """
        if pa.types.is_timestamp(arrow_type):
            if arrow_type.tz is not None:
                return "DateTime64(6, 'UTC')"
            return "DateTime64(6)"
        if pa.types.is_date(arrow_type):
            return "Date"
        type_map = {
            pa.int8(): "Int8",
            pa.int16(): "Int16",
            pa.int32(): "Int32",
            pa.int64(): "Int64",
            pa.uint8(): "UInt8",
            pa.uint16(): "UInt16",
            pa.uint32(): "UInt32",
            pa.uint64(): "UInt64",
            pa.float32(): "Float32",
            pa.float64(): "Float64",
            pa.bool_(): "Bool",
            pa.string(): "String",
            pa.large_string(): "String",
            pa.binary(): "String",
        }
        return type_map.get(arrow_type, "String")

    def schema_from_arrow(self, arrow_schema: Any) -> pa.Schema:
        """ClickHouse tables are created from the Arrow schema itself."""
        return arrow_schema

    def schema_from_validation_schema(
        self, validation_schema: type[DataFrameModel] | type[Any]
    ) -> pa.Schema:
        """Convert a Pandera validation model to an arrow schema.

        The ClickHouse table store consumes pyarrow schemas for both DDL
        rendering and parquet coercion; reserved DLT and Phlo metadata columns
        are appended so lineage columns land with the data. Raises
        SchemaConversionError when the model cannot be converted.

        Example:
            Convert a Pandera model to an arrow schema::

                resource = ClickHouseResource()
                schema = resource.schema_from_validation_schema(UserSchema)

        """
        from phlo_clickhouse.schema_conversion import pandera_to_arrow

        return pandera_to_arrow(validation_schema)

    def _pandas_type_to_clickhouse(self, dtype: Any) -> str:
        """Map a pandas dtype to its ClickHouse type name, falling back to
        "String" for unrecognized dtypes.

        Example:
            >>> import pandas as pd
            >>> resource = ClickHouseResource()
            >>> resource._pandas_type_to_clickhouse(pd.Int64Dtype())
            'Int64'
            >>> resource._pandas_type_to_clickhouse(pd.StringDtype())
            'String'

        """
        import pandas as pd

        if pd.api.types.is_integer_dtype(dtype):
            return "Int64"
        if pd.api.types.is_float_dtype(dtype):
            return "Float64"
        if pd.api.types.is_bool_dtype(dtype):
            return "UInt8"
        if pd.api.types.is_datetime64_any_dtype(dtype):
            return "DateTime64"
        if pd.api.types.is_string_dtype(dtype):
            return "String"
        return "String"

    def _python_type_to_clickhouse(self, py_type: Any) -> str:
        """Map a Python built-in type to its ClickHouse type name, defaulting
        to "String" for unknown types.

        Example:
            >>> resource = ClickHouseResource()
            >>> resource._python_type_to_clickhouse(int)
            'Int64'
            >>> resource._python_type_to_clickhouse(str)
            'String'

        """
        type_map = {
            int: "Int64",
            float: "Float64",
            str: "String",
            bool: "UInt8",
        }
        return type_map.get(py_type, "String")

    # -- Bringing back dropped tables (DroppedTableStore) -------------------

    def dropped_tables(
        self,
        *,
        since: datetime | None = None,
        table_name: str | None = None,
        ignored: Callable[[str], bool] | None = None,
        override_ref: str | None = None,
    ) -> Iterator[DroppedTable]:
        """Yield the dropped tables that ClickHouse has not deleted yet, the last one first."""
        _refuse_ref(override_ref)
        return dropped_tables(self, since=since, table_name=table_name, ignored=ignored)

    def names_in_use(self, names: Collection[str], *, override_ref: str | None = None) -> set[str]:
        """Return those of ``names`` that a dropped table cannot come back under."""
        _refuse_ref(override_ref)
        return names_in_use(self, names)

    def restore_dropped_table(
        self,
        *,
        dropped: DroppedTable,
        as_name: str | None = None,
        by: str | None = None,
        override_ref: str | None = None,
    ) -> str:
        """Run ``UNDROP TABLE`` for ``dropped``. ClickHouse has nowhere to note ``by``."""
        _refuse_ref(override_ref)
        name = restore_dropped_table(self, dropped, as_name or dropped.table)
        logger.info("clickhouse_table_undropped", table_name=dropped.table, restored_as=name)
        return name

    # -- Retention (RetentionTableStore) ------------------------------------

    def _retention_predicate(
        self, table_name: str, column: str, cutoff: datetime, override_ref: str | None
    ) -> tuple[str, str]:
        """Return ``(qualified table, predicate)`` for rows of ``column`` before ``cutoff``.

        The cutoff literal is formatted for the column's own type. Raises:
        LookupError when the table does not exist, PhloConfigError for a missing
        or non-date column or a branch ref, ValueError for a naive cutoff.
        """
        _refuse_ref(override_ref)
        if cutoff.tzinfo is None:
            raise ValueError("Retention cutoff must be timezone-aware")
        namespace, _, bare = table_name.partition(".")
        if not bare:
            namespace, bare = "", namespace
        database = namespace or self._settings().clickhouse_db
        rows = self.execute(
            "SELECT name, type FROM system.columns WHERE database = %s AND table = %s",
            [database, bare],
        )
        if not rows:
            raise LookupError(f"table {table_name} does not exist yet")
        types = {str(name): str(kind) for name, kind in rows}
        if column not in types:
            raise PhloConfigError(
                message=f"retention column {column!r} is not in the table",
                suggestions=["Name an existing date or timestamp column"],
            )
        column_type = types[column]
        column_type = plain_type(column_type)
        moment = cutoff.astimezone(UTC)
        if column_type.startswith("DateTime"):
            literal = f"toDateTime64('{moment.replace(tzinfo=None).isoformat(sep=' ')}', 6, 'UTC')"
        elif column_type in ("Date", "Date32"):
            # A date compares with the cutoff's date, as on every other store:
            # rows dated on the cutoff day are kept.
            literal = f"toDate('{moment.date().isoformat()}')"
        elif column_type in ("String", "FixedString"):
            # ISO-8601 text sorts chronologically (for example _phlo_partition_date).
            literal = f"'{moment.date().isoformat()}'"
        else:
            raise PhloConfigError(
                message=f"retention column {column!r} is {types[column]}, not a date or timestamp",
                suggestions=["Age rows by a Date, DateTime or ISO date String column"],
            )
        qualified = f"{self._escape_identifier(database)}.{self._escape_identifier(bare)}"
        return qualified, f"{self._escape_identifier(column)} < {literal}"

    def count_rows_older_than(
        self, *, table_name: str, column: str, cutoff: datetime, override_ref: str | None = None
    ) -> int:
        """Return how many rows have ``column`` before the timezone-aware ``cutoff``."""
        qualified, predicate = self._retention_predicate(table_name, column, cutoff, override_ref)
        rows = self.execute(f"SELECT count() FROM {qualified} WHERE {predicate}")
        return int(rows[0][0]) if rows else 0

    def delete_rows_older_than(
        self, *, table_name: str, column: str, cutoff: datetime, override_ref: str | None = None
    ) -> dict[str, int]:
        """Delete rows with ``column`` before ``cutoff`` and wait until the parts are rewritten.

        A synchronous mutation (``mutations_sync = 2``) rewrites the affected
        parts on every replica before returning, so the rows are gone from disk.
        """
        qualified, predicate = self._retention_predicate(table_name, column, cutoff, override_ref)
        rows = self.execute(f"SELECT count() FROM {qualified} WHERE {predicate}")
        matched = int(rows[0][0]) if rows else 0
        if matched:
            self.command(
                f"ALTER TABLE {qualified} DELETE WHERE {predicate} SETTINGS mutations_sync = 2"
            )
        logger.info("clickhouse_retention_delete_completed", table_name=table_name, rows=matched)
        return {"rows_deleted": matched}

    def expire_history(
        self,
        *,
        table_name: str,
        older_than_hours: int,
        dry_run: bool = True,
        override_ref: str | None = None,
    ) -> dict[str, Any]:
        """Report that there is no history to expire: ClickHouse keeps none."""
        return {"status": "noop", "snapshots_expired": 0, "detail": _RETENTION_HISTORY_DETAIL}
