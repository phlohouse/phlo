"""Tests for Ingestion Decorator Module.

This module contains unit tests for the phlo-dlt decorator module.
Tests cover decorator application, schema auto-generation, asset registration,
configuration parameters, and error handling.
"""

import hashlib
import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
import pyarrow as pa
import pyarrow.parquet as pq
from pandera.pandas import DataFrameModel, Field

pytest.importorskip("pyiceberg")

from phlo.contracts import Consumer, SLA
from phlo.capabilities.specs import CheckResult
from phlo.logging import get_logger
from phlo.run_evidence import SQLiteRunEvidenceStore
from phlo.run_evidence.hooks import CoreRunEvidenceHookProvider
from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets, phlo_ingestion
from phlo_dlt.dlt_helpers import (
    DltStagingResult,
    get_branch_from_context,
    get_write_branch_from_context,
)
from phlo_dlt.executor import DltIngester
from phlo_dlt.registry import TableConfig
from pyiceberg.schema import Schema
from pyiceberg.types import NestedField, StringType


LOAD_COLUMNS = [
    "_dlt_load_id",
    "_dlt_id",
    "_phlo_row_id",
    "_phlo_ingested_at",
    "_phlo_partition_date",
    "_phlo_run_id",
]


@pytest.fixture(autouse=True)
def _clear_ingestion_registry() -> None:
    """Clear the ingestion asset registry before each test."""
    clear_ingestion_assets()


def test_ingestion_declares_its_physical_relation() -> None:
    class ReadingSchema(DataFrameModel):
        id: int

    @phlo_ingestion(
        table_name="sensor_events", unique_key="id", group="ingest", validation_schema=ReadingSchema
    )
    def events(partition_date: str):
        return object()

    asset = get_ingestion_assets()[0]
    assert asset.key == "dlt_sensor_events"
    assert asset.metadata["phlo/relation"] == "raw.sensor_events"


def test_ingestion_declares_layer_independently_of_group() -> None:
    class ReadingSchema(DataFrameModel):
        id: int

    @phlo_ingestion(
        table_name="sensor_events",
        unique_key="id",
        group="registry",
        layer="bronze",
        validation_schema=ReadingSchema,
    )
    def events(partition_date: str):
        return []

    asset = get_ingestion_assets()[0]
    assert asset.metadata["phlo/layer"] == "bronze"
    assert asset.group == "registry"


def test_strict_domain_quality_failure_preserves_main_through_wap_and_evidence(
    monkeypatch, tmp_path
) -> None:
    """A rejected staged row must not alter main or promote its WAP branch."""

    class _Schema(DataFrameModel):
        id: int

    class _WapTableStore:
        """Represent the public table-store/WAP boundary used by the decorated asset."""

        def __init__(self) -> None:
            self._rows: dict[str, list[dict[str, Any]]] = {}

        def schema_from_validation_schema(self, validation_schema: type[Any]) -> pa.Schema:
            assert validation_schema is _Schema
            return pa.schema([pa.field("id", pa.int64(), nullable=False)])

        def ensure_table(self, **kwargs: Any) -> None:
            self._rows.setdefault(str(kwargs["override_ref"]), [])

        def merge_parquet(self, **kwargs: Any) -> dict[str, int]:
            ref = str(kwargs["override_ref"])
            rows = pq.read_table(kwargs["data_path"]).to_pylist()
            self._rows.setdefault(ref, []).extend(rows)
            return {"rows_inserted": len(rows), "rows_deleted": 0}

        def rows(self, ref: str) -> list[dict[str, Any]]:
            return list(self._rows.get(ref, []))

        def catalog_hash(self, ref: str) -> str:
            encoded = json.dumps(self.rows(ref), sort_keys=True).encode()
            return hashlib.sha256(encoded).hexdigest()

        def observe_table_state(self, **kwargs: Any) -> dict[str, Any]:
            ref = str(kwargs["override_ref"])
            rows = self.rows(ref)
            return {
                "state": "present" if rows else "absent",
                "snapshot_id": self.catalog_hash(ref),
                "schema_hash": "test-schema-v1",
                "metadata": {"row_count": len(rows)},
            }

    store = _WapTableStore()
    seed_path = tmp_path / "seed.parquet"
    pq.write_table(pa.table({"id": [1]}), seed_path)
    store.ensure_table(table_name="raw.events", schema=pa.schema([]), override_ref="main")
    store.merge_parquet(
        table_name="raw.events",
        data_path=seed_path,
        unique_key="id",
        override_ref="main",
    )
    main_before = store.rows("main")
    main_hash_before = store.catalog_hash("main")

    rejected_path = tmp_path / "rejected.parquet"
    pq.write_table(pa.table({"id": [2]}), rejected_path)
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (store, "representative-wap-store"),
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.extract_to_parquet",
        lambda **_kwargs: DltStagingResult([rejected_path], 0.01, None),
    )

    @phlo_ingestion(
        table_name="events",
        unique_key="id",
        group="raw",
        validation_schema=_Schema,
        add_metadata_columns=False,
        quality_checks=[lambda frame: "id 2 is rejected" if 2 in frame["id"].values else None],
    )
    def events(partition_date: str):
        return object()

    evidence_store = SQLiteRunEvidenceStore(":memory:")
    from phlo.hooks import get_hook_bus

    hook_bus = get_hook_bus()
    hook_bus.clear()
    hook_bus.register_provider(CoreRunEvidenceHookProvider(evidence_store), plugin_name="test")
    runtime = SimpleNamespace(
        run_id="run-domain-quality-failure",
        partition_key="2026-08-29",
        tags={
            "phlo/project_id": "project-domain-quality",
            "phlo/attempt": "1",
            "phlo/ref": "main",
            "phlo/wap_branch": "wap-domain-quality-failure",
        },
        resources={},
        logger=get_logger("test_domain_quality_wap"),
    )
    results: list[CheckResult] = []
    try:
        with pytest.raises(RuntimeError, match="Domain quality check failed"):
            for result in get_ingestion_assets()[0].run.fn(runtime):
                assert isinstance(result, CheckResult)
                results.append(result)
    finally:
        hook_bus.clear()

    assert [(result.check_name, result.passed) for result in results] == [
        ("pandera_contract", True),
        ("quality_<lambda>", False),
    ]
    assert store.rows("main") == main_before
    assert store.catalog_hash("main") == main_hash_before
    assert store.rows("wap-domain-quality-failure") == []
    run = evidence_store.get_run("project-domain-quality", "run-domain-quality-failure")
    assert run is not None
    assert run["status"] == "failed"
    assert str(run["failure_summary"]).startswith("DomainQualityValidationError:fingerprint:")
    durable_events = evidence_store.list_events(
        "project-domain-quality", "run-domain-quality-failure"
    )
    assert any(
        event["event_type"] == "run_evidence.observation"
        and event["payload"]["status"] == "failed"
        and str(event["payload"]["error"]).startswith("DomainQualityValidationError:fingerprint:")
        for event in durable_events
    )
    assert evidence_store.count_events("project-domain-quality", "run-domain-quality-failure") > 0
    resources = evidence_store.list_resources(
        "project-domain-quality", "run-domain-quality-failure", attempt=1
    )
    assert any(
        resource["resource_kind"] == "quality_check" and resource["metadata"]["status"] == "failed"
        for resource in resources
    )
    # Both checks reach the run's evidence before the run fails; the Pandera
    # contract under the Pandera provider, the domain check undeclared.
    quality = {
        result["check_id"]: bool(result["passed"])
        for result in evidence_store.list_quality_results(
            "project-domain-quality", "run-domain-quality-failure"
        )
    }
    assert quality == {"pandera_contract": True, "quality_<lambda>": False}
    stage_providers = {
        (stage["stage_type"], stage["provider"])
        for stage in evidence_store.list_stages(
            "project-domain-quality", "run-domain-quality-failure"
        )
    }
    assert {("ingest", "dlt"), ("check", "pandera"), ("check", "hook")} <= stage_providers


def test_blessed_decorator_persists_runtime_correlation(monkeypatch, tmp_path) -> None:
    """The normal decorated asset path persists project and attempt into DLT evidence."""

    class _Schema:
        __annotations__ = {"id": int}

    captured: list[dict[str, Any]] = []
    states = iter(
        [
            {"state": "absent", "snapshot_id": None, "schema_hash": None, "metadata": {}},
            {"state": "present", "snapshot_id": "after", "schema_hash": "schema", "metadata": {}},
        ]
    )
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (SimpleNamespace(), "test-store"),
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.extract_to_parquet",
        lambda **_kwargs: DltStagingResult([tmp_path / "staged.parquet"], 0.01, None),
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.staged_object_inventory",
        lambda _paths: [{"identity": "staged.parquet", "checksum": "abc", "byte_count": 1}],
    )
    monkeypatch.setattr("phlo_dlt.executor.dlt_execution_identity", lambda *args: ("exec-1", True))
    monkeypatch.setattr("phlo_dlt.executor.dlt_observed_metrics", lambda _pipeline: {})
    monkeypatch.setattr("phlo_dlt.executor.table_state", lambda *_args: next(states))
    monkeypatch.setattr(
        "phlo_dlt.executor.merge_to_table_store",
        lambda **_kwargs: {"rows_inserted": 1, "rows_deleted": 0},
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.emit_observation",
        lambda **kwargs: captured.append(kwargs),
    )

    @phlo_ingestion(
        table_name="events",
        unique_key="id",
        group="raw",
        validation_schema=_Schema,
        validate=False,
        add_metadata_columns=False,
    )
    def events(partition_date: str):
        return []

    runtime = SimpleNamespace(
        run_id="run-decorated",
        partition_key="2026-07-13",
        tags={"phlo/project_id": "project-decorated", "phlo/attempt": "2"},
        resources={},
        logger=SimpleNamespace(info=lambda *args, **kwargs: None),
    )

    list(get_ingestion_assets()[0].run.fn(runtime))

    assert captured[0]["run_id"] == "run-decorated"
    assert captured[0]["project_id"] == "project-decorated"
    assert captured[0]["attempt"] == 2
    assert captured[0]["resources"]
    assert all(
        resource["resource_identity"]["tenant"] == "project-decorated"
        for resource in captured[0]["resources"]
    )
    assert captured[0]["resources"][-1]["resource_identity"] == {
        "resource_type": "iceberg_table",
        "resource_id": "raw.events",
        "tenant": "project-decorated",
        "attributes": {"catalog_ref": "main"},
    }


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("mode", ["materialized", "full", "sample"])
def test_staged_checks_are_complete_and_emitted_once_before_strict_failure(
    monkeypatch, tmp_path, strict, mode
) -> None:
    """Both files and every domain callback contribute to the recorded outcome."""

    class PositiveRows(DataFrameModel):
        id: int = Field(gt=0)

    paths = [tmp_path / "first.parquet", tmp_path / "second.parquet"]
    pq.write_table(pa.table({"id": [3]}), paths[0])
    pq.write_table(pa.table({"id": [-7, 11]}), paths[1])
    callback_rows: list[list[int]] = []
    written: list[int] = []

    def reject_negative(frame):
        callback_rows.append(frame["id"].tolist())
        return "negative id" if (frame["id"] < 0).any() else None

    def accept_all(frame):
        callback_rows.append(frame["id"].tolist())
        return None

    def merge(**kwargs):
        for path in kwargs["parquet_paths"]:
            written.extend(pq.read_table(path).column("id").to_pylist())
        return {"rows_inserted": len(written), "rows_deleted": 0}

    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (SimpleNamespace(), "recording-store"),
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.extract_to_parquet",
        lambda **_kwargs: DltStagingResult(paths, 0.01, None),
    )
    monkeypatch.setattr("phlo_dlt.executor.merge_to_table_store", merge)

    @phlo_ingestion(
        table_name="positive_rows",
        unique_key="id",
        group="raw",
        validation_schema=PositiveRows,
        strict_validation=strict,
        validation_mode=mode,
        validation_batch_size=1,
        validation_sample_size=2,
        quality_checks=[reject_negative, accept_all],
        add_metadata_columns=False,
    )
    def rows(partition_date):
        return object()

    runtime = SimpleNamespace(
        partition_key="2026-11-07",
        run_id="staged-checks",
        tags={},
        resources={},
        logger=get_logger("test_staged_checks"),
    )
    emitted = []
    run = get_ingestion_assets()[0].run.fn(runtime)
    if strict:
        with pytest.raises(RuntimeError, match="Pandera contract validation failed"):
            for item in run:
                emitted.append(item)
    else:
        emitted.extend(run)
    checks = [item for item in emitted if isinstance(item, CheckResult)]
    assert [(item.check_name, item.passed) for item in checks] == [
        ("pandera_contract", False),
        ("quality_reject_negative", False),
        ("quality_accept_all", True),
    ]
    assert callback_rows == [[3, -7, 11], [3, -7, 11]]
    assert written == ([] if strict else [3, -7, 11])
    assert checks[0].metadata["schema"] == "PositiveRows"
    assert checks[0].metadata["partition_key"] == "2026-11-07"
    assert checks[0].metadata["total_count"] == (2 if mode == "sample" else 3)
    assert checks[0].metadata["failed_count"] == 1
    assert checks[0].severity == ("error" if strict else "warn")
    assert checks[0].metadata["blocking"] is strict
    if mode != "materialized":
        assert checks[0].metadata["validation_mode"] == mode
        assert checks[0].metadata["validation_scope"] == (
            "prefix_sample" if mode == "sample" else "dataset"
        )


@pytest.mark.parametrize("strict", [True, False])
def test_no_data_runs_checks_on_no_rows(monkeypatch, strict) -> None:
    class EmptyRows(DataFrameModel):
        id: int

    seen: list[tuple[list[str], int]] = []

    def domain(frame):
        seen.append((list(frame.columns), len(frame)))
        return None

    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (SimpleNamespace(), "unused-store"),
    )

    @phlo_ingestion(
        table_name="empty_rows",
        unique_key="id",
        group="raw",
        validation_schema=EmptyRows,
        strict_validation=strict,
        validation_mode="sample",
        quality_checks=[domain],
    )
    def rows(partition_date):
        return None

    runtime = SimpleNamespace(
        partition_key="2026-11-07",
        run_id="no-data-check",
        tags={},
        resources={},
        logger=get_logger("test_empty_checks"),
    )
    results = list(get_ingestion_assets()[0].run.fn(runtime))
    assert len(results) == 3
    check, domain_check, materialization = results
    assert seen == [(["id"], 0)]
    assert isinstance(domain_check, CheckResult) and domain_check.passed
    assert domain_check.check_name == "quality_domain"
    assert isinstance(check, CheckResult) and check.passed
    assert check.metadata["total_count"] == 0
    assert check.metadata["blocking"] is strict
    assert check.metadata["validation_mode"] == "sample"
    assert check.metadata["query_or_sql"] == "status:no_data"
    assert materialization.status == "no_data"


def test_blessed_decorator_persists_runtime_correlation_through_sqlite(
    monkeypatch, tmp_path
) -> None:
    """The real Dagster runtime uses configured project identity without a tag."""

    class _Schema:
        __annotations__ = {"id": int}

    states = iter(
        [
            {"state": "absent", "snapshot_id": None, "schema_hash": None, "metadata": {}},
            {"state": "present", "snapshot_id": "after", "schema_hash": "schema", "metadata": {}},
        ]
    )
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (SimpleNamespace(), "test-store"),
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.extract_to_parquet",
        lambda **_kwargs: DltStagingResult([tmp_path / "staged.parquet"], 0.01, None),
    )
    monkeypatch.setattr(
        "phlo_dlt.executor.staged_object_inventory",
        lambda _paths: [{"identity": "staged.parquet", "checksum": "abc", "byte_count": 1}],
    )
    monkeypatch.setattr("phlo_dlt.executor.dlt_execution_identity", lambda *args: ("exec-1", True))
    monkeypatch.setattr("phlo_dlt.executor.dlt_observed_metrics", lambda _pipeline: {})
    monkeypatch.setattr("phlo_dlt.executor.table_state", lambda *_args: next(states))
    monkeypatch.setattr(
        "phlo_dlt.executor.merge_to_table_store",
        lambda **_kwargs: {"rows_inserted": 1, "rows_deleted": 0},
    )
    monkeypatch.setattr(
        "phlo_dagster.adapter.configured_project_id",
        lambda: "project-durable",
    )

    @phlo_ingestion(
        table_name="events",
        unique_key="id",
        group="raw",
        validation_schema=_Schema,
        validate=False,
        add_metadata_columns=False,
    )
    def events(partition_date: str):
        return []

    tags = {"phlo/attempt": "2", "phlo/run_id": "run-durable"}
    from phlo_dagster.adapter import DagsterRuntime

    runtime_context = SimpleNamespace(
        tags=tags,
        run=SimpleNamespace(run_id="provider-run-durable", tags=tags),
        has_partition_key=True,
        partition_key="2026-07-14",
        log=get_logger("test_durable_decorator"),
        resources=SimpleNamespace(),
    )
    runtime = DagsterRuntime(context=runtime_context)
    store = SQLiteRunEvidenceStore(":memory:")
    from phlo.hooks import get_hook_bus

    global_bus = get_hook_bus()
    global_bus.clear()
    global_bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    try:
        list(get_ingestion_assets()[0].run.fn(runtime))
    finally:
        global_bus.clear()

    run = store.get_run("project-durable", "run-durable")
    assert run is not None and run["attempt"] == 2
    assert store.list_resources("project-durable", "run-durable", attempt=2)
    assert store.list_resources("project-durable", "run-durable", attempt=1) == []
    assert store.count_events("project-durable", "run-durable") > 0
    assert store.get_run("project-durable", "provider-run-durable") is None
    assert store.list_artifacts("project-durable", "run-durable", attempt=2)
    assert store.list_lineage_edges("project-durable", "run-durable", attempt=2)


@pytest.mark.parametrize(
    ("tags", "configured", "expected_project", "expected_error"),
    [
        ({"phlo/project_id": "project"}, "project", "project", None),
        ({"phlo/project_id": "tag"}, "project", None, "project_conflict"),
        ({}, None, None, "project_missing"),
    ],
)
def test_dagster_runtime_project_identity_is_explicit(
    monkeypatch, tags, configured, expected_project, expected_error
):
    from phlo_dagster.adapter import DagsterRuntime

    monkeypatch.setattr(
        "phlo_dagster.adapter.configured_project_id",
        lambda: configured,
    )
    runtime_tags = {**tags, "phlo/attempt": "1"}
    runtime = DagsterRuntime(
        context=SimpleNamespace(
            tags=runtime_tags,
            run=SimpleNamespace(run_id="run-project", tags=runtime_tags),
            has_partition_key=False,
            log=get_logger("test_project_identity"),
            resources=SimpleNamespace(),
        )
    )

    routing = runtime.routing

    assert routing.project_id == expected_project
    assert routing.project_error == expected_error


@pytest.mark.parametrize(
    ("tags", "configured", "expected_error"),
    [
        ({"phlo/project_id": "tag"}, "configured", "project_conflict"),
        ({}, None, "project_missing"),
    ],
)
def test_dlt_emits_explicit_project_correlation_gap(monkeypatch, tags, configured, expected_error):
    """DLT keeps the run visible while marking missing or conflicting project identity."""
    from phlo_dagster.adapter import DagsterRuntime

    monkeypatch.setattr(
        "phlo_dagster.adapter.configured_project_id",
        lambda: configured,
    )
    runtime_tags = {**tags, "phlo/attempt": "1"}
    runtime = DagsterRuntime(
        context=SimpleNamespace(
            tags=runtime_tags,
            run=SimpleNamespace(run_id="run-gap", tags=runtime_tags),
            has_partition_key=False,
            log=get_logger("test_dlt_project_gap"),
            resources=SimpleNamespace(),
        )
    )
    captured: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "phlo_dlt.executor.emit_observation",
        lambda **kwargs: captured.append(kwargs),
    )
    ingester = DltIngester(
        context=runtime,
        logger=get_logger("test_dlt_project_gap"),
        table_config=TableConfig(
            table_name="entries",
            table_schema=None,
            validation_schema=None,
            unique_key="name",
            group_name="raw",
        ),
        table_store_resource=SimpleNamespace(),
        dlt_source_func=lambda partition_date: None,
        validate=False,
    )

    result = ingester.run_ingestion(partition_key="2026-03-05")

    assert result.status == "no_data"
    assert captured[0]["project_id"] is None
    assert captured[0]["correlation_error"] == expected_error


@pytest.mark.parametrize("raw_attempt", ["0", "garbage"])
def test_blessed_decorator_does_not_alias_invalid_attempt_to_one(raw_attempt: str, monkeypatch):
    """Malformed retry tags produce a gap and no attempt-one evidence."""

    class _Schema:
        __annotations__ = {"id": int}

    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (SimpleNamespace(), "test-store"),
    )

    @phlo_ingestion(
        table_name="events",
        unique_key="id",
        group="raw",
        validation_schema=_Schema,
        validate=False,
        add_metadata_columns=False,
    )
    def events(partition_date: str):
        return None

    from phlo.hooks import get_hook_bus
    from phlo_dagster.adapter import DagsterRuntime

    tags = {"phlo/project_id": "project-invalid", "phlo/attempt": raw_attempt}
    runtime = DagsterRuntime(
        context=SimpleNamespace(
            tags=tags,
            run=SimpleNamespace(run_id="run-invalid", tags=tags),
            has_partition_key=True,
            partition_key="2026-07-14",
            log=get_logger("test_invalid_decorator"),
            resources=SimpleNamespace(),
        )
    )
    store = SQLiteRunEvidenceStore(":memory:")
    global_bus = get_hook_bus()
    global_bus.clear()
    global_bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    try:
        list(get_ingestion_assets()[0].run.fn(runtime))
    finally:
        global_bus.clear()

    assert store.get_run("project-invalid", "run-invalid") is None
    assert store.list_resources("project-invalid", "run-invalid", attempt=1) == []


def test_dlt_ingestion_asset_has_provider_neutral_metadata() -> None:
    """DLT assets should expose provider-neutral metadata for core surfaces."""

    class _Schema:
        __annotations__ = {"id": int}

    @phlo_ingestion(
        table_name="events",
        unique_key="id",
        group="raw",
        validation_schema=_Schema,
    )
    def events(partition_date: str):
        return []

    asset = get_ingestion_assets()[0]

    assert asset.tags["provider"] == "dlt"
    assert asset.tags["asset_type"] == "ingestion"
    # A validated table is evidence for dlt and for its Pandera contract.
    assert asset.tags["phlo/evidence.dlt"] == "declared"
    assert asset.tags["phlo/evidence.pandera"] == "declared"
    assert asset.metadata["provider"] == "dlt"
    assert asset.metadata["asset_type"] == "ingestion"
    assert asset.metadata["table_name"] == "events"
    assert asset.metadata["primary_key"] == ["id"]
    assert asset.metadata["quality_provider"] == "pandera"


def test_dlt_quality_provider_metadata_is_none_when_validation_disabled() -> None:
    """DLT asset metadata should only name Pandera when validation is active."""

    class _Schema:
        __annotations__ = {"id": int}

    @phlo_ingestion(
        table_name="events",
        unique_key="id",
        group="raw",
        validation_schema=_Schema,
        validate=False,
    )
    def events(partition_date: str):
        return []

    asset = get_ingestion_assets()[0]

    assert asset.metadata["schema_ref"] == "_Schema"
    assert asset.metadata["quality_provider"] is None


def get_asset_spec(asset_key: str) -> Any:
    """Helper to get AssetSpec by key."""
    for spec in get_ingestion_assets():
        if spec.key == asset_key:
            return spec
    raise AssertionError(f"AssetSpec {asset_key} not found")


def test_get_branch_from_context_prefers_canonical_ref() -> None:
    """Canonical runtime routing should drive ref selection."""

    class RuntimeStub:
        run_id = "run-1"
        partition_key = "2025-01-01"
        tags = {"branch": "legacy-branch", "phlo/ref": "canonical-ref"}
        resources = {}

        @property
        def logger(self) -> Any:
            return object()

        def get_resource(self, name: str) -> Any:
            raise KeyError(name)

    assert get_branch_from_context(RuntimeStub()) == "canonical-ref"


def test_get_branch_from_context_defaults_to_main() -> None:
    """Missing routing metadata should fall back to main."""

    class RuntimeStub:
        run_id = None
        partition_key = None
        tags: dict[str, str] = {}
        resources: dict[str, Any] = {}

        @property
        def logger(self) -> Any:
            return object()

        def get_resource(self, name: str) -> Any:
            raise KeyError(name)

    assert get_branch_from_context(RuntimeStub()) == "main"


def test_get_write_branch_from_context_prefers_wap_branch_for_strict_runs() -> None:
    """Strict validation should use the isolated WAP branch when present."""

    class RuntimeStub:
        run_id = "run-1"
        partition_key = "2025-01-01"
        tags = {
            "phlo/ref": "main",
            "phlo/wap_branch": "pipeline-run-run-1",
        }
        resources = {}

        @property
        def logger(self) -> Any:
            return object()

        def get_resource(self, name: str) -> Any:
            raise KeyError(name)

    assert (
        get_write_branch_from_context(RuntimeStub(), strict_validation=True) == "pipeline-run-run-1"
    )


def test_get_write_branch_from_context_uses_target_branch_without_wap() -> None:
    """Without WAP routing, writes should fall back to the target branch."""

    class RuntimeStub:
        run_id = "run-1"
        partition_key = "2025-01-01"
        tags = {"phlo/ref": "feature/orders"}
        resources = {}

        @property
        def logger(self) -> Any:
            return object()

        def get_resource(self, name: str) -> Any:
            raise KeyError(name)

    assert get_write_branch_from_context(RuntimeStub(), strict_validation=True) == "feature/orders"


def test_get_write_branch_from_context_ignores_blank_wap_like_dbt() -> None:
    """A blank WAP tag should fall through to the same canonical ref used by dbt."""

    class RuntimeStub:
        run_id = "run-1"
        partition_key = "2025-01-01"
        tags = {"phlo/wap_branch": "  ", "phlo/ref": "feature_orders"}
        resources = {}

        @property
        def logger(self) -> Any:
            return object()

        def get_resource(self, name: str) -> Any:
            raise KeyError(name)

    assert get_write_branch_from_context(RuntimeStub(), strict_validation=True) == "feature_orders"


class TestSchemaAutoGeneration:
    """Test schema parameter handling."""

    def test_validation_schema_only_registers_asset(self):
        """Test asset registration succeeds with validation_schema and no explicit table_schema."""

        class TestPanderaSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str = Field(nullable=False)
            value: int

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestPanderaSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Verify asset was created
        assert test_asset is not None
        spec = get_asset_spec("dlt_test_table")
        assert spec.key == "dlt_test_table"

    def test_explicit_table_schema_used(self):
        """Test explicit table-store schema is used when provided."""

        class TestPanderaSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        explicit_schema = Schema(
            NestedField(field_id=1, name="custom_field", field_type=StringType(), required=True)
        )

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestPanderaSchema,
            table_schema=explicit_schema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        table_schema = test_asset._phlo_table_config.table_schema
        assert isinstance(table_schema, pa.Schema)
        assert table_schema.names == ["custom_field", *LOAD_COLUMNS]
        assert not table_schema.field("custom_field").nullable
        spec = get_asset_spec("dlt_test_table")
        assert spec.key == "dlt_test_table"

    def test_error_when_no_schema_provided(self):
        """Test error raised when neither validation_schema nor table_schema provided."""
        from phlo.exceptions import PhloConfigError

        with pytest.raises(PhloConfigError, match="Missing required schema parameter"):

            @phlo_ingestion(
                table_name="test_table",
                unique_key="id",
                group="test",
            )
            def test_asset(partition_date: str):
                """Placeholder asset function used for decorator registration tests."""
                pass


class TestDecoratorConfiguration:
    """Test decorator parameter configuration."""

    def test_table_name_configuration(self):
        """Test table_name parameter is properly configured."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="custom_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check asset name includes table name
        spec = get_asset_spec("dlt_custom_table")
        assert spec.key == "dlt_custom_table"

    def test_unique_key_configuration(self):
        """Test unique_key parameter is stored."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            custom_id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="custom_id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        assert get_asset_spec("dlt_test_table").metadata["primary_key"] == ["custom_id"]

    def test_group_name_configuration(self):
        """Test group_name parameter is applied to asset."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="custom_group",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check asset has correct group
        spec = get_asset_spec("dlt_test_table")
        assert spec.group == "custom_group"

    def test_contract_metadata_configuration(self):
        """Test owner/consumers/sla metadata is attached to ingestion asset."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="custom_group",
            owner="platform-team",
            consumers=["analytics", Consumer("ml-pipeline", contact="#ml")],
            sla=SLA(freshness_hours=6, quality_threshold=0.99),
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""

            pass

        spec = get_asset_spec("dlt_test_table")
        assert spec.metadata["owner"] == "platform-team"
        assert spec.metadata["consumers"] == [
            {"name": "analytics", "contact": None, "usage": None},
            {"name": "ml-pipeline", "contact": "#ml", "usage": None},
        ]
        assert spec.metadata["sla"] == {
            "freshness_hours": 6,
            "quality_threshold": 0.99,
            "max_failures": None,
            "notify": None,
        }


class TestAutomationConfiguration:
    """Test automation condition and scheduling configuration."""

    def test_cron_schedule_applied(self):
        """Test cron schedule is applied when provided."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            cron="0 */1 * * *",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check automation condition is set
        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.cron == "0 */1 * * *"

    def test_no_cron_means_no_automation(self):
        """Test no automation condition when cron not provided."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check no automation condition
        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.cron is None


class TestFreshnessConfiguration:
    """Test freshness policy configuration."""

    def test_freshness_policy_applied(self):
        """Test freshness policy is created from hours tuple."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            freshness_hours=(1, 24),
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check freshness policy is set
        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.freshness_hours == (1, 24)

    def test_no_freshness_when_not_provided(self):
        """Test no freshness policy when freshness_hours not provided."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check no freshness policy
        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.freshness_hours is None


class TestRetryConfiguration:
    """Test retry policy configuration."""

    def test_default_retry_policy(self):
        """Test default retry policy configuration."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check retry policy exists
        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.max_retries == 3  # Default

    def test_custom_retry_configuration(self):
        """Test custom max_retries and retry_delay configuration."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            max_retries=5,
            retry_delay_seconds=60,
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check retry policy exists
        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.max_retries == 5
        assert spec.run.retry_delay_seconds == 60


class TestAssetRegistration:
    """Test asset registration and discovery."""

    def test_decorated_asset_registered(self):
        """Test decorated asset is added to _INGESTION_ASSETS."""

        # Clear registry before test
        initial_count = len(get_ingestion_assets())

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="registration_test",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check asset was registered
        assets = get_ingestion_assets()
        assert len(assets) == initial_count + 1
        assert any(spec.key == "dlt_registration_test" for spec in assets)

    def test_get_ingestion_assets_returns_copy(self):
        """Test get_ingestion_assets() returns a copy of registered assets."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="copy_test",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        assets = get_ingestion_assets()

        # Should return a list
        assert isinstance(assets, list)

        # Modifying returned list should not affect internal registry
        original_length = len(assets)
        assets.append(assets[0])
        assert len(get_ingestion_assets()) == original_length


class TestAssetAttributes:
    """Test Dagster asset attributes."""

    def test_asset_name_format(self):
        """Test asset name follows dlt_{table_name} format."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="github_events",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check asset name
        spec = get_asset_spec("dlt_github_events")
        assert spec.key == "dlt_github_events"

    def test_asset_has_description(self):
        """Test asset preserves function docstring as description."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Custom docstring for this asset."""
            pass

        # Check description
        spec = get_asset_spec("dlt_test_table")
        assert "Custom docstring" in spec.description

    def test_asset_compute_kind(self):
        """Test asset has correct compute kind."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        spec = get_asset_spec("dlt_test_table")
        assert "dlt" in spec.kinds
        assert "table_store" in spec.kinds

    def test_asset_has_partitions_def(self):
        """Test asset has partitions_def configured."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Check partitions def
        spec = get_asset_spec("dlt_test_table")
        assert spec.partitions is not None
        assert spec.partitions.kind == "daily"

    def test_asset_can_override_capability_selection(self):
        """Test asset stores explicit capability overrides."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            capabilities={"table_store": "delta"},
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        spec = get_asset_spec("dlt_test_table")
        assert spec.capability_overrides == {"table_store": "delta"}
        assert spec.resources == set()


class TestComplexSchemas:
    """Test decorator with complex real-world schemas."""

    def test_github_events_like_schema(self):
        """Test decorator with GitHub events-like schema."""

        class GitHubEvents(DataFrameModel):
            """Pandera schema representing GitHub events test data."""

            id: str = Field(nullable=False, unique=True, description="Event ID")
            type: str = Field(nullable=False)
            actor: str = Field(nullable=False)
            repo: str = Field(nullable=False)
            created_at: datetime = Field(nullable=False)
            public: bool = Field(nullable=False)

        @phlo_ingestion(
            table_name="github_user_events",
            unique_key="id",
            validation_schema=GitHubEvents,
            group="github",
            cron="0 */1 * * *",
            freshness_hours=(1, 24),
        )
        def github_events(partition_date: str):
            """Ingest GitHub user events."""
            pass

        # Check asset configured correctly
        spec = get_asset_spec("dlt_github_user_events")
        assert spec.key == "dlt_github_user_events"
        assert spec.group == "github"
        assert spec.run is not None
        assert spec.run.cron == "0 */1 * * *"
        assert spec.run.freshness_hours == (1, 24)

    def test_glucose_entries_like_schema(self):
        """Test decorator with Nightscout glucose-like schema."""

        class GlucoseEntries(DataFrameModel):
            """Pandera schema representing glucose entries test data."""

            _id: str = Field(nullable=False, unique=True)
            sgv: int = Field(ge=1, le=1000, nullable=False)
            date: int = Field(nullable=False)
            date_string: datetime = Field(nullable=False)
            direction: str | None = Field(nullable=True)

        @phlo_ingestion(
            table_name="glucose_entries",
            unique_key="_id",
            validation_schema=GlucoseEntries,
            group="nightscout",
            cron="0 */1 * * *",
            freshness_hours=(1, 24),
            max_runtime_seconds=600,
        )
        def glucose_entries(partition_date: str):
            """Ingest Nightscout glucose entries."""
            pass

        # Check asset configured correctly
        spec = get_asset_spec("dlt_glucose_entries")
        assert spec.key == "dlt_glucose_entries"
        assert spec.group == "nightscout"
        assert spec.run is not None
        assert spec.run.max_runtime_seconds == 600


class TestEdgeCases:
    """Test edge cases and error conditions."""

    def test_partition_spec_optional(self):
        """Test partition_spec is optional."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            partition_spec=None,
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Should create asset successfully
        assert test_asset is not None

    def test_validate_flag_optional(self):
        """Test validate flag is optional."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            validate=False,
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        # Should create asset successfully
        assert test_asset is not None

    def test_max_runtime_configuration(self):
        """Test max_runtime_seconds is applied to op_tags."""

        class TestSchema(DataFrameModel):
            """Pandera schema used for this test case."""

            id: str

        @phlo_ingestion(
            table_name="test_table",
            unique_key="id",
            validation_schema=TestSchema,
            group="test",
            max_runtime_seconds=900,
        )
        def test_asset(partition_date: str):
            """Placeholder asset function used for decorator registration tests."""
            pass

        spec = get_asset_spec("dlt_test_table")
        assert spec.run is not None
        assert spec.run.max_runtime_seconds == 900


def test_decorator_applies_asset_key_and_description() -> None:
    """An explicit asset_key and the docstring reach the registered spec."""

    class TestSchema(DataFrameModel):
        """Pandera schema used for this test case."""

        id: str

    @phlo_ingestion(
        table_name="test_table",
        unique_key="id",
        validation_schema=TestSchema,
        group="test",
        asset_key="custom.orders",
    )
    def test_asset(partition_date: str):
        """Curated orders for the warehouse."""
        pass

    spec = get_asset_spec("custom.orders")
    assert spec.key == "custom.orders"
    assert spec.description == "Curated orders for the warehouse."


ORDERS_SCHEMA = pa.schema(
    [pa.field("order_id", pa.string(), nullable=False), ("amount", pa.float64())]
)


def _declared_schema(**options: Any) -> pa.Schema:
    @phlo_ingestion(table_name="orders", unique_key="order_id", group="raw", **options)
    def orders(partition_date: str):
        return []

    return orders._phlo_table_config.table_schema


def test_explicit_table_schema_gets_the_load_columns() -> None:
    schema = _declared_schema(table_schema=ORDERS_SCHEMA)

    assert schema.names == ["order_id", "amount", *LOAD_COLUMNS]
    assert schema.field("_phlo_ingested_at").type == pa.timestamp("us", tz="UTC")
    assert not any(schema.field(name).nullable for name in LOAD_COLUMNS)


def test_explicit_table_schema_keeps_load_columns_it_declares() -> None:
    declared = ORDERS_SCHEMA.append(pa.field("_dlt_id", pa.string(), nullable=True))

    schema = _declared_schema(table_schema=declared)

    assert schema.names.count("_dlt_id") == 1
    assert schema.field("_dlt_id").nullable


def test_explicit_table_schema_without_phlo_metadata_gets_only_dlt_columns() -> None:
    schema = _declared_schema(table_schema=ORDERS_SCHEMA, add_metadata_columns=False)

    assert schema.names == ["order_id", "amount", "_dlt_load_id", "_dlt_id"]


def test_drop_extra_keeps_the_declared_schema_as_written() -> None:
    assert _declared_schema(table_schema=ORDERS_SCHEMA, schema_policy="drop_extra") is ORDERS_SCHEMA


def _run_empty_load(monkeypatch, **options: Any) -> tuple[list[Any], list[bool]]:
    """Run a decorated ingestion whose source returns no rows; return results and allow_empty."""
    seen_allow_empty: list[bool] = []

    def extract(**kwargs: Any) -> DltStagingResult:
        seen_allow_empty.append(kwargs["allow_empty"])
        if not kwargs["allow_empty"]:
            raise RuntimeError("DLT pipeline completed without producing parquet files")
        return DltStagingResult([], 0.01, None)

    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda _runtime: (SimpleNamespace(), "unused-store"),
    )
    monkeypatch.setattr("phlo_dlt.executor.extract_to_parquet", extract)

    @phlo_ingestion(
        table_name="orders",
        unique_key="order_id",
        group="raw",
        table_schema=ORDERS_SCHEMA,
        **options,
    )
    def orders(partition_date: str):
        return iter(())

    runtime = SimpleNamespace(
        partition_key="2026-12-13" if options.get("partitioned", True) else None,
        run_id="empty-day",
        tags={},
        resources={},
        logger=get_logger("test_empty_partition"),
    )
    results: list[Any] = []
    try:
        for result in get_ingestion_assets()[0].run.fn(runtime):
            results.append(result)
    except RuntimeError as exc:
        results.append(exc)
    return results, seen_allow_empty


def test_partitioned_ingestion_with_no_rows_is_an_empty_load(monkeypatch) -> None:
    results, allow_empty = _run_empty_load(monkeypatch)

    assert allow_empty == [True]
    assert len(results) == 1
    assert results[0].status == "no_data"
    assert results[0].metadata["rows_loaded"] == 0
    assert results[0].metadata["partition_date"] == "2026-12-13"


def test_partitioned_ingestion_can_require_rows(monkeypatch) -> None:
    results, allow_empty = _run_empty_load(monkeypatch, allow_empty=False)

    assert allow_empty == [False]
    assert isinstance(results[-1], RuntimeError)


def test_unpartitioned_ingestion_with_no_rows_still_fails_by_default(monkeypatch) -> None:
    results, allow_empty = _run_empty_load(monkeypatch, partitioned=False)

    assert allow_empty == [False]
    assert isinstance(results[-1], RuntimeError)


def test_unpartitioned_ingestion_can_accept_no_rows(monkeypatch) -> None:
    results, allow_empty = _run_empty_load(monkeypatch, partitioned=False, allow_empty=True)

    assert allow_empty == [True]
    assert results[-1].status == "no_data"


@pytest.mark.parametrize("strict", [True, False])
def test_a_row_count_check_can_fail_an_empty_load(monkeypatch, strict) -> None:
    def has_rows(frame):
        assert list(frame.columns) == ["order_id", "amount", *LOAD_COLUMNS]
        return None if len(frame) else "no orders for the day"

    results, _ = _run_empty_load(monkeypatch, quality_checks=[has_rows], strict_validation=strict)

    check = results[0]
    assert isinstance(check, CheckResult)
    assert check.check_name == "quality_has_rows"
    assert not check.passed
    assert check.metadata["violation"] == "no orders for the day"
    if strict:
        assert isinstance(results[-1], RuntimeError)
        assert "Domain quality check failed" in str(results[-1])
    else:
        assert results[-1].status == "no_data"
