"""Applying a migration plan changes a real Iceberg table, or leaves it alone."""

from __future__ import annotations

import pyarrow as pa
import pytest
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.schema_migration.planning import SchemaMigrationInstructions
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import (
    DateType,
    DecimalType,
    FloatType,
    IntegerType,
    LongType,
    NestedField,
    StringType,
)

from phlo_iceberg.schema_migrator import IcebergSchemaMigrator

pytestmark = pytest.mark.core_regression


@pytest.fixture
def table(tmp_path, monkeypatch):
    catalog = SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=tmp_path.as_uri()
    )
    catalog.create_namespace("raw")
    created = catalog.create_table(
        "raw.events",
        Schema(
            NestedField(1, "id", IntegerType(), required=True),
            NestedField(2, "label", StringType(), required=False),
        ),
    )
    arrow_schema = pa.schema(
        [pa.field("id", pa.int32(), nullable=False), pa.field("label", pa.string())]
    )
    created.append(pa.table({"id": [1, 2], "label": ["a", "b"]}, schema=arrow_schema))
    monkeypatch.setattr("phlo_iceberg.schema_migrator.get_catalog", lambda ref: catalog)
    return created


def _apply(*fields: tuple[str, str, bool], renames: dict[str, str] | None = None) -> list[str]:
    migrator = IcebergSchemaMigrator(ref="main")
    plan = migrator.diff_schema(
        table_name="raw.events",
        desired=NormalizedSchema(
            fields=[
                FieldSpec(name=name, dtype=dtype, nullable=null) for name, dtype, null in fields
            ]
        ),
        instructions=SchemaMigrationInstructions(renames=renames or {}),
    )
    return migrator.apply_plan(plan=plan, approved=True)["changes_applied"]


def test_rename_keeps_the_values(table) -> None:
    applied = _apply(("id", "int32", False), ("title", "string", True), renames={"label": "title"})

    assert applied == ["rename:label"]
    assert table.refresh().scan().to_arrow()["title"].to_pylist() == ["a", "b"]


def test_type_widening_and_relaxed_nulls_apply_together(table) -> None:
    applied = _apply(("id", "int64", True), ("label", "string", True))

    field = table.refresh().schema().find_field("id")
    assert set(applied) == {"widen_type:id", "nullability_relaxed:id"}
    assert field.field_type == LongType()
    assert not field.required


def test_a_column_without_nulls_can_become_required(table) -> None:
    applied = _apply(("id", "int32", False), ("label", "string", False))

    assert applied == ["nullability_tightened:label"]
    assert table.refresh().schema().find_field("label").required


def test_a_column_with_nulls_cannot_become_required(table) -> None:
    table.append(
        pa.table(
            {"id": [3], "label": [None]},
            schema=pa.schema(
                [pa.field("id", pa.int32(), nullable=False), pa.field("label", pa.string())]
            ),
        )
    )

    with pytest.raises(ValueError, match="Column label holds nulls"):
        _apply(("id", "int32", False), ("label", "string", False))


def test_an_unsafe_type_change_leaves_every_other_change_unapplied(table) -> None:
    before = table.schema()

    with pytest.raises(ValueError, match="Column id can't change from int32 to string"):
        _apply(
            ("id", "string", False),
            ("title", "string", False),
            renames={"label": "title"},
        )

    assert table.refresh().schema() == before


@pytest.mark.parametrize(
    ("current", "desired", "promoted"),
    [
        (FloatType(), "float64", True),
        (DecimalType(10, 2), "decimal(12,2)", True),
        (DecimalType(10, 2), "decimal(12,4)", False),
        (DecimalType(10, 2), "decimal(8,2)", False),
        (IntegerType(), "float64", False),
        (DateType(), "timestamptz", False),
    ],
)
def test_a_plan_calls_a_type_change_safe_only_when_iceberg_makes_it(
    table, current, desired, promoted
) -> None:
    with table.update_schema() as update:
        update.add_column("extra", current)
    migrator = IcebergSchemaMigrator(ref="main")
    fields = [("id", "int32", False), ("label", "string", True), ("extra", desired, True)]
    plan = migrator.diff_schema(
        table_name="raw.events",
        desired=NormalizedSchema(
            fields=[FieldSpec(name=name, dtype=kind, nullable=null) for name, kind, null in fields]
        ),
    )
    (change,) = plan.changes
    if promoted:
        assert (change.change_type, change.classification) == ("widen_type", "safe")
        assert migrator.apply_plan(plan=plan)["changes_applied"] == ["widen_type:extra"]
        return
    assert (change.change_type, change.classification) == ("narrow_type", "breaking")
    assert change.change_type not in migrator.supported_changes()
    assert any("add a column of the new type" in text for text in plan.recommendations)
    with pytest.raises(ValueError, match="Column extra can't change from"):
        migrator.apply_plan(plan=plan, approved=True)


def test_a_required_column_is_added_only_while_there_are_no_rows(table) -> None:
    fields = [("id", "int32", False), ("label", "string", True), ("amount", "decimal(10,2)", False)]
    with pytest.raises(ValueError, match="hold no value for amount"):
        _apply(*fields)
    assert table.refresh().schema().column_names == ["id", "label"]

    table.delete()
    assert _apply(*fields) == ["add:amount"]
    added = table.refresh().schema().find_field("amount")
    assert added.required
    assert added.field_type == DecimalType(10, 2)
