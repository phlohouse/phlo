"""Schemas for DuckLake tables: Pandera to Arrow, Arrow to DuckDB DDL, write alignment.

Tables are declared from Arrow schemas so nullability survives (DuckDB's
``CREATE TABLE AS`` would drop it). Writes are aligned to the table's columns
under the shared schema policies: ``strict`` rejects unknown columns,
``additive`` adds them as nullable columns in the same transaction as the
write, and ``drop_extra`` leaves them out. Narrowing or lossy casts always fail.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, get_args, get_origin

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
from pandera.engines import pandas_engine
from phlo.capabilities.schema import column_annotations
from phlo.exceptions import PhloConfigError
from phlo.operations.arrow_types import (
    DEFAULT_DECIMAL,
    declared_decimal,
    is_number,
    to_decimal,
)

SchemaPolicy = Literal["strict", "additive", "drop_extra"]
SCHEMA_POLICIES = frozenset({"strict", "additive", "drop_extra"})

_DLT_METADATA_FIELDS = (
    pa.field("_dlt_load_id", pa.string(), nullable=False),
    pa.field("_dlt_id", pa.string(), nullable=False),
)
_PHLO_METADATA_FIELDS = (
    pa.field("_phlo_row_id", pa.string(), nullable=False),
    pa.field("_phlo_ingested_at", pa.timestamp("us", tz="UTC"), nullable=False),
    pa.field("_phlo_partition_date", pa.string(), nullable=False),
    pa.field("_phlo_run_id", pa.string(), nullable=False),
)
_SCALAR_TYPES: dict[Any, pa.DataType] = {
    str: pa.string(),
    int: pa.int64(),
    float: pa.float64(),
    bool: pa.bool_(),
    datetime: pa.timestamp("us", tz="UTC"),
    date: pa.date32(),
    bytes: pa.binary(),
    Decimal: DEFAULT_DECIMAL,
    pandas_engine.Decimal: DEFAULT_DECIMAL,
}


class SchemaConversionError(PhloConfigError):
    """A Pandera schema has a field DuckLake tables cannot represent."""

    def __init__(self, message: str) -> None:
        super().__init__(message=message)


def validate_schema_policy(policy: str) -> None:
    """Reject unknown policies before anything changes."""
    if policy not in SCHEMA_POLICIES:
        raise ValueError(f"Unknown schema policy {policy!r}; expected {sorted(SCHEMA_POLICIES)}")


def pandera_to_arrow(model: type[Any], *, add_metadata: bool = True) -> pa.Schema:
    """Return the Arrow schema for a Pandera ``DataFrameModel``, with dlt and phlo columns."""
    try:
        annotations = column_annotations(model)
        built = model.to_schema()
    except Exception as exc:
        raise SchemaConversionError(f"Cannot read Pandera schema {model.__name__}: {exc}") from exc
    fields: list[pa.Field] = []
    for name, annotation in annotations.items():
        nullable = built.columns[name].nullable if name in built.columns else True
        kind = _map_type(name, annotation)
        if pa.types.is_decimal(kind) and name in built.columns:
            kind = declared_decimal(built.columns[name].dtype)
        fields.append(pa.field(name, kind, nullable=nullable))
    if not fields:
        raise SchemaConversionError(f"Pandera schema {model.__name__} declares no fields")
    if add_metadata:
        names = {field.name for field in fields}
        fields.extend(
            field
            for field in (*_DLT_METADATA_FIELDS, *_PHLO_METADATA_FIELDS)
            if field.name not in names
        )
    return pa.schema(fields)


def _map_type(name: str, annotation: Any) -> pa.DataType:
    origin = get_origin(annotation)
    if origin is None:
        mapped = _SCALAR_TYPES.get(annotation)
        if mapped is None:
            # pandera.typing.Series[int] and similar wrap the scalar type.
            args = get_args(annotation)
            if args:
                return _map_type(name, args[0])
            raise SchemaConversionError(f"Unsupported type for field {name}: {annotation}")
        return mapped
    if origin in (list, dict):
        raise SchemaConversionError(f"Field {name}: {origin.__name__} columns are not supported")
    for arg in get_args(annotation):
        if arg is not type(None):
            return _map_type(name, arg)
    return pa.string()


def duckdb_column_types(schema: pa.Schema) -> list[str]:
    """Return DuckDB's SQL type for each field of ``schema``, in order."""
    conn = duckdb.connect(config={"allow_persistent_secrets": False})
    try:
        empty = schema.empty_table()  # noqa: F841  # reason: read by DuckDB's replacement scan
        rows = conn.execute("DESCRIBE SELECT * FROM empty").fetchall()
    finally:
        conn.close()
    return [str(row[1]) for row in rows]


def is_untyped(value: pa.DataType) -> bool:
    """Whether Arrow does not know the type yet, because every value so far was null."""
    if pa.types.is_null(value):
        return True
    return pa.types.is_nested(value) and any(
        is_untyped(value.field(index).type) for index in range(value.num_fields)
    )


def without_untyped(schema: pa.Schema) -> pa.Schema:
    """Leave out the columns that have no type yet: a table would refuse the real type later."""
    return pa.schema([field for field in schema if not is_untyped(field.type)])


def stored_schema(schema: pa.Schema, extension_directory: str) -> pa.Schema:
    """The types that a table created from ``schema`` reads back with.

    Raises ValueError for a type that it could be created with but never loaded with.
    """
    from phlo_ducklake.connection import new_connection

    conn = new_connection(extension_directory)
    try:
        conn.register("empty", schema.empty_table())
        stored = arrow_table(conn, "SELECT * FROM empty").schema
    finally:
        conn.close()
    for asked, kept in zip(schema, stored, strict=True):
        if not compatible_type(asked.type, kept.type):
            raise ValueError(
                f"DuckLake cannot store column {asked.name!r} of type {asked.type}; "
                "convert it first, for example to a number or text"
            )
    return pa.schema(
        [
            pa.field(kept.name, kept.type, nullable=asked.nullable)
            for asked, kept in zip(schema, stored, strict=True)
        ]
    )


def create_table_sql(qualified_name: str, schema: pa.Schema) -> str:
    """Return ``CREATE TABLE`` DDL that keeps ``schema``'s nullability."""
    from phlo_ducklake.connection import quote_identifier

    columns = [
        f"{quote_identifier(field.name)} {sql_type}" + ("" if field.nullable else " NOT NULL")
        for field, sql_type in zip(schema, duckdb_column_types(schema), strict=True)
    ]
    return f"CREATE TABLE {qualified_name} ({', '.join(columns)})"


def arrow_table(conn: duckdb.DuckDBPyConnection, query: str) -> pa.Table:
    """Run a read-only query and return its rows as an Arrow table.

    A relation streams straight into Arrow; a DB-API result would copy the rows.
    """
    relation = conn.sql(query)
    if relation is None:
        raise ValueError("Query returned no rows to read")
    return relation.to_arrow_table()


def table_arrow_schema(
    conn: duckdb.DuckDBPyConnection, catalog: str, namespace: str, table: str
) -> pa.Schema | None:
    """Return the table's Arrow schema with its NOT NULL columns, or ``None`` when absent."""
    rows = conn.execute(
        "SELECT column_name, is_nullable FROM information_schema.columns "
        "WHERE table_catalog = ? AND table_schema = ? AND table_name = ? "
        "ORDER BY ordinal_position",
        [catalog, namespace, table],
    ).fetchall()
    if not rows:
        return None
    from phlo_ducklake.connection import quote_identifier

    qualified = ".".join(quote_identifier(part) for part in (catalog, namespace, table))
    types = arrow_table(conn, f"SELECT * FROM {qualified} LIMIT 0").schema
    nullable = {name: flag == "YES" for name, flag in rows}
    return pa.schema(
        [
            pa.field(field.name, field.type, nullable=nullable.get(field.name, True))
            for field in types
        ]
    )


def compatible_type(source: pa.DataType, target: pa.DataType) -> bool:
    """Allow lossless representation changes, never value-dependent narrowing."""
    if source == target or pa.types.is_null(source):
        return True
    if pa.types.is_dictionary(source):
        # Dictionary encoding (as DLT stages its load id) is a representation, not a type.
        return compatible_type(source.value_type, target)
    if pa.types.is_integer(source) and pa.types.is_integer(target):
        if pa.types.is_signed_integer(source) and pa.types.is_unsigned_integer(target):
            return False
        if pa.types.is_unsigned_integer(source) and pa.types.is_signed_integer(target):
            return source.bit_width < target.bit_width
        return source.bit_width <= target.bit_width
    if pa.types.is_floating(source) and pa.types.is_floating(target):
        return source.bit_width <= target.bit_width
    if pa.types.is_integer(source) and pa.types.is_floating(target):
        return True
    if _is_string(source) and _is_string(target):
        return True
    if _is_binary(source) and _is_binary(target):
        return True
    if pa.types.is_temporal(source) and pa.types.is_temporal(target):
        return _compatible_time(source, target)
    if pa.types.is_decimal(source) and pa.types.is_decimal(target):
        return (
            source.scale <= target.scale
            and source.precision - source.scale <= target.precision - target.scale
        )
    if pa.types.is_struct(source) and pa.types.is_struct(target):
        return len(source) == len(target) and all(
            left.name == right.name and compatible_type(left.type, right.type)
            for left, right in zip(source, target, strict=True)
        )
    if _is_list(source) and _is_list(target):
        return compatible_type(source.value_type, target.value_type)
    return False


def _compatible_time(source: pa.DataType, target: pa.DataType) -> bool:
    if pa.types.is_timestamp(source) and pa.types.is_timestamp(target):
        # With a zone, the value is an instant, whichever zone it is shown in.
        return bool(source.tz) == bool(target.tz)
    if pa.types.is_time(source) and pa.types.is_time(target):
        return source.bit_width <= target.bit_width
    return pa.types.is_date(source) and pa.types.is_date(target)


def _is_string(value: pa.DataType) -> bool:
    return (
        pa.types.is_string(value)
        or pa.types.is_large_string(value)
        or pa.types.is_string_view(value)
    )


def _is_binary(value: pa.DataType) -> bool:
    return (
        pa.types.is_binary(value)
        or pa.types.is_large_binary(value)
        or pa.types.is_binary_view(value)
        or pa.types.is_fixed_size_binary(value)
    )


def _is_list(value: pa.DataType) -> bool:
    return pa.types.is_list(value) or pa.types.is_large_list(value)


def plan_write(
    incoming: pa.Schema, target: pa.Schema, *, table_name: str, schema_policy: SchemaPolicy
) -> list[pa.Field]:
    """Check ``incoming`` against ``target`` and return the columns to add first.

    Raises ValueError for unexpected columns under ``strict``, non-nullable
    additions under ``additive``, and incompatible types under every policy.
    """
    validate_schema_policy(schema_policy)
    if len(set(incoming.names)) != len(incoming.names):
        raise ValueError(f"Duplicate source column names for {table_name}")
    extras = [field for field in incoming if field.name not in target.names]
    spelled = {name.lower(): name for name in target.names}
    for field in extras:
        if held := spelled.get(field.name.lower()):
            raise ValueError(
                f"Column {field.name!r} is called {held!r} in {table_name}, and names that differ "
                "only in capitals are one column there; rename it in the source data"
            )
    if extras and schema_policy == "strict":
        raise ValueError(
            f"Unexpected columns for {table_name}: {[field.name for field in extras]}; "
            "use schema_policy='additive' or explicitly opt into 'drop_extra'"
        )
    for field in target:
        if field.name in incoming.names:
            source = incoming.field(field.name).type
            # Whether a number fits a decimal depends on its value, which `align` checks.
            fits = compatible_type(source, field.type) or (
                pa.types.is_decimal(field.type) and is_number(source)
            )
            if not fits:
                raise ValueError(
                    f"Incompatible type for {table_name}.{field.name}: {source} -> {field.type}; "
                    "use an explicit schema migration"
                )
        elif not field.nullable:
            raise ValueError(
                f"Required target column '{field.name}' is missing from source data for {table_name}"
            )
    if schema_policy != "additive":
        return []
    # Columns added by a write are always nullable: earlier rows have no value.
    return [pa.field(field.name, field.type, nullable=True) for field in extras]


def align(table: pa.Table, target: pa.Schema, *, table_name: str) -> pa.Table:
    """Return ``table`` in ``target``'s column order, cast safely, with absent columns null."""
    columns: list[pa.ChunkedArray | pa.Array] = []
    for field in target:
        if field.name not in table.column_names:
            columns.append(pa.nulls(len(table), type=field.type))
            continue
        column = table[field.name]
        if not field.nullable and column.null_count:
            raise ValueError(f"Required target column '{field.name}' contains nulls")
        if column.type != field.type:
            try:
                column = (
                    to_decimal(column, field.type)
                    if pa.types.is_decimal(field.type) and is_number(column.type)
                    else pc.cast(column, field.type, safe=True)
                )
            except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError) as exc:
                raise ValueError(f"Unsafe cast for {table_name}.{field.name}: {exc}") from exc
        columns.append(column)
    return pa.Table.from_arrays(columns, schema=target)


class TableSchemaMismatch(ValueError):
    """An existing table's columns cannot hold the declared ones."""


def validate_declared_schema(
    target: pa.Schema, desired: pa.Schema, *, table_name: str, schema_policy: SchemaPolicy
) -> None:
    """Check a redeclared table schema against the existing table without changing it."""
    validate_schema_policy(schema_policy)
    for field in desired:
        if field.name not in target.names:
            if schema_policy == "strict":
                raise TableSchemaMismatch(f"Unexpected column {table_name}.{field.name}")
            if schema_policy == "additive" and not field.nullable:
                raise TableSchemaMismatch(
                    f"Additive policy only permits new nullable columns: {field.name}"
                )
            continue
        existing = target.field(field.name)
        if not compatible_type(field.type, existing.type):
            raise TableSchemaMismatch(
                f"Schema change for {table_name}.{field.name} requires an explicit migration"
            )
