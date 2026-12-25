"""Change the columns of a ClickHouse table to match a quality schema.

ClickHouse has no transaction around ``ALTER TABLE``, so the renames are one
statement and the other changes the next. ClickHouse writes a column with a new
type again before the statement ends.
"""

from __future__ import annotations

import re
from typing import Any

from phlo.capabilities.specs import FieldSpec, NormalizedSchema, SchemaMigrationPlan
from phlo.schema_migration.planning import SchemaPlanningPolicy, decimal_size
from phlo.schema_migration.sql_migrator import (
    SqlSchemaMigrator,
    in_order,
    keeps_every_value,
    refuse_rows_that_do_not_fit,
    refused_type_change,
)

from phlo_clickhouse.resource import ClickHouseResource, plain_type

# As ClickHouseResource makes them for a load.
_TYPES = {
    "string": "String",
    "int8": "Int8",
    "int16": "Int16",
    "int32": "Int32",
    "int64": "Int64",
    "uint8": "UInt8",
    "uint16": "UInt16",
    "uint32": "UInt32",
    "uint64": "UInt64",
    "float32": "Float32",
    "float64": "Float64",
    "bool": "Bool",
    "date": "Date",
    "timestamp": "DateTime64(6)",
    "timestamptz": "DateTime64(6, 'UTC')",
}
_DTYPES = {kind: dtype for dtype, kind in _TYPES.items()} | {"Date32": "date"}
_WAIT = "SETTINGS alter_sync = 2, mutations_sync = 2"


class ClickHouseSchemaMigrator(SqlSchemaMigrator):
    """``phlo migrate schema`` for tables in ClickHouse."""

    store = "clickhouse"
    label = "ClickHouse"
    policy = SchemaPlanningPolicy(
        change_classifications={"rename": "safe"},
        recommendations={
            "drop": "ClickHouse keeps no older versions, so a dropped column is gone for good.",
            "narrow_type": refused_type_change(label),
        },
        widens=keeps_every_value,
    )

    def __init__(self, resource: ClickHouseResource | None = None) -> None:
        self._clickhouse = resource or ClickHouseResource()

    def stored_dtype(self, dtype: str) -> str:
        """ClickHouse keeps bytes in a ``String`` column, like text."""
        return "string" if dtype == "binary" else dtype

    def current_schema(self, table_name: str) -> NormalizedSchema | None:
        """Return the table's columns, or None when there is no such table."""
        columns = self._clickhouse.columns(table_name)
        if columns is None:
            return None
        return NormalizedSchema(
            fields=[
                FieldSpec(name, _dtype(plain_type(kind)), nullable=_takes_nulls(kind))
                for name, kind in columns
            ]
        )

    def make_changes(self, plan: SchemaMigrationPlan) -> None:
        """Rename columns, then make the other changes."""
        table = ".".join(self._clickhouse.escaped_name(plan.table_name))
        statements = self._statements(plan, table)

        def holds(column: str | None) -> bool:
            where = f" WHERE isNull({self._quoted(column)})" if column else ""
            return bool(self._clickhouse.execute(f"SELECT 1 FROM {table}{where} LIMIT 1"))

        refuse_rows_that_do_not_fit(plan, holds)
        for done, alterations in enumerate(statements):
            try:
                self._clickhouse.command(f"ALTER TABLE {table} {', '.join(alterations)} {_WAIT}")
            except Exception as exc:
                if not done:
                    raise
                raise RuntimeError(
                    f"ClickHouse made some of the changes to {plan.table_name}, but not these: "
                    f"{', '.join(alterations)}. Plan again to see what is left. {exc}"
                ) from exc

    def _statements(self, plan: SchemaMigrationPlan, table: str) -> list[list[str]]:
        """What follows ``ALTER TABLE name`` in each statement."""
        described = self._clickhouse.query(f"DESCRIBE TABLE {table}").rows
        types = {str(row[0]): str(row[1]) for row in described}
        with_default = {str(row[0]) for row in described if row[2]}
        renames, others, cleanup = [], [], []
        # A type and whether it takes nulls are one thing here, so one change.
        modified: dict[str, str] = {}
        for change in in_order(plan):
            name, new = change.field_name, change.new_value or ""
            if change.change_type == "rename":
                renames.append(f"RENAME COLUMN {self._quoted(name)} TO {self._quoted(new)}")
                types[new] = types.pop(name)
                if name in with_default:
                    with_default.add(new)
            elif change.change_type == "add":
                kind = _column_type(new, nullable=bool(change.new_nullable))
                others.append(f"ADD COLUMN {self._quoted(name)} {kind}")
            elif change.change_type == "drop":
                others.append(f"DROP COLUMN {self._quoted(name)}")
            elif change.change_type == "widen_type":
                modified[name] = _column_type(new, nullable=_takes_nulls(types[name]))
            else:
                relaxed = change.change_type == "nullability_relaxed"
                modified[name] = _wrapped(modified.get(name, types[name]), nullable=relaxed)
                if not relaxed and name not in with_default:
                    # ClickHouse wants to know what a null becomes. There are none,
                    # so any value does, and the default goes again afterwards.
                    kind = modified[name].replace("\\", "\\\\").replace("'", "\\'")
                    modified[name] += f" DEFAULT defaultValueOfTypeName('{kind}')"
                    cleanup.append(f"MODIFY COLUMN {self._quoted(name)} REMOVE DEFAULT")
        others += [f"MODIFY COLUMN {self._quoted(name)} {kind}" for name, kind in modified.items()]
        return [statement for statement in (renames, others, cleanup) if statement]

    def _quoted(self, name: str) -> str:
        return self._clickhouse._escape_identifier(name)

    def versions(self, table_name: str, limit: int) -> list[dict[str, Any]]:
        """Refuse: there are none."""
        raise ValueError("ClickHouse keeps no versions of a table, so there is no history to show.")


def _dtype(kind: str) -> str:
    """The dtype of a column, by the name that schemas use for it."""
    if kind.startswith("DateTime"):
        return "timestamptz" if "'" in kind else "timestamp"
    if kind.startswith("FixedString"):
        return "string"
    if size := re.fullmatch(r"Decimal\((\d+), (\d+)\)", kind):
        return f"decimal({size[1]},{size[2]})"
    return _DTYPES.get(kind, kind)


def _takes_nulls(kind: str) -> bool:
    return kind.startswith(("Nullable(", "LowCardinality(Nullable("))


def _column_type(dtype: str, *, nullable: bool) -> str:
    size = decimal_size(dtype)
    kind = f"Decimal({size[0]}, {size[1]})" if size else _TYPES.get(dtype)
    if kind is None:
        raise ValueError(f"A ClickHouse column cannot be made {dtype}.")
    return _wrapped(kind, nullable=nullable)


def _wrapped(kind: str, *, nullable: bool) -> str:
    """The same type with or without room for nulls."""
    inner = f"Nullable({plain_type(kind)})" if nullable else plain_type(kind)
    return f"LowCardinality({inner})" if kind.startswith("LowCardinality(") else inner


__all__ = ["ClickHouseSchemaMigrator"]
