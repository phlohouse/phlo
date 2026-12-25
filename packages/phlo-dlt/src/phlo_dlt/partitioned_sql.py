"""Helpers for partitioned SQL sources used by DLT ingestion workflows.

Loads a caller-configured SQL template, binds per-partition window bounds
and parameters, executes it on a short-lived connection, and yields rows with
normalized snake_case keys wrapped as a DLT resource or source. Connections
and cursors are closed quietly, even when row iteration fails.

The DLT resource hands each fetched batch to DLT as an Arrow table, typed the
way DLT types Python rows (ISO timestamp strings and naive datetimes become
UTC timestamps, decimals use DLT's default precision). DLT normalizes Arrow
tables without a per-row Python pass, which is about eight times faster.
A batch Arrow cannot hold that way (nested values, mixed types, integers
past 64 bits) goes to DLT as rows instead, and so does the rest of the
partition, so DLT's own coercion and variant columns decide those values.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

ConnectFactory = Callable[[], Any]


@dataclass(frozen=True, slots=True)
class PartitionWindow:
    """Partition bounds passed into a source SQL template."""

    partition_key: str
    start: Any
    end: Any


@dataclass(frozen=True, slots=True)
class PartitionedSqlConfig:
    """Configuration for extracting normalized rows from one SQL partition."""

    sql_template_path: str | Path | None = None
    sql_template_package: str | None = None
    sql_template_name: str | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    row_defaults: Mapping[str, Any] = field(default_factory=dict)
    fetch_size: int = 1000

    def __post_init__(self) -> None:
        if self.fetch_size < 1:
            raise ValueError("fetch_size must be at least 1")
        if self.sql_template_path is None and not (
            self.sql_template_package and self.sql_template_name
        ):
            raise ValueError(
                "Provide sql_template_path or both sql_template_package and sql_template_name"
            )


def load_sql_template(config: PartitionedSqlConfig) -> str:
    """Load the configured SQL template from a path or installed package resources."""
    if config.sql_template_path is not None:
        path = Path(config.sql_template_path)
        if not path.exists():
            raise FileNotFoundError(f"SQL template not found: {path}")
        return path.read_text(encoding="utf-8")

    assert config.sql_template_package is not None
    assert config.sql_template_name is not None
    try:
        return (
            resources.files(config.sql_template_package)
            .joinpath(config.sql_template_name)
            .read_text(encoding="utf-8")
        )
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        template = f"{config.sql_template_package}:{config.sql_template_name}"
        raise FileNotFoundError(f"SQL template not found: {template}") from exc


def normalize_column_name(name: str) -> str:
    """Normalize source column labels to stable snake_case row keys."""
    normalized = re.sub(r"[^0-9A-Za-z]+", "_", str(name)).strip("_").lower()
    if not normalized:
        normalized = "column"
    if normalized[0].isdigit():
        normalized = f"_{normalized}"
    return normalized


def _normalized_columns(description: Any) -> list[str]:
    names: list[str] = []
    seen: dict[str, int] = {}
    for column in description or []:
        raw_name = (
            column[0] if isinstance(column, (tuple, list)) else getattr(column, "name", column)
        )
        normalized = normalize_column_name(str(raw_name))
        count = seen.get(normalized, 0)
        seen[normalized] = count + 1
        names.append(normalized if count == 0 else f"{normalized}_{count + 1}")
    return names


def _close_quietly(resource: Any) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        close()


def _bind_params(config: PartitionedSqlConfig, window: PartitionWindow) -> dict[str, Any]:
    params = dict(config.params)
    params.update(
        {
            "partition_key": window.partition_key,
            "partition_start": window.start,
            "partition_end": window.end,
        }
    )
    return params


def run_partitioned_sql(
    config: PartitionedSqlConfig,
    *,
    window: PartitionWindow,
    connect: ConnectFactory,
) -> Iterator[dict[str, Any]]:
    """Execute configured SQL for one partition and yield normalized row dictionaries."""
    sql = load_sql_template(config)
    connection = connect()
    cursor = connection.cursor()
    try:
        cursor.execute(sql, _bind_params(config, window))
        columns = _normalized_columns(getattr(cursor, "description", None))
        base_defaults = {"partition_date": window.partition_key}
        base_defaults.update(config.row_defaults)

        while True:
            rows = cursor.fetchmany(config.fetch_size)
            if not rows:
                break
            for row in rows:
                values = dict(zip(columns, row, strict=False))
                normalized_row = dict(base_defaults)
                normalized_row.update(values)
                yield normalized_row
    finally:
        _close_quietly(cursor)
        _close_quietly(connection)


# DLT's defaults for Python rows: decimals without explicit precision, and
# timezone-aware UTC timestamps for datetimes and detected ISO strings.
_DECIMAL = pa.decimal128(38, 9)
_TIMESTAMP = pa.timestamp("us", "UTC")
_ARROW_ERRORS = (pa.ArrowException, TypeError, ValueError, OverflowError)


def _array(values: list[Any]) -> pa.Array:
    """Infer an Arrow array, converting timezone-aware datetimes to UTC in Python.

    Once Pandera is imported, pyarrow 26 stores aware datetimes at their
    local wall-clock time as if it were UTC, shifting them by their offset.
    """
    array = pa.array(values)
    if not (pa.types.is_timestamp(array.type) and array.type.tz):
        return array
    utc = [
        value.astimezone(UTC).replace(tzinfo=None)
        if isinstance(value, datetime) and value.tzinfo is not None
        else value
        for value in values
    ]
    return pa.array(utc, type=pa.timestamp("us")).cast(_TIMESTAMP)


def _is_iso_timestamp(value: Any) -> bool:
    from dlt.common.schema.detections import is_iso_timestamp

    return bool(is_iso_timestamp(type(value), value))


def _timestamps_from_strings(array: pa.Array) -> pa.Array:
    try:
        return pc.cast(array, _TIMESTAMP)
    except pa.ArrowInvalid:
        # Strings without an offset are UTC wall-clock times, as DLT reads them.
        return pc.cast(pc.cast(array, pa.timestamp("us")), _TIMESTAMP)


def _dlt_typed(array: pa.Array, *, detect_timestamps: bool) -> pa.Array | None:
    """Return ``array`` with the type DLT gives such Python values, or None."""
    kind = array.type
    if pa.types.is_timestamp(kind):
        return array.cast(pa.timestamp("us", kind.tz)).cast(_TIMESTAMP)
    if pa.types.is_decimal(kind):
        return array.cast(_DECIMAL)
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        if detect_timestamps:
            first = next((value for value in array.to_pylist() if value is not None), None)
            if first is not None and _is_iso_timestamp(first):
                return _timestamps_from_strings(array)
        return array.cast(pa.string())
    if pa.types.is_null(kind) or pa.types.is_boolean(kind) or pa.types.is_date32(kind):
        return array
    if pa.types.is_integer(kind) or pa.types.is_floating(kind):
        return array
    if pa.types.is_time(kind) or pa.types.is_binary(kind):
        return array
    # Nested and other values are typed by DLT's own row normalizer.
    return None


_HINT_TYPES = {
    "text": pa.string(),
    "bigint": pa.int64(),
    "double": pa.float64(),
    "bool": pa.bool_(),
    "timestamp": _TIMESTAMP,
    "date": pa.date32(),
    "binary": pa.binary(),
}


def _hinted_type(hint: Mapping[str, Any]) -> pa.DataType | None:
    """Return the Arrow type DLT stages for a column ``data_type`` hint, or None."""
    data_type = hint.get("data_type")
    if data_type == "decimal":
        return pa.decimal128(
            hint.get("precision") or 38, 9 if hint.get("scale") is None else hint["scale"]
        )
    return _HINT_TYPES.get(str(data_type))


def column_hints(resource: Any) -> dict[str, Mapping[str, Any]]:
    """Return the resource's column hints that name a data type."""
    try:
        columns = resource.compute_table_schema().get("columns", {})
    except Exception:  # noqa: BLE001  # reason: dynamic hints need an item; rows apply them
        return {}
    return {name: hint for name, hint in columns.items() if hint.get("data_type")}


class _ArrowBatches:
    """Turn fetched rows into Arrow tables with the column types fixed by the first batch.

    Column ``data_type`` hints fix a column's type up front, as DLT coerces
    rows to them; DLT does not coerce Arrow tables, so this does.
    """

    def __init__(self, names: list[str], hints: Mapping[str, Mapping[str, Any]]) -> None:
        self.names = names
        self.types: dict[str, pa.DataType] = {}
        self.usable = True
        for name, hint in hints.items():
            hinted = _hinted_type(hint)
            if hinted is None:
                self.usable = False  # A type only DLT's row coercion produces.
            else:
                self.types[name] = hinted

    def table(self, columns: dict[str, list[Any]]) -> pa.Table | None:
        """Return one batch as a table, or None when Arrow cannot hold it as DLT would."""
        arrays: dict[str, pa.Array] = {}
        found: dict[str, pa.DataType] = {}
        try:
            for name in self.names:
                array = self._column(name, columns[name])
                if array is None:
                    return None
                if pa.types.is_null(array.type):
                    continue  # DLT adds no column until it sees a value.
                arrays[name] = array
                found.setdefault(name, array.type)
        except _ARROW_ERRORS:
            return None
        self.types.update(found)
        return pa.table(arrays)

    def _column(self, name: str, values: list[Any]) -> pa.Array | None:
        known = self.types.get(name)
        inferred = _array(values)
        if known is None:
            return _dlt_typed(inferred, detect_timestamps=True)
        if pa.types.is_null(inferred.type):
            return pa.nulls(len(values), type=known)
        if known == pa.string():
            # DLT keeps text-hinted strings as they are; other values it renders itself.
            return inferred if pa.types.is_string(inferred.type) else None
        if pa.types.is_string(inferred.type):
            if known == _TIMESTAMP:
                return _timestamps_from_strings(inferred)
            return inferred.cast(known, safe=True)
        typed = _dlt_typed(inferred, detect_timestamps=False)
        return None if typed is None else typed.cast(known, safe=True)


def run_partitioned_sql_batches(
    config: PartitionedSqlConfig,
    *,
    window: PartitionWindow,
    connect: ConnectFactory,
    hints: Mapping[str, Mapping[str, Any]] | None = None,
) -> Iterator[pa.Table | dict[str, Any]]:
    """Execute configured SQL for one partition and yield Arrow batches for DLT.

    Rows match ``run_partitioned_sql``. ``hints`` are the resource's column
    hints (see ``column_hints``). Once a batch cannot be held as Arrow with
    DLT's types, it and every later batch are yielded as row dictionaries.
    """
    sql = load_sql_template(config)
    connection = connect()
    cursor = connection.cursor()
    try:
        cursor.execute(sql, _bind_params(config, window))
        columns = _normalized_columns(getattr(cursor, "description", None))
        defaults: dict[str, Any] = {"partition_date": window.partition_key}
        defaults.update(config.row_defaults)
        names = list(dict.fromkeys([*defaults, *columns]))
        positions = {name: index for index, name in enumerate(columns)}
        batches: _ArrowBatches | None = _ArrowBatches(names, hints or {})
        if not batches.usable:
            batches = None

        while True:
            rows = cursor.fetchmany(config.fetch_size)
            if not rows:
                break
            if batches is not None:
                table = batches.table(
                    {
                        name: (
                            [row[positions[name]] for row in rows]
                            if name in positions
                            else [defaults[name]] * len(rows)
                        )
                        for name in names
                    }
                )
                if table is not None:
                    yield table
                    continue
                batches = None
            for row in rows:
                normalized_row = dict(defaults)
                normalized_row.update(zip(columns, row, strict=False))
                yield normalized_row
    finally:
        _close_quietly(cursor)
        _close_quietly(connection)


def partitioned_sql_resource(
    config: PartitionedSqlConfig,
    *,
    window: PartitionWindow,
    connect: ConnectFactory,
    name: str | None = None,
    primary_key: str | list[str] | None = None,
    merge_key: str | list[str] | None = None,
    write_disposition: str | None = None,
) -> Any:
    """Wrap a partitioned SQL generator as a DLT resource."""
    import dlt

    resource_kwargs: dict[str, Any] = {}
    if name is not None:
        resource_kwargs["name"] = name
    if primary_key is not None:
        resource_kwargs["primary_key"] = primary_key
    if merge_key is not None:
        resource_kwargs["merge_key"] = merge_key
    if write_disposition is not None:
        resource_kwargs["write_disposition"] = write_disposition

    resource: Any = None

    @dlt.resource(**resource_kwargs)
    def _resource() -> Iterator[pa.Table | dict[str, Any]]:
        # Hints applied to the returned resource (validation schema text
        # columns, caller hints) are read when extraction starts.
        yield from run_partitioned_sql_batches(
            config, window=window, connect=connect, hints=column_hints(resource)
        )

    resource = _resource()
    return resource


def partitioned_sql_source(
    config: PartitionedSqlConfig,
    *,
    window: PartitionWindow,
    connect: ConnectFactory,
    source_name: str,
    resource_name: str | None = None,
    primary_key: str | list[str] | None = None,
    merge_key: str | list[str] | None = None,
    write_disposition: str | None = None,
) -> Any:
    """Wrap a partitioned SQL resource as a DLT source."""
    import dlt

    @dlt.source(name=source_name)
    def _source() -> list[Any]:
        return [
            partitioned_sql_resource(
                config,
                window=window,
                connect=connect,
                name=resource_name,
                primary_key=primary_key,
                merge_key=merge_key,
                write_disposition=write_disposition,
            )
        ]

    return _source()


__all__ = [
    "PartitionWindow",
    "PartitionedSqlConfig",
    "column_hints",
    "load_sql_template",
    "normalize_column_name",
    "partitioned_sql_resource",
    "partitioned_sql_source",
    "run_partitioned_sql",
    "run_partitioned_sql_batches",
]
