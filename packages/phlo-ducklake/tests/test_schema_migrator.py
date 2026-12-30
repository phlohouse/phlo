"""``phlo migrate schema`` changes DuckLake tables in one snapshot and keeps their rows."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pytest
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.schema_migration.planning import SchemaMigrationInstructions

from phlo_ducklake.schema_migrator import DuckLakeSchemaMigrator

if TYPE_CHECKING:
    from phlo_ducklake.resource import DuckLakeResource

TABLE = "raw.orders"


@pytest.fixture
def migrator(store: DuckLakeResource) -> DuckLakeSchemaMigrator:
    # Enough rows for real Parquet files; fewer stay in the catalogue.
    _sql(
        store,
        "CREATE SCHEMA lake.raw",
        "CREATE TABLE lake.raw.orders AS SELECT i::INT AS id, i::FLOAT AS weight, "
        "'c' || i AS city, i::DECIMAL(10,2) AS price, 'n' AS note, 'r' || i AS _phlo_row_id "
        "FROM range(3000) t(i)",
        "CREATE SCHEMA lake.raw_current",
        "CREATE VIEW lake.raw_current.orders AS SELECT * FROM lake.raw.orders",
    )
    return DuckLakeSchemaMigrator(store)


def _sql(store: DuckLakeResource, *statements: str) -> list[tuple[Any, ...]]:
    catalog = f'"{store.catalog_name}"'
    with store.connect() as conn:
        for statement in statements:
            rows = conn.execute(statement.replace("lake.", f"{catalog}.")).fetchall()
    return rows


def _schema(*fields: FieldSpec) -> NormalizedSchema:
    return NormalizedSchema(fields=list(fields))


DESIRED = _schema(
    FieldSpec("id", "int64", nullable=False),
    FieldSpec("weight", "float64"),
    FieldSpec("town", "string"),
    FieldSpec("price", "decimal(14,3)"),
    FieldSpec("carrier", "string"),
)
RENAME = SchemaMigrationInstructions(renames={"city": "town"})


def test_every_change_lands_in_one_snapshot_with_the_rows_as_they_were(
    store: DuckLakeResource, migrator: DuckLakeSchemaMigrator
) -> None:
    before = len(store.list_snapshots(table_name=TABLE))
    plan = migrator.diff_schema(table_name=TABLE, desired=DESIRED, instructions=RENAME)
    assert {(change.change_type, change.field_name) for change in plan.changes} == {
        ("rename", "city"),
        ("add", "carrier"),
        ("drop", "note"),
        ("widen_type", "id"),
        ("nullability_tightened", "id"),
        ("widen_type", "weight"),
        ("widen_type", "price"),
    }

    migrator.apply_plan(plan=plan, approved=True)

    assert migrator.diff_schema(table_name=TABLE, desired=DESIRED).changes == []
    row = "SELECT id, weight, town, price, carrier, _phlo_row_id FROM lake.raw.orders WHERE id = 7"
    assert _sql(store, row) == [(7, 7.0, "c7", Decimal("7.000"), None, "r7")]
    assert _sql(store, "SELECT count(*), sum(id) FROM lake.raw.orders") == [(3000, 4498500)]
    # The view of current rows shows the new columns too.
    assert _sql(store, "SELECT town FROM lake.raw_current.orders WHERE id = 7") == [("c7",)]
    history = migrator.get_schema_history(table_name=TABLE)
    assert len(history) == before + 1
    assert "tables_altered" in history[0]["summary"]


@pytest.mark.parametrize(
    ("field", "message"),
    [
        (FieldSpec("id", "int16"), "can't change from int32 to int16"),
        (FieldSpec("weight", "int64"), "can't change from float32 to int64"),
        (FieldSpec("must", "string", nullable=False), "hold no value for must"),
        (FieldSpec("gap", "string", nullable=False), "gap holds nulls"),
    ],
)
def test_a_change_that_does_not_fit_leaves_the_table_as_it_was(
    store: DuckLakeResource, migrator: DuckLakeSchemaMigrator, field: FieldSpec, message: str
) -> None:
    _sql(store, "ALTER TABLE lake.raw.orders ADD COLUMN gap VARCHAR")
    before = store.observe_table_schema(table_name=TABLE)
    plan = migrator.diff_schema(table_name=TABLE, desired=_schema(field))

    with pytest.raises(ValueError, match=message):
        migrator.apply_plan(plan=plan, approved=True)

    assert store.observe_table_schema(table_name=TABLE) == before


def test_a_breaking_plan_needs_approval(migrator: DuckLakeSchemaMigrator) -> None:
    plan = migrator.diff_schema(table_name=TABLE, desired=DESIRED, instructions=RENAME)

    with pytest.raises(ValueError, match="requires approval"):
        migrator.apply_plan(plan=plan)


def test_a_float_column_does_not_become_a_decimal_in_place(
    store: DuckLakeResource, migrator: DuckLakeSchemaMigrator
) -> None:
    _sql(store, "CREATE TABLE lake.raw.loaded (amount DOUBLE)")
    plan = migrator.diff_schema(
        table_name="raw.loaded", desired=_schema(FieldSpec("amount", "decimal(38,9)"))
    )

    with pytest.raises(ValueError, match=r"can't change from float64 to decimal\(38,9\)"):
        migrator.apply_plan(plan=plan, approved=True)


def test_a_table_that_is_not_there(migrator: DuckLakeSchemaMigrator) -> None:
    with pytest.raises(LookupError, match="Table does not exist: raw.nope"):
        migrator.diff_schema(table_name="raw.nope", desired=DESIRED)
    with pytest.raises(LookupError, match="Table does not exist: raw.nope"):
        migrator.get_schema_history(table_name="raw.nope")
