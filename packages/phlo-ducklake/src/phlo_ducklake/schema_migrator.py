"""Change the columns of a DuckLake table to match a quality schema.

Every change of a plan is in one snapshot of the lakehouse, and no file is written
again: DuckLake reads older files under the table's new columns.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
from phlo.capabilities.specs import FieldSpec, NormalizedSchema, SchemaChange, SchemaMigrationPlan
from phlo.schema_migration.planning import (
    SchemaPlanningPolicy,
    decimal_size,
)
from phlo.schema_migration.sql_migrator import (
    SqlSchemaMigrator,
    in_order,
    keeps_every_value,
    refuse_rows_that_do_not_fit,
    refused_type_change,
)

from phlo_ducklake.connection import quote_identifier
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.schema import duckdb_column_types

_ARROW_TYPES: dict[str, pa.DataType] = {
    "string": pa.string(),
    "int8": pa.int8(),
    "int16": pa.int16(),
    "int32": pa.int32(),
    "int64": pa.int64(),
    "uint8": pa.uint8(),
    "uint16": pa.uint16(),
    "uint32": pa.uint32(),
    "uint64": pa.uint64(),
    "float32": pa.float32(),
    "float64": pa.float64(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "timestamp": pa.timestamp("us"),
    "timestamptz": pa.timestamp("us", tz="UTC"),
    "binary": pa.binary(),
}


class DuckLakeSchemaMigrator(SqlSchemaMigrator):
    """``phlo migrate schema`` for tables in the project's DuckLake."""

    store = "ducklake"
    label = "DuckLake"
    policy = SchemaPlanningPolicy(
        change_classifications={"drop": "warning", "rename": "safe"},
        recommendations={
            "drop": "Older versions of the table keep a dropped column until they expire.",
            "narrow_type": refused_type_change(label),
        },
        widens=keeps_every_value,
    )

    def __init__(self, resource: DuckLakeResource | None = None) -> None:
        self._lake = resource or DuckLakeResource()

    def current_schema(self, table_name: str) -> NormalizedSchema | None:
        """Return the table's columns, or None when there is no such table."""
        schema = self._lake.observe_table_schema(table_name=table_name)
        if schema is None:
            return None
        return NormalizedSchema(
            fields=[FieldSpec(f.name, _dtype(f.type), nullable=f.nullable) for f in schema]
        )

    def make_changes(self, plan: SchemaMigrationPlan) -> None:
        """Make every change in one transaction of the lakehouse."""
        self._lake.alter_table(
            table_name=plan.table_name,
            changes=[_alteration(change) for change in in_order(plan)],
            check=lambda holds: refuse_rows_that_do_not_fit(plan, holds),
        )

    def versions(self, table_name: str, limit: int) -> list[dict[str, Any]]:
        """Return the snapshots that changed the table, newest first."""
        return [
            {**snapshot, "summary": snapshot["operation"]}
            for snapshot in self._lake.list_snapshots(table_name=table_name, limit=limit)
        ]


def _alteration(change: SchemaChange) -> str:
    """What follows ``ALTER TABLE name`` for one change."""
    column = quote_identifier(change.field_name)
    new = change.new_value or ""
    if change.change_type == "rename":
        return f"RENAME COLUMN {column} TO {quote_identifier(new)}"
    if change.change_type == "add":
        required = "" if change.new_nullable else " NOT NULL"
        return f"ADD COLUMN {column} {_sql_type(new)}{required}"
    if change.change_type == "drop":
        return f"DROP COLUMN {column}"
    if change.change_type == "widen_type":
        return f"ALTER COLUMN {column} SET DATA TYPE {_sql_type(new)}"
    verb = "DROP" if change.change_type == "nullability_relaxed" else "SET"
    return f"ALTER COLUMN {column} {verb} NOT NULL"


def _dtype(arrow_type: pa.DataType) -> str:
    """The dtype of a column, by the name that schemas use for it."""
    if pa.types.is_decimal(arrow_type):
        return f"decimal({arrow_type.precision},{arrow_type.scale})"
    if pa.types.is_timestamp(arrow_type):
        return "timestamptz" if arrow_type.tz else "timestamp"
    for name, known in _ARROW_TYPES.items():
        if arrow_type == known:
            return name
    return str(arrow_type)


def _sql_type(dtype: str) -> str:
    size = decimal_size(dtype)
    arrow_type = pa.decimal128(*size) if size else _ARROW_TYPES.get(dtype)
    if arrow_type is None:
        raise ValueError(f"A DuckLake column cannot be made {dtype}.")
    return duckdb_column_types(pa.schema([("column", arrow_type)]))[0]
