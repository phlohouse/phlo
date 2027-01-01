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
import uuid
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import clickhouse_connect
import pyarrow as pa
import pyarrow.parquet as pq
from phlo.capabilities import CapabilitySupport
from phlo.capabilities.interfaces import (
    DroppedTable,
    EngineSession,
    QueryPreviewResult,
    QueryRows,
    TableDetails,
    TableExport,
    TableStateObservation,
    TableStore,
)
from phlo.capabilities.interfaces import TableColumn as DescribedColumn
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.plugins.stack_hosts import is_stack_host

from phlo_clickhouse import transfer
from phlo_clickhouse.columns import (
    TableColumn,
    column_definitions,
    fitted,
    insert_rows,
    partition_key,
    quote_identifier,
    unwrapped,
)
from phlo_clickhouse.dropped import dropped_tables, names_in_use, restore_dropped_table
from phlo_clickhouse.settings import get_settings as get_clickhouse_settings

if TYPE_CHECKING:
    from clickhouse_connect.driver import Client
    from pandera.pandas import DataFrameModel

logger = get_logger(__name__)

# Tables that a merge loads its rows into first. The export destination and undrop skip them.
STAGING_PREFIX = "_phlo_staging_"
# A load of a year by day makes 365 partitions, and ClickHouse stops at 100 by default.
_INSERT_SETTINGS = {"max_partitions_per_insert_block": 1000}
# What text dates must look like to sort in the order of time.
_ISO_DATE = "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[^0-9])"
_RETENTION_HISTORY_DETAIL = (
    "ClickHouse keeps no table history: the retention delete already removed the rows from disk"
)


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

        ClickHouse has databases, not catalogues, so the default database is a
        named option. ``read_only`` callers rely on the user's own grants.
        """
        del read_only
        if ref:
            raise PhloConfigError(message="ClickHouse keeps no private copies of the lakehouse")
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

    def dbt_connection_output(
        self, *, user: str, password: str, host: str, port: int, schema: str, threads: int
    ) -> dict[str, Any]:
        """Return the output for dbt-clickhouse, which takes no catalogue or sign-in method."""
        return {
            "type": "clickhouse",
            "user": user,
            "password": password,
            "host": host,
            "port": port,
            "schema": schema,
            "threads": threads,
        }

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
                column_types=[
                    getattr(dtype, "name", None) or str(dtype) for dtype in result.column_types
                ],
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
            except Exception as exc:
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
        """Wrap an identifier in backticks for safe use in SQL statements.

        Example:
            >>> resource = ClickHouseResource()
            >>> resource._escape_identifier("my-table")
            '`my-table`'

        """
        return quote_identifier(name)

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
        partition_spec: Sequence[tuple[str, str] | str] | None = None,
        override_ref: str | None = None,
    ) -> Any:
        """Create the table from a ``pyarrow.Schema``, or bring an existing one up to it.

        A column that the schema has and the table lacks is added, empty for the
        rows that are there. One that may now be empty is changed to allow it. A
        column of another type is refused. ``partition_spec`` holds
        ``(column, transform)`` pairs, with ``identity``, ``year``, ``month``,
        ``day`` or ``hour``, and counts only when the table is created.

        The table name may carry a ``<database>.<table>`` namespace; the
        database is created on demand so ingestion can land in namespaces
        other than the configured default.

        Example:
            >>> resource = ClickHouseResource()
            >>> schema = pa.schema([("id", pa.int64()), ("at", pa.timestamp("us", tz="UTC"))])
            >>> resource.ensure_table(
            ...     table_name="raw.my_table", schema=schema, partition_spec=[("at", "day")]
            ... )

        """
        _refuse_ref(override_ref)
        if not isinstance(schema, pa.Schema):
            raise TypeError(
                f"Unsupported schema type: {type(schema).__name__}. Expected a pyarrow.Schema."
            )
        database, table = self.escaped_name(table_name)
        if "." in table_name:
            # Ingestion namespaces may target databases that do not exist yet.
            self.command(f"CREATE DATABASE IF NOT EXISTS {database}")
        key, nullable_key = partition_key(partition_spec, schema)
        partition_by = f" PARTITION BY ({key})" if key else ""
        settings = " SETTINGS allow_nullable_key = 1" if nullable_key else ""
        self.command(
            f"CREATE TABLE IF NOT EXISTS {database}.{table} "
            f"({', '.join(column_definitions(schema))}) "
            f"ENGINE = MergeTree(){partition_by} ORDER BY tuple(){settings}"
        )
        self._add_missing_columns(table_name, schema)

    def _add_missing_columns(self, table_name: str, schema: pa.Schema) -> None:
        """Fit an existing table to ``schema``; nothing to do right after it was created."""
        target = ".".join(self.escaped_name(table_name))
        existing = {column.name: column for column in self._columns(table_name)}
        changes: list[str] = []
        for item, definition in zip(schema, column_definitions(schema), strict=True):
            name = quote_identifier(item.name)
            kind = unwrapped(definition[len(name) + 1 :])
            column = existing.get(item.name)
            if column is None:
                # The rows that are there have no value for it.
                changes.append(f"ADD COLUMN IF NOT EXISTS {name} Nullable({kind})")
            elif column.base_type != kind and (column.base_type, kind) != ("Date", "Date32"):
                raise PhloConfigError(
                    message=(
                        f"The column {item.name} of {table_name} is {column.base_type}, "
                        f"and the schema now says {kind}"
                    ),
                    suggestions=[
                        "Add the values under a new column name",
                        f"Or change the table: ALTER TABLE {target} MODIFY COLUMN {name} {kind}",
                    ],
                )
            elif item.nullable and not column.nullable:
                changes.append(f"MODIFY COLUMN {name} Nullable({kind})")
        if changes:
            self.command(f"ALTER TABLE {target} {', '.join(changes)}")
            logger.info("clickhouse_table_evolved", table_name=table_name, changes=changes)

    def _columns(self, table_name: str) -> list[TableColumn]:
        rows = self.query(f"DESCRIBE TABLE {'.'.join(self.escaped_name(table_name))}").rows
        return [TableColumn(str(row[0]), str(row[1]), bool(row[2])) for row in rows]

    def columns(self, table_name: str) -> list[TableColumn] | None:
        """Return the columns of a table, or None when there is no such table.

        ``EXISTS`` fails without permission to see the table, where the system
        tables would show nothing, so a hidden table never looks absent.
        """
        database, table = self.escaped_name(table_name)
        if not int(self.command(f"EXISTS TABLE {database}.{table}")):
            return None
        return self._columns(table_name)

    def observe_table_state(
        self, *, table_name: str, override_ref: str | None = None
    ) -> TableStateObservation:
        """Report whether the table exists and a hash of its columns.

        ClickHouse keeps no table versions, so there is no revision.
        """
        _refuse_ref(override_ref)
        columns = self.columns(table_name)
        if columns is None:
            return TableStateObservation(state="absent")
        return TableStateObservation(
            state="present",
            schema_hash=hashlib.sha256(
                json.dumps([column[:2] for column in columns], separators=(",", ":")).encode()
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
        return [
            f"{database}.{table}"
            for database, table in rows
            if not table.startswith(STAGING_PREFIX)
        ]

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        """Say what a table is made of (``TableInventory``)."""
        _refuse_ref(override_ref)
        database, _, table = table_name.partition(".")
        [[engine, partitioned_by, sorting_key]] = self.execute(
            "SELECT engine, partition_key, sorting_key FROM system.tables "
            "WHERE database = %s AND name = %s",
            [database, table],
        )
        return TableDetails(
            columns=tuple(
                DescribedColumn(column.name, column.type, not column.nullable)
                for column in self.columns(table_name) or []
            ),
            partitioning=((partitioned_by, "identity"),) if partitioned_by else (),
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
        _refuse_ref(override_ref)
        data = fitted(pq.read_table(str(data_path)), self._columns(table_name), table_name)
        database, table = self.escaped_name(table_name)
        self._insert(f"{database}.{table}", data)
        return {"rows_inserted": data.num_rows}

    def _insert(self, target: str, data: pa.Table) -> None:
        if not data.num_rows:
            return
        client = self.get_client()
        try:
            insert_rows(client, target, data, _INSERT_SETTINGS)
        finally:
            client.close()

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
        """Upsert Parquet data: replace the rows whose unique_key is in the incoming data.

        The rows are loaded into a table of their own first, with the same columns
        and partitions. Data that the table cannot take fails there, before the old
        rows are deleted. ClickHouse has no transaction over two statements, so for
        a moment readers see neither version of a key. Batch-local duplicate keys
        are deduplicated deterministically, and a key without a value is refused.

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
        from phlo.helpers import deduplicate_arrow_by_unique_key

        _refuse_ref(override_ref)
        data = pq.read_table(str(data_path))
        if unique_key not in data.schema.names:
            raise ValueError(
                f"Unique key '{unique_key}' not found in data. "
                f"Available columns: {data.schema.names}"
            )
        if empty := data.column(unique_key).null_count:
            raise ValueError(
                f"The unique key {unique_key} of {table_name} has no value in {empty} of "
                f"{data.num_rows} rows. Rows without a key cannot be merged."
            )
        data, _removed = deduplicate_arrow_by_unique_key(
            data,
            unique_key,
            method=deduplication_method or "last",
            order_by=deduplication_order_by,
        )
        data = fitted(data, self._columns(table_name), table_name)
        if not data.num_rows:
            return {"rows_inserted": 0, "rows_deleted": 0}

        database, table = self.escaped_name(table_name)
        target = f"{database}.{table}"
        staged = f"{database}.{quote_identifier(STAGING_PREFIX + uuid.uuid4().hex)}"
        key = self._escape_identifier(unique_key)
        names = ", ".join(quote_identifier(name) for name in data.schema.names)
        self.command(f"CREATE TABLE {staged} AS {target}")
        try:
            self._insert(staged, data)
            replaced = f"{key} IN (SELECT {key} FROM {staged})"
            deleted = int(self.command(f"SELECT count() FROM {target} WHERE {replaced}"))
            if deleted:
                self.command(
                    f"ALTER TABLE {target} DELETE WHERE {replaced} "
                    "SETTINGS mutations_sync = 2, allow_nondeterministic_mutations = 1"
                )
        except Exception:
            self.command(f"DROP TABLE IF EXISTS {staged} SYNC")
            raise
        # The old rows are gone from here on, so the new ones stay in the staging table
        # until they are in the table itself.
        try:
            self.command(
                f"INSERT INTO {target} ({names}) SELECT {names} FROM {staged} "
                "SETTINGS max_partitions_per_insert_block = 1000"
            )
        except Exception as exc:
            raise RuntimeError(
                f"The new rows of {table_name} are not in it yet, and the rows that they "
                f"replace are deleted. They are kept in {staged}. Run the load again, or copy "
                "them from there."
            ) from exc
        self.command(f"DROP TABLE IF EXISTS {staged} SYNC")
        return {"rows_inserted": data.num_rows, "rows_deleted": deleted}

    def schema_from_arrow(self, arrow_schema: Any) -> pa.Schema:
        """ClickHouse tables are created from the Arrow schema itself."""
        return arrow_schema

    def schema_from_validation_schema(
        self, validation_schema: type[DataFrameModel] | type[Any]
    ) -> pa.Schema:
        """Convert a Pandera validation model to an arrow schema.

        The ClickHouse table store consumes pyarrow schemas for both DDL
        rendering and parquet coercion; reserved DLT and phlo metadata columns
        are appended so lineage columns land with the data. Raises
        SchemaConversionError when the model cannot be converted.

        Example:
            Convert a Pandera model to an arrow schema::

                resource = ClickHouseResource()
                schema = resource.schema_from_validation_schema(UserSchema)

        """
        from phlo_clickhouse.schema_conversion import pandera_to_arrow

        return pandera_to_arrow(validation_schema)

    # -- Copying between stores (TableTransferStore) and out of backups ------

    def count_rows(self, *, table_name: str, override_ref: str | None = None) -> int:
        """Return the table's exact row count."""
        _refuse_ref(override_ref)
        return int(self.command(f"SELECT count() FROM {'.'.join(self.escaped_name(table_name))}"))

    def export_table(
        self, *, table_name: str, directory: Path, override_ref: str | None = None
    ) -> TableExport:
        """Write the table's rows as Parquet files, with its own definition in their schema."""
        _refuse_ref(override_ref)
        return transfer.export_table(self, table_name, directory)

    def import_table(
        self, *, export: TableExport, replace: bool = False, override_ref: str | None = None
    ) -> dict[str, int]:
        """Create the table from the export, or replace the one that is there in one step.

        One that came from ClickHouse gets back its engine, keys and types.
        """
        _refuse_ref(override_ref)
        return transfer.import_table(self, export, replace=replace, staging=STAGING_PREFIX)

    def outside_backup(self) -> str | None:
        """The server, when it is not the project's own (``OutsideTableStore``)."""
        host = self.host or self._settings().clickhouse_host
        return None if is_stack_host(host) else f"the ClickHouse server {host}"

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
        column_type = unwrapped(types[column])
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
            self._refuse_other_text(table_name, database, bare, column)
        else:
            raise PhloConfigError(
                message=f"retention column {column!r} is {types[column]}, not a date or timestamp",
                suggestions=["Age rows by a Date, DateTime or ISO date String column"],
            )
        qualified = f"{self._escape_identifier(database)}.{self._escape_identifier(bare)}"
        return qualified, f"{self._escape_identifier(column)} < {literal}"

    def _refuse_other_text(self, table_name: str, database: str, table: str, column: str) -> None:
        """Refuse text that does not sort by time, such as ``25/12/2026``."""
        name = self._escape_identifier(column)
        rows = self.execute(
            f"SELECT count(), any({name}) FROM {self._escape_identifier(database)}."
            f"{self._escape_identifier(table)} WHERE isNotNull({name}) "
            f"AND NOT match(toString({name}), '{_ISO_DATE}')"
        )
        if rows and int(rows[0][0]):
            raise PhloConfigError(
                message=(
                    f"retention column {column!r} of {table_name} holds text that is not a date "
                    f"such as 2026-12-01: {rows[0][1]!r} ({rows[0][0]} rows). Nothing was deleted"
                ),
                suggestions=["Age rows by a date or timestamp column, or by ISO dates"],
            )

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
        _refuse_ref(override_ref)
        return {"status": "noop", "snapshots_expired": 0, "detail": _RETENTION_HISTORY_DETAIL}
