"""Hand a table over as Parquet files, and take one in (``TableTransferStore``).

The files hold values that any table store can read. A ClickHouse table is more than its
values: it has an engine, a sorting key and types that nothing else knows. The export
carries how the table was made along in its Arrow schema, so that one that comes back to
ClickHouse is the same table again.
"""

from __future__ import annotations

import re
import uuid
from typing import TYPE_CHECKING, Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq
from phlo.capabilities.interfaces import TableExport
from phlo.exceptions import PhloConfigError

from phlo_clickhouse.columns import (
    TableColumn,
    fitted,
    insert_file,
    insert_rows,
    quote_identifier,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

EXPORT_BATCH_ROWS = 1_000_000
# Where the Arrow schema of an export keeps the table's own definition.
_DEFINITION = b"phlo.clickhouse.definition"
# Rows are stored as they come: an engine that merges equal keys has done so already.
_INSERT_SETTINGS = {"max_partitions_per_insert_block": 1000, "optimize_on_insert": 0}
_PLAIN_ENGINES = {"MergeTree", "ReplicatedMergeTree", "SharedMergeTree"}
_READ_SETTINGS = {"output_format_arrow_string_as_string": 1}
# Types that other stores do not know, or that Arrow gets as a bare number, and what says
# the same: the text that ClickHouse reads back, and a time with its zone.
_PORTABLE = (
    (re.compile(r"\bEnum(?:8|16)\((?:'(?:\\.|''|[^'\\])*'\s*=\s*-?\d+[,\s]*)+\)"), "String"),
    (re.compile(r"\b(?:UUID|IPv4|IPv6|U?Int(?:128|256))\b"), "String"),
    (re.compile(r"\bDateTime\('([^']+)'\)"), r"DateTime64(0, '\1')"),
    (re.compile(r"\bDateTime\b(?!\()"), "DateTime64(0)"),
)
_TEXT = re.compile(r"'(?:\\.|[^'\\])*'")
# The names of types in a type: not the names of a tuple's parts, which a space follows.
_TYPE_WORD = re.compile(r"([A-Za-z]\w*)\s*(?=[(,)]|$)")
_KNOWN = re.compile(
    r"(Bool|U?Int(8|16|32|64)|Float(32|64)|Date|Date32|DateTime64|Decimal(32|64|128|256)?"
    r"|String|FixedString|Array|Map|Tuple|Nullable|LowCardinality)"
)
_TRANSFORMS = (
    (re.compile(r"\(?toYYYYMMDD\((.+?)\) \* 100\)? \+ toHour\(.+\)"), "hour"),
    (re.compile(r"toYYYYMMDD\((.+)\)"), "day"),
    (re.compile(r"toDate\((.+)\)"), "day"),
    (re.compile(r"toYYYYMM\((.+)\)"), "month"),
    (re.compile(r"toYear\((.+)\)"), "year"),
)


class _Store(Protocol):
    """What this module asks of a ClickHouse resource."""

    def execute(self, sql: str, params: Iterable[object] | None = None) -> list[list[Any]]: ...

    def command(self, sql: str) -> Any: ...

    def get_client(self) -> Any: ...

    def columns(self, table_name: str) -> list[TableColumn] | None: ...

    def escaped_name(self, table_name: str) -> tuple[str, str]: ...

    def count_rows(self, *, table_name: str) -> int: ...

    def ensure_table(self, *, table_name: str, schema: Any, partition_spec: Any) -> Any: ...


def _read_expression(name: str, kind: str) -> str:
    """The column in a form that means the same in every store."""
    column = quote_identifier(name)
    if summary := re.fullmatch(r"SimpleAggregateFunction\(\w+, (.+)\)", kind, re.DOTALL):
        kind = summary.group(1)
    if kind.startswith("LowCardinality("):
        kind = kind.removeprefix("LowCardinality(")[:-1]
    portable = kind
    for pattern, replacement in _PORTABLE:
        portable = pattern.sub(replacement, portable)
    words = _TYPE_WORD.findall(_TEXT.sub("", portable))
    if {"Variant", "Dynamic"} & set(words):
        # Text does not tell the number 5 from the text '5'.
        raise PhloConfigError(
            message=f"Column {name} has the type {kind}, whose values cannot be copied to files"
        )
    if any(not _KNOWN.fullmatch(word) for word in words):
        return f"toString({column}) AS {column}"
    if portable == kind:
        return column
    escaped = portable.replace("\\", "\\\\").replace("'", "\\'")
    return f"CAST({column}, '{escaped}') AS {column}"


def _partitioning(key: str, columns: list[str]) -> tuple[tuple[str, str], ...]:
    """A partition key as column and transform; parts that only ClickHouse knows are left out."""
    parts, depth, start = [], 0, 0
    key = key.removeprefix("tuple")
    key = key[1:-1] if key.startswith("(") and key.endswith(")") and ", " in key else key
    for index, letter in enumerate(key + ","):
        depth += {"(": 1, ")": -1}.get(letter, 0)
        if letter == "," and depth == 0:
            parts.append(key[start:index].strip())
            start = index + 1
    found = []
    for part in parts:
        matched = next(
            ((hit.group(1), name) for how, name in _TRANSFORMS if (hit := how.fullmatch(part))),
            (part, "identity"),
        )
        if (column := matched[0].strip("`")) in columns:
            found.append((column, matched[1]))
    return tuple(found)


def _definition(store: _Store, table_name: str) -> tuple[str, str, str]:
    """What follows the table's name in its ``CREATE TABLE``, its partition key and engine."""
    database, _, table = table_name.partition(".")
    [[query, partition_key, engine]] = store.execute(
        "SELECT create_table_query, partition_key, engine FROM system.tables "
        "WHERE database = %s AND name = %s",
        [database, table],
    )
    return str(query)[str(query).index(" (`") + 1 :], str(partition_key), str(engine)


def _batches(store: _Store, sql: str) -> Iterator[pa.Table]:
    """The rows of a query in tables of at most about a million."""
    client = store.get_client()
    try:
        with client.query_arrow_stream(sql, settings=_READ_SETTINGS) as stream:
            pending: list[pa.RecordBatch] = []
            for batch in stream:
                pending.append(batch)
                if sum(one.num_rows for one in pending) >= EXPORT_BATCH_ROWS:
                    yield pa.Table.from_batches(pending)
                    pending = []
            if pending:
                yield pa.Table.from_batches(pending)
    finally:
        client.close()


def export_table(store: _Store, table_name: str, directory: Path) -> TableExport:
    """Write the table's rows as Parquet files; one query, so they are of one moment."""
    columns = store.columns(table_name)
    if columns is None:
        raise PhloConfigError(message=f"There is no table {table_name}")
    definition, partition_key, engine = _definition(store, table_name)
    directory.mkdir(parents=True, exist_ok=True)
    target = ".".join(store.escaped_name(table_name))
    # What ClickHouse works out by itself is not in a SELECT *, and cannot be written either.
    client = store.get_client()
    try:
        stored = set(client.query_arrow(f"SELECT * FROM {target} LIMIT 0").schema.names)
        values = [_read_expression(one.name, one.type) for one in columns if one.name in stored]
        # An engine that merges equal keys some time later shows here what it comes to.
        merges = engine.endswith("MergeTree") and engine not in _PLAIN_ENGINES
        sql = f"SELECT {', '.join(values)} FROM {target}{' FINAL' if merges else ''}"
        schema = client.query_arrow(f"{sql} LIMIT 0", settings=_READ_SETTINGS).schema
    finally:
        client.close()
    files: list[Path] = []
    rows = 0
    for data in _batches(store, sql):
        files.append(directory / f"part-{len(files):05d}.parquet")
        pq.write_table(data, files[-1])
        rows += data.num_rows
    if not files:
        # An empty table still exports one file, so replacing with it empties the target.
        files.append(directory / "part-00000.parquet")
        pq.write_table(schema.empty_table(), files[-1])
    return TableExport(
        table_name=table_name,
        schema=schema.with_metadata({_DEFINITION: definition.encode()}),
        files=tuple(files),
        rows=rows,
        partition_spec=_partitioning(partition_key, schema.names),
    )


def import_table(
    store: _Store, export: TableExport, *, replace: bool, staging: str
) -> dict[str, int]:
    """Load the export into a table of its own, which then takes the name in one step.

    Until that step, and when anything before it fails, the old table is as it was. It
    stays in ``system.dropped_tables`` for a while afterwards.
    """
    name = export.table_name
    exists = store.columns(name) is not None
    before = store.count_rows(table_name=name) if exists else 0
    if before and not replace:
        raise PhloConfigError(
            message=f"Table {name} already has {before} rows",
            suggestions=["Pass --replace to replace them"],
        )
    namespace = name.partition(".")[0]
    database, table = store.escaped_name(name)
    loading = f"{namespace}.{staging}{uuid.uuid4().hex}"
    loading_target = ".".join(store.escaped_name(loading))
    store.command(f"CREATE DATABASE IF NOT EXISTS {database}")
    definition = (export.schema.metadata or {}).get(_DEFINITION)
    try:
        if definition is not None:
            store.command(f"CREATE TABLE {loading_target} {definition.decode()}")
        else:
            store.ensure_table(
                table_name=loading, schema=export.schema, partition_spec=export.partition_spec
            )
        columns = store.columns(loading) or []
        client = store.get_client()
        try:
            for path in export.files:
                if definition is None:
                    data = fitted(pq.read_table(path), columns, name)
                    insert_rows(client, loading_target, data, _INSERT_SETTINGS)
                else:
                    with path.open("rb") as file:
                        insert_file(
                            client, loading_target, export.schema.names, file, _INSERT_SETTINGS
                        )
        finally:
            client.close()
        if exists:
            store.command(f"EXCHANGE TABLES {loading_target} AND {database}.{table}")
        else:
            store.command(f"RENAME TABLE {loading_target} TO {database}.{table}")
    finally:
        # After the exchange this is the old table.
        store.command(f"DROP TABLE IF EXISTS {loading_target}")
    return {"rows_inserted": export.rows, "rows_deleted": before}
