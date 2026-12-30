"""Column types of ClickHouse tables, and Arrow data in the form that ClickHouse reads.

Shared by the table store (:mod:`phlo_clickhouse.resource`) and the export
destination (:mod:`phlo_clickhouse.export_destination`).
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from phlo.capabilities.export_destinations import json_nested_columns
from phlo.exceptions import PhloConfigError
from phlo.operations.arrow_types import is_number, to_decimal

if TYPE_CHECKING:
    from collections.abc import Sequence

_WRAPPERS = ("Nullable(", "LowCardinality(")
_ARROW_TYPES = {
    "Bool": pa.bool_(),
    "Int8": pa.int8(),
    "Int16": pa.int16(),
    "Int32": pa.int32(),
    "Int64": pa.int64(),
    "UInt8": pa.uint8(),
    "UInt16": pa.uint16(),
    "UInt32": pa.uint32(),
    "UInt64": pa.uint64(),
    "Float32": pa.float32(),
    "Float64": pa.float64(),
    "Date": pa.date32(),
    "Date32": pa.date32(),
}
# DateTime64 keeps nothing outside these years; ClickHouse stores the nearest moment instead.
_FIRST_MOMENT = datetime(1900, 1, 1, tzinfo=UTC)
_LAST_MOMENT = datetime(2299, 12, 31, 23, 59, 59, tzinfo=UTC)
# A `Date` column of an older table keeps fewer years than `Date32`.
_FIRST_SHORT_DATE, _LAST_SHORT_DATE = date(1970, 1, 1), date(2149, 6, 6)
_PARTITION_KEYS = {
    "identity": "{0}",
    "year": "toYear({0})",
    "month": "toYYYYMM({0})",
    "day": "toYYYYMMDD({0})",
    "hour": "toYYYYMMDD({0}) * 100 + toHour({0})",
}


class TableColumn(NamedTuple):
    """One column of a table, as ``DESCRIBE TABLE`` reports it."""

    name: str
    type: str
    has_default: bool

    @property
    def base_type(self) -> str:
        """The type without ``Nullable`` and ``LowCardinality``."""
        return unwrapped(self.type)

    @property
    def nullable(self) -> bool:
        return "Nullable(" in self.type


def quote_identifier(name: str) -> str:
    """``name`` in backticks, safe to put in a statement."""
    return "`" + name.replace("\\", "\\\\").replace("`", "\\`") + "`"


def unwrapped(clickhouse_type: str) -> str:
    while clickhouse_type.startswith(_WRAPPERS):
        clickhouse_type = clickhouse_type.split("(", 1)[1][:-1]
    return clickhouse_type


def _zone(name: str) -> str:
    """The time zone as ClickHouse knows it: it has no offsets such as ``+00:00``.

    The column stores the moment in any case; its zone only says how it is shown.
    """
    return "UTC" if name[0] in "+-" else name


def clickhouse_type(data_type: pa.DataType) -> str:
    """The type of a column that holds ``data_type``. Lists, structs and times become text."""
    types = pa.types
    if types.is_dictionary(data_type):
        return clickhouse_type(data_type.value_type)
    if types.is_timestamp(data_type):
        return f"DateTime64(6, '{_zone(data_type.tz)}')" if data_type.tz else "DateTime64(6)"
    if types.is_date(data_type):
        return "Date32"
    if types.is_decimal(data_type):
        return f"Decimal({data_type.precision}, {data_type.scale})"
    if types.is_float16(data_type):
        return "Float32"
    for name, arrow_type in _ARROW_TYPES.items():
        if data_type == arrow_type:
            return name
    return "String"


def insert_ready(table: pa.Table) -> pa.Table:
    """``table`` with columns that ClickHouse's Arrow reader takes as :func:`clickhouse_type`."""
    types = pa.types
    table = json_nested_columns(table)
    for index, item in enumerate(table.schema):
        column = table.column(index)
        data_type = item.type
        if types.is_dictionary(data_type):
            data_type = data_type.value_type
            column = column.cast(data_type)
        if types.is_float16(data_type):
            column = column.cast(pa.float32())
        elif types.is_timestamp(data_type):
            column = column.cast(pa.timestamp("us", data_type.tz), safe=False)
        elif types.is_fixed_size_binary(data_type):
            column = column.cast(pa.binary())
        elif clickhouse_type(data_type) == "String" and not (
            types.is_string(data_type)
            or types.is_large_string(data_type)
            or types.is_binary(data_type)
            or types.is_large_binary(data_type)
        ):
            column = column.cast(pa.string())
        if column.type != item.type:
            table = table.set_column(index, item.name, column)
    return table


def in_utc(data_type: pa.DataType) -> pa.DataType:
    """A timestamp with a time zone as the same moment in UTC, which is how tables keep it."""
    if pa.types.is_timestamp(data_type) and data_type.tz is not None:
        return pa.timestamp(data_type.unit, "UTC")
    return data_type


def column_definitions(schema: pa.Schema) -> list[str]:
    """``name type`` for each field; a field that may be empty is ``Nullable``."""
    definitions = []
    for item in schema:
        kind = clickhouse_type(in_utc(item.type))
        definitions.append(
            f"{quote_identifier(item.name)} {f'Nullable({kind})' if item.nullable else kind}"
        )
    return definitions


def partition_key(
    partition_spec: Sequence[tuple[str, str] | str] | None, schema: pa.Schema
) -> tuple[str, bool]:
    """The ``PARTITION BY`` expression, and whether one of its columns may be empty."""
    parts: list[str] = []
    nullable = False
    for entry in partition_spec or ():
        column, transform = (entry, "identity") if isinstance(entry, str) else entry
        if column not in schema.names:
            raise PhloConfigError(
                message=f"partition_spec names the column {column!r}, which the table does not have",
                suggestions=[f"Use one of {', '.join(schema.names)}"],
            )
        template = _PARTITION_KEYS.get(transform)
        if template is None:
            raise PhloConfigError(
                message=f"ClickHouse tables cannot be partitioned by {transform!r}",
                suggestions=[f"Use one of {', '.join(_PARTITION_KEYS)}"],
            )
        parts.append(template.format(quote_identifier(column)))
        nullable = nullable or schema.field(column).nullable
    return ", ".join(parts), nullable


def fitted(table: pa.Table, columns: Sequence[TableColumn], table_name: str) -> pa.Table:
    """``table`` as the columns of ``table_name`` take it, or a ``ValueError`` that says why not.

    Everything is checked here, before anything is written: ClickHouse itself
    stores 0 or an empty text for a value that a column cannot hold.
    """
    known = {column.name: column for column in columns}
    extra = [name for name in table.schema.names if name not in known]
    if extra:
        raise ValueError(
            f"{table_name} has no column {', '.join(extra)}. "
            "Add it to the asset's schema, or leave it out of the data."
        )
    missing = [
        column.name
        for column in columns
        if column.name not in table.schema.names and not (column.nullable or column.has_default)
    ]
    if missing:
        raise ValueError(f"The data for {table_name} lacks the required column {missing[0]}.")
    for index, item in enumerate(table.schema):
        table = table.set_column(
            index, item.name, table.column(index).cast(in_utc(item.type), safe=True)
        )
    table = insert_ready(table)
    for index, item in enumerate(table.schema):
        target = known[item.name]
        column = table.column(index)
        if column.null_count and not target.nullable:
            raise ValueError(
                f"The column {item.name} of {table_name} cannot be empty, "
                f"and {column.null_count} rows have no value for it."
            )
        table = table.set_column(index, item.name, _converted(column, target, table_name))
    return table


def _converted(column: pa.ChunkedArray, target: TableColumn, table_name: str) -> pa.ChunkedArray:
    if pa.types.is_null(column.type):
        return column.cast(_ARROW_TYPES.get(target.base_type, pa.string()))
    if pa.types.is_timestamp(column.type):
        _check_moments(column, target, table_name)
    if pa.types.is_date(column.type) and target.base_type == "Date":
        _check_short_dates(column, target, table_name)
    wanted = _arrow_type(target.base_type)
    if wanted is None or wanted == column.type:
        return column
    try:
        if pa.types.is_decimal(wanted) and is_number(column.type):
            return to_decimal(column, wanted)
        return column.cast(wanted, safe=True)
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError) as exc:
        raise ValueError(
            f"The column {target.name} of {table_name} is {target.base_type}, "
            f"and the data holds {column.type}: {exc}"
        ) from exc


def _arrow_type(base_type: str) -> pa.DataType | None:
    if base_type.startswith("Decimal("):
        precision, scale = (int(part) for part in base_type[len("Decimal(") : -1].split(","))
        return (
            pa.decimal128(precision, scale) if precision <= 38 else pa.decimal256(precision, scale)
        )
    return _ARROW_TYPES.get(base_type)


def _check_short_dates(column: pa.ChunkedArray, target: TableColumn, table_name: str) -> None:
    bounds = pc.call_function("min_max", [column.cast(pa.date32())])
    for value in (bounds["min"].as_py(), bounds["max"].as_py()):
        if value is not None and not _FIRST_SHORT_DATE <= value <= _LAST_SHORT_DATE:
            raise ValueError(
                f"The column {target.name} of {table_name} holds {value}, and its type Date "
                "keeps 1970 to 2149 only. Change the column to Date32."
            )


def _check_moments(column: pa.ChunkedArray, target: TableColumn, table_name: str) -> None:
    bounds = pc.call_function("min_max", [column])
    for value in (bounds["min"].as_py(), bounds["max"].as_py()):
        if value is None:
            continue
        moment = value if value.tzinfo else value.replace(tzinfo=UTC)
        if not _FIRST_MOMENT <= moment <= _LAST_MOMENT:
            raise ValueError(
                f"The column {target.name} of {table_name} holds {value}. "
                "ClickHouse keeps times from 1900 to 2299 only."
            )


def insert_file(
    client: Any, target: str, names: Sequence[str], file: Any, settings: dict[str, Any]
) -> None:
    """Insert an open Parquet file with the columns ``names`` into ``target``, a quoted name.

    Not an Arrow stream, of which ClickHouse stores an empty text for each missing value of
    a ``LowCardinality(Nullable(String))`` column.
    """
    client.raw_insert(target, list(names), file, settings, "Parquet")


def insert_rows(
    client: Any, target: str, data: pa.Table, settings: dict[str, Any] | None = None
) -> None:
    """Insert ``data`` into ``target``, a quoted name."""
    file = io.BytesIO()
    pq.write_table(data, file)
    file.seek(0)
    insert_file(client, target, data.schema.names, file, settings or {})
