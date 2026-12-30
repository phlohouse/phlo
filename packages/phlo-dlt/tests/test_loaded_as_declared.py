"""A load puts in the table exactly what the source returned, in the declared types."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING

import dlt
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pandera.pandas import DataFrameModel, Field
from phlo.logging import get_logger
from phlo.operations.merge_keys import EmptyMergeKeyError
from phlo_iceberg.resource import IcebergResource
from pyiceberg.catalog.sql import SqlCatalog

from phlo_dlt.decorator import build_ingestion_asset
from phlo_dlt.dlt_helpers import DltStagingError
from phlo_dlt.executor import domain_check_names
from phlo_dlt.pandera_checks import PanderaContractValidationError

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def load(tmp_path, monkeypatch):
    """Return ``load(source, **options)``, which runs an asset and returns the table's rows."""
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "ingestion", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda runtime: (IcebergResource(), "iceberg"),
    )
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "staging"))
    (tmp_path / "staging").mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    runtime = SimpleNamespace(
        run_id="load",
        partition_key=None,
        tags={"phlo/ref": "main", "phlo/project_id": "load-test"},
        resources={},
        logger=get_logger("load"),
    )

    def run(source, **options):
        options = {"unique_key": "id", "partitioned": False, **options}
        asset = build_ingestion_asset(source, table_name="t", group="raw", **options)
        list(asset.run.fn(runtime))
        table = catalog.load_table("raw.t").scan().to_arrow()
        kept = [name for name in table.column_names if not name.startswith(("_dlt", "_phlo"))]
        return sorted(table.select(kept).to_pylist(), key=lambda row: row["id"])

    yield run
    catalog.engine.dispose()


def _schema(**columns: pa.DataType) -> pa.Schema:
    return pa.schema([("id", pa.int64()), *columns.items()])


@pytest.mark.parametrize(
    ("declared", "value"),
    [
        (pa.int32(), 5),
        (pa.float32(), 1.5),
        (pa.decimal128(10, 2), Decimal("9.99")),
        (pa.timestamp("us"), datetime.fromisoformat("2026-01-01T09:00")),
        (pa.date32(), date(2026, 1, 1)),
    ],
)
def test_a_first_load_fits_the_declared_type(load, declared, value):
    rows = load(lambda: [{"id": 1, "v": value}], table_schema=_schema(v=declared))
    assert rows == [{"id": 1, "v": value}]


def test_a_value_too_large_for_the_declared_type_is_refused(load):
    with pytest.raises(Exception, match="int"):
        load(lambda: [{"id": 1, "v": 2**40}], table_schema=_schema(v=pa.int32()))


class Measured(DataFrameModel):
    id: int
    litres: float
    day: date
    count: int = Field(nullable=True)
    checked: bool = Field(nullable=True)


def test_json_values_fit_the_contract_they_mean(load):
    rows = [
        # JSON writes 2.0 as 2, a date as text, and leaves out what it does not know.
        {"id": 1, "litres": 2, "day": "2026-01-01", "count": 3, "checked": True},
        {"id": 2, "litres": 2.5, "day": "2026-01-02", "count": None, "checked": None},
    ]
    loaded = load(lambda: rows, validation_schema=Measured)
    assert loaded == [
        {"id": 1, "litres": 2.0, "day": date(2026, 1, 1), "count": 3, "checked": True},
        {"id": 2, "litres": 2.5, "day": date(2026, 1, 2), "count": None, "checked": None},
    ]


def test_a_fraction_in_a_whole_number_column_still_breaks_the_contract(load):
    frame = pd.DataFrame(
        {
            "id": [1, 2],
            "litres": [1.0, 1.0],
            "day": [date(2026, 1, 1)] * 2,
            "count": [1.5, None],
            "checked": [True, False],
        }
    )
    with pytest.raises(PanderaContractValidationError, match="count"):
        load(lambda: frame, validation_schema=Measured)


class Base(DataFrameModel):
    id: int


class Child(Base):
    name: str


def test_the_key_may_come_from_a_parent_contract(load):
    assert load(lambda: [{"id": 1, "name": "a"}], validation_schema=Child) == [
        {"id": 1, "name": "a"}
    ]


@dlt.source
def _shop():
    return (
        dlt.resource([{"id": 1, "name": "order"}], name="orders"),
        dlt.resource([{"id": 1, "name": "customer"}], name="customers"),
    )


def test_a_source_with_several_tables_is_refused(load):
    schema = _schema(name=pa.string())
    with pytest.raises(DltStagingError, match=r"2 tables \(customers, orders\)"):
        load(_shop, table_schema=schema, on_schema_change="evolve")
    assert load(lambda: _shop().with_resources("orders"), table_schema=schema) == [
        {"id": 1, "name": "order"}
    ]


def test_rows_without_a_merge_key_are_refused(load):
    schema = _schema(name=pa.string())
    rows = [{"id": None, "name": "a"}, {"id": None, "name": "b"}, {"id": 1, "name": "c"}]
    with pytest.raises(EmptyMergeKeyError, match="2 in 'id'"):
        load(lambda: rows, table_schema=schema)


def test_nothing_returned_fails_a_load_that_may_not_be_empty(load):
    with pytest.raises(DltStagingError, match="returned nothing"):
        load(lambda: None, table_schema=_schema())


def test_a_killed_load_is_not_written_in_place_of_the_next(load, monkeypatch):
    from dlt.pipeline.pipeline import Pipeline

    schema = _schema(name=pa.string())

    def killed(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Pipeline, "load", killed)
        with pytest.raises(KeyboardInterrupt):
            load(lambda: [{"id": 1, "name": "old"}], table_schema=schema)
    assert load(lambda: [{"id": 1, "name": "new"}], table_schema=schema) == [
        {"id": 1, "name": "new"}
    ]


def test_a_finished_load_leaves_no_rows_on_disk(load, tmp_path):
    load(lambda: [{"id": 1, "name": "a"}], table_schema=_schema(name=pa.string()))
    assert not list((tmp_path / "staging").rglob("*.parquet"))


@pytest.mark.parametrize("mode", ["freeze", "discard_rows"])
def test_a_data_frame_with_narrower_numbers_is_no_schema_change(load, mode):
    schema = _schema(price=pa.decimal128(38, 9))
    frame = pd.DataFrame([{"id": 1, "price": Decimal("1.50")}])
    load(lambda: frame, table_schema=schema, on_schema_change=mode)
    later = pd.DataFrame([{"id": 2, "price": Decimal("22.5")}])
    rows = load(lambda: later, table_schema=schema, on_schema_change=mode)
    assert [row["price"] for row in rows] == [Decimal("1.50"), Decimal("22.5")]


def test_every_domain_check_has_its_own_name():
    def positive(frame):
        return None

    checks = [lambda frame: None, positive, lambda frame: None, positive]
    assert domain_check_names(checks) == ["check_1", "positive", "check_3", "positive_4"]


def test_conforming_leaves_files_that_already_fit(tmp_path: Path):
    from phlo_dlt.dlt_helpers import conform_to_declared_types

    path = tmp_path / "rows.parquet"
    pq.write_table(pa.table({"id": pa.array([1], pa.int64())}), path)
    before = path.stat().st_mtime_ns
    conform_to_declared_types([path], _schema())
    assert path.stat().st_mtime_ns == before


def test_one_object_and_an_async_generator_are_rows(load):
    async def pages():
        yield {"id": 2}

    assert load(lambda: {"id": 1}, table_schema=_schema()) == [{"id": 1}]
    assert load(pages, table_schema=_schema()) == [{"id": 1}, {"id": 2}]
