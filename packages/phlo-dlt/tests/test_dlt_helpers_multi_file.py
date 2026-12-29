"""Tests for multi-file DLT staging and write helpers.

Covers parquet collection across load packages, merges into the table store via
the neutral observer surface only, staged object inventory identity, and
source-identity normalization that redacts query credentials.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, ClassVar

import dlt
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from pyiceberg.schema import Schema
from pyiceberg.types import NestedField, StringType

from phlo_dlt.dlt_helpers import (
    DltStagingError,
    extract_to_parquet,
    merge_to_table_store,
    stage_to_parquet,
)
from phlo_dlt.evidence import (
    dlt_execution_identity,
    dlt_observed_metrics,
    normalize_source_identity,
    staged_object_inventory,
    table_state,
)
from phlo_dlt.registry import TableConfig


def test_stage_to_parquet_collects_all_files_across_load_packages(tmp_path) -> None:
    log = get_logger("test-multifile-staging")
    relative_file = tmp_path / "staging" / "part-1.parquet"
    absolute_file = tmp_path / "part-2.parquet"
    relative_file.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"id": [1]}), relative_file)
    pq.write_table(pa.table({"id": [2]}), absolute_file)
    load_info = SimpleNamespace(
        load_packages=[
            SimpleNamespace(
                jobs={"completed_jobs": [SimpleNamespace(file_path="staging/part-1.parquet")]}
            ),
            SimpleNamespace(
                jobs={"completed_jobs": [SimpleNamespace(file_path=str(absolute_file))]}
            ),
        ]
    )
    pipeline = SimpleNamespace(
        pipeline_name="test_pipeline",
        run=lambda _source, loader_file_format="parquet": load_info,
    )

    staged = stage_to_parquet(log, pipeline, object(), tmp_path)

    assert staged.parquet_paths == [relative_file.resolve(), absolute_file]
    assert staged.load_info is load_info


def test_merge_to_table_store_appends_all_files_in_one_write(tmp_path) -> None:
    """A load staged as several files is one store write, so one commit.

    Writing file by file committed each file separately: a crash between
    commits left part of the load published.
    """
    left_path = tmp_path / "left.parquet"
    right_path = tmp_path / "right.parquet"
    pd.DataFrame([{"name": "alpha"}]).to_parquet(left_path)
    pd.DataFrame([{"name": "beta"}]).to_parquet(right_path)

    append_calls: list[str] = []

    class TableStoreStub:
        def ensure_table(self, **_kwargs):
            return None

        def append_parquet(
            self, *, table_name: str, data_path: str, override_ref: str | None = None
        ):
            append_calls.append(data_path)
            return {"rows_inserted": 1, "rows_deleted": 0}

    metrics = merge_to_table_store(
        log=get_logger("test-append-all"),
        table_store=TableStoreStub(),
        table_config=TableConfig(
            table_name="entries",
            table_schema=Schema(
                NestedField(field_id=1, name="name", field_type=StringType(), required=False)
            ),
            validation_schema=None,
            unique_key="name",
            group_name="raw",
        ),
        parquet_paths=[left_path, right_path],
        branch_name="main",
        merge_strategy="append",
    )

    assert metrics == {"rows_inserted": 1, "rows_deleted": 0}
    assert len(append_calls) == 1
    assert pq.read_table(append_calls[0]).column("name").to_pylist() == ["alpha", "beta"]


def _replace(tmp_path, table_store):
    paths = [tmp_path / "left.parquet", tmp_path / "right.parquet"]
    for path, name in zip(paths, ("alpha", "beta"), strict=True):
        pd.DataFrame([{"name": name}]).to_parquet(path)
    return merge_to_table_store(
        log=get_logger("test-replace"),
        table_store=table_store,
        table_config=TableConfig(
            table_name="entries",
            table_schema=Schema(
                NestedField(field_id=1, name="name", field_type=StringType(), required=False)
            ),
            validation_schema=None,
            unique_key="name",
            group_name="raw",
        ),
        parquet_paths=paths,
        branch_name="main",
        merge_strategy="replace",
    )


def test_replace_writes_all_of_the_load_over_the_table_at_once(tmp_path) -> None:
    written: list[list[str]] = []

    class TableStoreStub:
        def ensure_table(self, **_kwargs):
            return None

        def overwrite_parquet(self, *, table_name, data_path, override_ref=None):
            written.append(pq.read_table(data_path).column("name").to_pylist())
            return {"rows_inserted": 2, "rows_deleted": 5}

    assert _replace(tmp_path, TableStoreStub()) == {"rows_inserted": 2, "rows_deleted": 5}
    assert written == [["alpha", "beta"]]


@pytest.mark.parametrize(
    ("declared", "policy"), [(("name", "shade"), "additive"), (("shade",), "strict")]
)
def test_a_replaced_table_gains_only_columns_that_are_declared(tmp_path, declared, policy) -> None:
    class TableStoreStub:
        support = SimpleNamespace(schema_policies=frozenset({"strict", "additive"}))
        asked: ClassVar[list[str]] = []

        def ensure_table(self, *, schema_policy, **_kwargs):
            self.asked.append(schema_policy)

        def overwrite_parquet(self, *, schema_policy, table_name, data_path, override_ref=None):
            self.asked.append(schema_policy)
            return {}

    path = tmp_path / "load.parquet"
    pd.DataFrame([{"name": "alpha"}]).to_parquet(path)
    merge_to_table_store(
        log=get_logger("test-replace"),
        table_store=TableStoreStub(),
        table_config=TableConfig(
            table_name="entries",
            table_schema=pa.schema([(name, pa.string()) for name in declared]),
            validation_schema=None,
            unique_key="name",
            group_name="raw",
        ),
        parquet_paths=[path],
        branch_name="main",
        merge_strategy="replace",
    )
    assert TableStoreStub.asked == [policy, policy]


def test_replace_is_refused_by_a_store_that_cannot_overwrite(tmp_path) -> None:
    class TableStoreStub:
        def ensure_table(self, **_kwargs):
            return None

    with pytest.raises(PhloConfigError, match="replace"):
        _replace(tmp_path, TableStoreStub())


def test_merge_to_table_store_forwards_deduplication_options(tmp_path) -> None:
    parquet_path = tmp_path / "updates.parquet"
    pd.DataFrame([{"event_id": "e1", "status": "sent"}]).to_parquet(parquet_path)

    merge_calls: list[dict] = []

    class TableStoreStub:
        def ensure_table(self, **_kwargs):
            return None

        def merge_parquet(
            self,
            *,
            table_name: str,
            data_path: str,
            unique_key: str,
            override_ref: str | None = None,
            **merge_options,
        ):
            merge_calls.append({"data_path": data_path, **merge_options})
            return {"rows_inserted": 1, "rows_deleted": 1}

    metrics = merge_to_table_store(
        log=get_logger("test-merge-options"),
        table_store=TableStoreStub(),
        table_config=TableConfig(
            table_name="events",
            table_schema=Schema(
                NestedField(field_id=1, name="event_id", field_type=StringType(), required=False)
            ),
            validation_schema=None,
            unique_key="event_id",
            group_name="raw",
        ),
        parquet_paths=[parquet_path],
        branch_name="main",
        merge_strategy="merge",
        merge_config={
            "deduplication": True,
            "deduplication_method": "last",
            "deduplication_order_by": "updated_at",
        },
    )

    assert metrics == {"rows_inserted": 1, "rows_deleted": 1}
    assert len(merge_calls) == 1
    call = merge_calls[0]
    # Data path points at the schema-coerced staging copy, not the source parquet.
    assert call.pop("data_path").endswith("coerced.parquet")
    assert call == {
        "deduplication_method": "last",
        "deduplication_order_by": "updated_at",
    }


def test_table_state_uses_only_the_neutral_observer_surface() -> None:
    class NonIcebergTableStore:
        def get_catalog(self, **_kwargs):  # pragma: no cover - boundary tripwire
            raise AssertionError("dlt must not load provider catalogues")

    assert table_state(NonIcebergTableStore(), "raw.events", "main")["state"] == "unavailable"

    class NeutralTableStore:
        def observe_table_state(self, *, table_name: str, override_ref: str | None = None):
            assert (table_name, override_ref) == ("raw.events", "main")
            return {
                "state": "present",
                "revision": "snapshot-1",
                "schema_hash": "schema-1",
                "metadata": {"provider": "neutral"},
            }

    observed = table_state(NeutralTableStore(), "raw.events", "main")
    assert observed["snapshot_id"] == "snapshot-1"
    assert observed["schema_hash"] == "schema-1"


def test_merge_to_table_store_supports_pyarrow_table_schema(tmp_path) -> None:
    parquet_path = tmp_path / "pokemon.parquet"
    pd.DataFrame([{"pokemon_id": 1, "name": "bulbasaur"}]).to_parquet(parquet_path)

    append_calls: list[str] = []

    class TableStoreStub:
        def ensure_table(self, **_kwargs):
            return None

        def append_parquet(
            self, *, table_name: str, data_path: str, override_ref: str | None = None
        ):
            append_calls.append(data_path)
            return {"rows_inserted": 1, "rows_deleted": 0}

    metrics = merge_to_table_store(
        log=get_logger("test-arrow-schema"),
        table_store=TableStoreStub(),
        table_config=TableConfig(
            table_name="pokemon_species",
            table_schema=pa.schema(
                [
                    pa.field("pokemon_id", pa.int64()),
                    pa.field("name", pa.string()),
                ]
            ),
            validation_schema=None,
            unique_key="pokemon_id",
            group_name="pokemon",
        ),
        parquet_paths=[parquet_path],
        branch_name="main",
        merge_strategy="append",
    )

    assert metrics == {"rows_inserted": 1, "rows_deleted": 0}
    assert len(append_calls) == 1


def test_staged_inventory_tracks_final_file_content_and_collision_safe_identity(tmp_path) -> None:
    path = tmp_path / "part.parquet"
    pd.DataFrame([{"name": "before"}]).to_parquet(path)
    before = staged_object_inventory([path])[0]

    pd.DataFrame([{"name": "after"}, {"name": "after-2"}]).to_parquet(path)
    after = staged_object_inventory([path])[0]

    assert before["identity"].startswith("sha256:")
    assert before["identity"] != after["identity"]
    assert before["checksum"] != after["checksum"]
    assert before["record_count"] == 1
    assert after["record_count"] == 2


def test_source_identity_preserves_port_and_redacts_query_credentials() -> None:
    assert (
        normalize_source_identity(None, "https://example.test:8443/api?client_secret=TOPSECRET")
        == "https://example.test:8443/api"
    )
    assert normalize_source_identity(None, "https://[2001:db8::1]:8443/api") == (
        "https://[2001:db8::1]:8443/api"
    )


def test_managed_extraction_isolates_datasets_and_returns_real_load_evidence(tmp_path, monkeypatch):
    create_pipeline = dlt.pipeline

    def local_pipeline(**kwargs):
        # Redirect storage only; extraction, job discovery and load evidence are real.
        kwargs["pipelines_dir"] = str(tmp_path / "pipelines")
        kwargs["destination"] = dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket"))
        return create_pipeline(**kwargs)

    monkeypatch.setattr(dlt, "pipeline", local_pipeline)
    for name, record_id in (("orders", 7), ("customers", 29)):
        staged = extract_to_parquet(
            dlt.resource([{"id": record_id}], name="records"),
            pipeline_name=name,
            log=get_logger("test-managed-extraction"),
        )
        assert len(staged.parquet_paths) == 1
        assert staged.parquet_paths[0].is_relative_to(tmp_path / "pipelines" / name)
        rows = pq.read_table(staged.parquet_paths[0]).to_pylist()
        assert [row["id"] for row in rows] == [record_id]
        published_paths = list((tmp_path / "bucket" / name).rglob("*.parquet"))
        assert len(published_paths) == 1
        assert pq.read_table(published_paths[0]).column("id").to_pylist() == [record_id]
        assert rows[0]["_dlt_load_id"] in staged.load_info.loads_ids
        assert staged.elapsed_seconds >= 0


@pytest.mark.parametrize(
    ("parameters", "source", "expected"),
    [
        ({"execution_id": "explicit"}, SimpleNamespace(load_id="source"), "explicit"),
        ({"load_id": "explicit-load"}, SimpleNamespace(load_id="source"), "explicit-load"),
        ({}, SimpleNamespace(load_id="source"), "source"),
        ({}, SimpleNamespace(_load_id="private-source"), "private-source"),
        ({}, object(), "package"),
    ],
)
def test_explicit_load_evidence_preserves_identity_precedence(parameters, source, expected):
    load_info = SimpleNamespace(
        load_packages=[SimpleNamespace(load_id="package")],
        metrics={"records_read": 17, "bytes_read": 281},
    )
    assert dlt_execution_identity(load_info, source, parameters, []) == (expected, True)
    assert dlt_observed_metrics(load_info) == {"records_read": 17, "bytes_read": 281}


@pytest.mark.parametrize(
    "item",
    [
        pa.table({"id": [1, 2]}),
        pd.DataFrame({"id": [1, 2]}),
        [{"id": 1}, {"id": 2}],
    ],
    ids=["arrow", "pandas", "records"],
)
def test_every_item_type_stages_the_load_columns_table_stores_require(tmp_path, monkeypatch, item):
    create_pipeline = dlt.pipeline

    def local_pipeline(**kwargs):
        kwargs["pipelines_dir"] = str(tmp_path / "pipelines")
        kwargs["destination"] = dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket"))
        return create_pipeline(**kwargs)

    monkeypatch.setattr(dlt, "pipeline", local_pipeline)
    staged = extract_to_parquet(
        dlt.resource([item], name="records"),
        pipeline_name="arrow_items",
        log=get_logger("test-arrow-load-columns"),
    )

    rows = pq.read_table(staged.parquet_paths[0]).to_pylist()
    assert [row["id"] for row in rows] == [1, 2]
    assert {row["_dlt_load_id"] for row in rows} <= set(staged.load_info.loads_ids)
    assert len({row["_dlt_id"] for row in rows}) == 2


@pytest.mark.parametrize(
    "empty",
    [pa.table({"id": pa.array([], pa.int64())}), pd.DataFrame({"id": pd.Series([], dtype=object)})],
    ids=["arrow", "pandas"],
)
def test_a_table_without_rows_is_an_empty_load(tmp_path, monkeypatch, empty):
    create_pipeline = dlt.pipeline

    def local_pipeline(**kwargs):
        kwargs["pipelines_dir"] = str(tmp_path / "pipelines")
        kwargs["destination"] = dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket"))
        return create_pipeline(**kwargs)

    monkeypatch.setattr(dlt, "pipeline", local_pipeline)

    def stage(allow_empty: bool):
        return extract_to_parquet(
            dlt.resource([empty], name="records"),
            pipeline_name="no_rows",
            log=get_logger("test-no-rows"),
            allow_empty=allow_empty,
        )

    assert stage(True).parquet_paths == []
    with pytest.raises(DltStagingError, match="without producing parquet files"):
        stage(False)


def test_a_column_removed_from_the_schema_does_not_come_back_on_a_retry(tmp_path, monkeypatch):
    create_pipeline = dlt.pipeline

    def local_pipeline(**kwargs):
        kwargs["pipelines_dir"] = str(tmp_path / "pipelines")
        kwargs["destination"] = dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket"))
        return create_pipeline(**kwargs)

    monkeypatch.setattr(dlt, "pipeline", local_pipeline)
    cursors: list[int] = []
    kept: dict[str, Any] = {}

    def load(record_id: int, columns: dict[str, Any]) -> list[str]:
        @dlt.resource(name="records", columns=columns)
        # reason: dlt finds an incremental cursor by reading the parameter default.
        def records(cursor=dlt.sources.incremental("id", initial_value=0)):  # noqa: B008
            cursors.append(cursor.last_value)
            yield [{"id": record_id}]

        staged = extract_to_parquet(
            records,
            pipeline_name="orders",
            log=get_logger("test-removed-column"),
            source_state=dict(kept),
        )
        kept.update(staged.source_state)
        return pq.read_schema(staged.parquet_paths[0]).names

    assert "source" in load(1, {"source": {"data_type": "text", "nullable": True}})
    assert "source" not in load(2, {})
    assert cursors == [0, 1]


def test_merge_to_table_store_merges_multi_file_load_once_with_unified_columns(tmp_path) -> None:
    first = tmp_path / "first.parquet"
    second = tmp_path / "second.parquet"
    pq.write_table(pa.table({"id": [1, 2], "label": ["a", "b"]}), first)
    pq.write_table(pa.table({"id": [3], "label": ["c"], "extra": [1.5]}), second)
    merge_calls: list[str] = []

    class TableStoreStub:
        support = SimpleNamespace(schema_policies=frozenset({"strict"}))

        def ensure_table(self, **_kwargs):
            return None

        def merge_parquet(self, *, data_path: str, **_kwargs):
            merge_calls.append(data_path)
            return {"rows_inserted": pq.read_metadata(data_path).num_rows, "rows_deleted": 0}

    metrics = merge_to_table_store(
        log=get_logger("test-merge-once"),
        table_store=TableStoreStub(),
        table_config=TableConfig(
            table_name="events",
            table_schema=pa.schema([("id", pa.int64()), ("label", pa.string())]),
            validation_schema=None,
            unique_key="id",
            group_name="raw",
        ),
        parquet_paths=[first, second],
        branch_name="main",
        merge_strategy="merge",
    )

    assert metrics["rows_inserted"] == 3
    assert len(merge_calls) == 1
    combined = pq.read_table(merge_calls[0])
    assert combined.column("id").to_pylist() == [1, 2, 3]
    assert combined.column("extra").to_pylist() == [None, None, 1.5]
