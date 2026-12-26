"""on_schema_change enforces DLT schema contracts and a matching store policy per source."""

from types import SimpleNamespace

import dlt
import pandas as pd
import phlo
import pyarrow as pa
import pytest
from pandera.pandas import DataFrameModel
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo_iceberg.resource import IcebergResource
from pydantic import BaseModel
from pyiceberg.catalog.memory import InMemoryCatalog

from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets
from phlo_dlt.schema_change import (
    ON_SCHEMA_CHANGE_VALUES,
    SchemaChangeError,
    apply_schema_change_policy,
    resolve_store_schema_policy,
)


class Watering(DataFrameModel):
    event_id: int
    bed_id: str
    litres: float


@pytest.fixture
def lakehouse(tmp_path, monkeypatch):
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = InMemoryCatalog("ingestion", warehouse=warehouse.as_uri())
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda runtime: (IcebergResource(), "iceberg"),
    )

    def setup_pipeline(pipeline_name, dataset_name):
        pipeline = dlt.pipeline(
            pipeline_name=pipeline_name,
            destination=dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket")),
            dataset_name=dataset_name,
            pipelines_dir=str(tmp_path / "pipelines"),
        )
        return pipeline, tmp_path / "pipelines" / pipeline_name

    monkeypatch.setattr("phlo_dlt.dlt_helpers.setup_dlt_pipeline", setup_pipeline)
    clear_ingestion_assets()
    yield catalog
    clear_ingestion_assets()


def _ingest(rows, **policy):
    @phlo.ingest.dlt(
        table_name="watering",
        unique_key="event_id",
        group="raw",
        validation_schema=Watering,
        validate=False,
        strict_validation=False,
        **policy,
    )
    def watering(partition_date):
        yield from rows

    return watering


def _runner(partition_key):
    runtime = SimpleNamespace(
        run_id="schema-change",
        partition_key=partition_key,
        tags={"phlo/ref": "main", "phlo/project_id": "schema-change-test"},
        resources={},
        logger=get_logger("schema-change"),
    )
    return lambda: list(get_ingestion_assets()[0].run.fn(runtime))


FIRST = [{"event_id": 1, "bed_id": "old", "litres": 2.5}]
DRIFTED = [
    {"event_id": 2, "bed_id": "new", "litres": 4.0, "watering_method": "drip"},
    {"event_id": 3, "bed_id": "plain", "litres": 1.0},
]


@pytest.mark.parametrize(
    ("mode", "loaded", "has_column"),
    [
        ("evolve", {1: None, 2: "drip", 3: None}, True),
        ("discard_columns", {1: None, 2: None, 3: None}, False),
        ("discard_rows", {1: None, 3: None}, False),
    ],
)
def test_second_load_with_new_column(lakehouse, mode, loaded, has_column):
    rows = list(FIRST)
    _ingest(rows, on_schema_change=mode)
    run = _runner("2026-10-07")
    run()
    rows[:] = DRIFTED
    _runner("2026-10-08")()

    table = lakehouse.load_table("raw.watering")
    assert ("watering_method" in table.schema().column_names) is has_column
    result = {
        row["event_id"]: row.get("watering_method") for row in table.scan().to_arrow().to_pylist()
    }
    assert result == loaded


def _ingest_frames(rows, **policy):
    @phlo.ingest.dlt(
        table_name="watering",
        unique_key="event_id",
        group="raw",
        validation_schema=Watering,
        validate=False,
        strict_validation=False,
        **policy,
    )
    def watering(partition_date):
        return pd.DataFrame(rows)


@pytest.mark.parametrize(
    ("mode", "loaded"),
    [("discard_columns", {1, 2, 3}), ("discard_rows", {1, 3}), ("freeze", {1, 2})],
)
def test_data_frame_loads_into_a_table_with_required_columns(lakehouse, mode, loaded):
    rows = list(FIRST)
    _ingest_frames(rows, on_schema_change=mode)
    _runner("2026-10-07")()
    assert lakehouse.load_table("raw.watering").schema().find_field("event_id").required

    # Freeze gets the same columns again, which is not a change to refuse.
    rows[:] = [{"event_id": 2, "bed_id": "x", "litres": 1.0}] if mode == "freeze" else DRIFTED
    _runner("2026-10-08")()

    table = lakehouse.load_table("raw.watering")
    assert "watering_method" not in table.schema().column_names
    assert {row["event_id"] for row in table.scan().to_arrow().to_pylist()} == loaded


class WateringRow(BaseModel):
    event_id: int
    bed_id: str
    litres: float


@pytest.mark.parametrize("hints", [{"primary_key": "event_id"}, {"columns": WateringRow}])
def test_freeze_accepts_a_resource_that_declares_its_columns(lakehouse, hints):
    rows = list(FIRST)

    @phlo.ingest.dlt(
        table_name="watering",
        unique_key="event_id",
        group="raw",
        validation_schema=Watering,
        validate=False,
        strict_validation=False,
        on_schema_change="freeze",
    )
    def watering(partition_date):
        return dlt.resource(rows, name="watering", **hints)

    _runner("2026-10-07")()
    rows[:] = [{"event_id": 2, "bed_id": "x", "litres": 1.0}]
    _runner("2026-10-08")()
    loaded = lakehouse.load_table("raw.watering").scan().to_arrow().to_pylist()
    assert {row["event_id"] for row in loaded} == {1, 2}


def test_an_empty_required_value_is_still_refused(lakehouse):
    rows = list(FIRST)
    _ingest_frames(rows, on_schema_change="discard_columns")
    _runner("2026-10-07")()
    rows[:] = [{"event_id": 2, "bed_id": None, "litres": 1.0}]
    with pytest.raises(Exception, match="bed_id"):
        _runner("2026-10-08")()
    loaded = lakehouse.load_table("raw.watering").scan().to_arrow().to_pylist()
    assert {row["event_id"] for row in loaded} == {1}


def test_freeze_fails_naming_column_and_leaves_table_unchanged(lakehouse):
    rows = list(FIRST)
    _ingest(rows, on_schema_change="freeze")
    _runner("2026-10-07")()
    before = lakehouse.load_table("raw.watering")
    before_location, before_rows = before.metadata_location, before.scan().to_arrow().to_pylist()

    rows[:] = DRIFTED
    with pytest.raises(SchemaChangeError) as raised:
        _runner("2026-10-08")()

    message = str(raised.value)
    assert "watering_method" in message
    assert "raw.watering" in message
    assert "Nothing was written" in message
    after = lakehouse.load_table("raw.watering")
    assert after.metadata_location == before_location
    assert after.scan().to_arrow().to_pylist() == before_rows

    # The rejected package must not poison the partition: a corrected source loads.
    rows[:] = [{"event_id": 4, "bed_id": "fixed", "litres": 3.0}]
    _runner("2026-10-08")()
    assert 4 in {
        r["event_id"] for r in lakehouse.load_table("raw.watering").scan().to_arrow().to_pylist()
    }


def test_freeze_rejects_a_type_change(lakehouse):
    rows = list(FIRST)
    _ingest(rows, on_schema_change="freeze")
    _runner("2026-10-07")()
    rows[:] = [{"event_id": 2, "bed_id": "x", "litres": "lots"}]
    with pytest.raises(SchemaChangeError, match="litres"):
        _runner("2026-10-08")()


@pytest.mark.parametrize("mode", ON_SCHEMA_CHANGE_VALUES)
def test_first_load_defines_the_table_under_every_mode(lakehouse, mode):
    _ingest(list(FIRST), on_schema_change=mode)
    _runner("2026-10-07")()
    assert lakehouse.load_table("raw.watering").scan().to_arrow().num_rows == 1


def test_default_is_unchanged_and_defers_to_schema_policy():
    spec = _ingest(list(FIRST))
    assert spec._phlo_table_config.on_schema_change is None
    assert spec._phlo_table_config.schema_policy == "strict"
    clear_ingestion_assets()


@pytest.mark.parametrize(
    ("mode", "policy"),
    [
        ("evolve", "additive"),
        ("freeze", "strict"),
        ("discard_columns", "drop_extra"),
        ("discard_rows", "strict"),
    ],
)
def test_each_value_fixes_the_matching_store_policy(mode, policy):
    assert resolve_store_schema_policy(mode, "strict") == policy
    spec = _ingest(list(FIRST), on_schema_change=mode)
    assert spec._phlo_table_config.schema_policy == policy
    clear_ingestion_assets()


def test_values_cover_the_documented_set():
    assert ON_SCHEMA_CHANGE_VALUES == ("evolve", "freeze", "discard_columns", "discard_rows")


def test_unknown_value_and_conflicting_schema_policy_fail_at_decoration():
    with pytest.raises(PhloConfigError, match="Unknown on_schema_change"):
        _ingest([], on_schema_change="ignore")
    with pytest.raises(PhloConfigError, match="cannot be combined with schema_policy='additive'"):
        _ingest([], on_schema_change="freeze", schema_policy="additive")


def test_asset_metadata_records_the_policy():
    _ingest([], on_schema_change="discard_rows")
    assert get_ingestion_assets()[0].metadata["on_schema_change"] == "discard_rows"
    clear_ingestion_assets()


def test_table_store_that_cannot_report_columns_is_rejected_before_extraction():
    @dlt.resource(name="watering")
    def resource():
        raise AssertionError("must not extract")
        yield

    with pytest.raises(PhloConfigError, match="cannot"):
        apply_schema_change_policy(
            resource, mode="freeze", table_store=SimpleNamespace(), table_name="raw.t", ref="main"
        )
    assert (
        apply_schema_change_policy(
            resource, mode="evolve", table_store=SimpleNamespace(), table_name="raw.t", ref="main"
        )
        is resource
    )


def test_absent_table_leaves_the_source_untouched():
    store = SimpleNamespace(observe_table_schema=lambda *, table_name, override_ref: None)

    @dlt.resource(name="watering")
    def resource():
        yield from FIRST

    assert (
        apply_schema_change_policy(
            resource, mode="freeze", table_store=store, table_name="raw.t", ref="main"
        )
        is resource
    )


def test_known_columns_become_the_sources_dlt_schema():
    known = pa.schema([("event_id", pa.int64()), ("bed_id", pa.string()), ("_dlt_id", pa.string())])
    store = SimpleNamespace(observe_table_schema=lambda *, table_name, override_ref: known)

    @dlt.resource(name="watering")
    def resource():
        yield from FIRST

    source = apply_schema_change_policy(
        resource, mode="discard_rows", table_store=store, table_name="raw.t", ref="main"
    )
    columns = source.schema.tables["watering"]["columns"]
    assert {name: col["data_type"] for name, col in columns.items()} == {
        "event_id": "bigint",
        "bed_id": "text",
    }
    assert source.resources["watering"].compute_table_schema()["schema_contract"] == {
        "tables": "evolve",
        "columns": "discard_row",
        "data_type": "discard_row",
    }


def test_resource_with_a_computed_table_name_is_rejected():
    store = SimpleNamespace(
        observe_table_schema=lambda *, table_name, override_ref: pa.schema([("id", pa.int64())])
    )

    @dlt.resource(name="events", table_name=lambda item: f"events_{item['kind']}")
    def resource():
        yield {"kind": "a"}

    with pytest.raises(PhloConfigError, match="cannot enforce a contract on resource 'events'"):
        apply_schema_change_policy(
            resource, mode="freeze", table_store=store, table_name="raw.t", ref="main"
        )


def test_only_the_destination_resource_is_judged_against_its_columns():
    known = pa.schema([("event_id", pa.int64())])
    store = SimpleNamespace(observe_table_schema=lambda *, table_name, override_ref: known)

    @dlt.source(name="multi")
    def multi():
        @dlt.resource(name="watering")
        def watering():
            yield {"event_id": 1}

        @dlt.resource(name="other")
        def other():
            yield {"unrelated": 1}

        return watering, other

    source = apply_schema_change_policy(
        multi(),
        mode="freeze",
        table_store=store,
        table_name="raw.watering",
        ref="main",
        resource_name="watering",
    )
    assert "event_id" in source.schema.tables["watering"]["columns"]
    assert "event_id" not in source.schema.tables.get("other", {}).get("columns", {})
    assert source.resources["watering"].compute_table_schema().get("schema_contract")
    assert not source.resources["other"].compute_table_schema().get("schema_contract")


def test_approve_tags_the_asset_for_the_promotion_gate():
    _ingest([], approve=True)
    assert get_ingestion_assets()[0].tags["phlo/approve"] == "required"
    clear_ingestion_assets()
    _ingest([])
    assert "phlo/approve" not in get_ingestion_assets()[0].tags
    clear_ingestion_assets()


def test_resolve_store_schema_policy_property_rejects_unknown_modes():
    from hypothesis import given
    from hypothesis import strategies as st

    @given(
        mode=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=20).filter(
            lambda value: value not in ON_SCHEMA_CHANGE_VALUES
        ),
        policy=st.sampled_from(["strict", "additive", "drop_extra"]),
    )
    def check(mode: str, policy: str) -> None:
        with pytest.raises(PhloConfigError, match="Unknown on_schema_change"):
            resolve_store_schema_policy(mode, policy)

    check()
