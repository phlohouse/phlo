"""Run evidence keeps its records, times and checksums when it changes store."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from phlo.run_evidence import (
    PipelineRun,
    PostgresRunEvidenceStore,
    RunArtifact,
    RunCatalogChange,
    RunEvent,
    RunLineageEdge,
    RunQualityResult,
    RunResource,
    RunStage,
    SQLiteRunEvidenceStore,
)
from phlo.run_evidence.transfer import copy_run_evidence

STARTED = datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=UTC)
READERS = (
    "list_events",
    "list_stages",
    "list_resources",
    "list_lineage_edges",
    "list_quality_results",
    "list_catalog_changes",
    "list_artifacts",
)


def _records(project_id: str) -> list[tuple[str, object]]:
    ids = {"project_id": project_id, "run_id": "one"}
    return [
        (
            "append_stage",
            RunStage(**ids, stage_id="load", stage_type="ingestion", status="success"),
        ),
        ("append_resource", RunResource(**ids, resource_id="orders", uri="raw.orders")),
        (
            "append_lineage_edge",
            RunLineageEdge(**ids, lineage_edge_id="edge", source="a", target="b"),
        ),
        (
            "append_quality_result",
            RunQualityResult(**ids, quality_result_id="check", check_id="not_null"),
        ),
        (
            "append_catalog_change",
            RunCatalogChange(**ids, catalog_change_id="change", operation="commit"),
        ),
        ("append_artifact", RunArtifact(**ids, artifact_id="log", artifact_kind="log")),
        (
            "append_event",
            RunEvent(
                **ids,
                event_id="done",
                event_type="run.terminal",
                producer="test",
                payload={"status": "success", "rows": 3, "nested": {"é": [1, None, True]}},
                observed_at=STARTED + timedelta(minutes=1),
            ),
        ),
    ]


def _fill(store, project_id: str) -> None:
    store.append_pipeline_run(
        PipelineRun(
            project_id=project_id, run_id="one", partition_key="2026-01-01", started_at=STARTED
        )
    )
    store.append_pipeline_run(PipelineRun(project_id="another", run_id="one"))
    for method, record in _records(project_id):
        getattr(store, method)(record)


def _read(store, project_id: str) -> dict[str, object]:
    found: dict[str, object] = {"run": store.get_run(project_id, "one")}
    for reader in READERS:
        found[reader] = [
            {key: value for key, value in row.items() if key != "id"}
            for row in getattr(store, reader)(project_id, "one")
        ]
    return found


@pytest.fixture
def postgres_dsn() -> str:
    dsn = os.environ.get("PHLO_RUN_EVIDENCE_TEST_POSTGRES_DSN")
    if not dsn:
        # The CI integration job sets it; nothing in a unit run offers PostgreSQL.
        pytest.skip("set PHLO_RUN_EVIDENCE_TEST_POSTGRES_DSN to copy through PostgreSQL")
    return dsn


def _check_copy(source, target, project_id: str) -> None:
    copied = copy_run_evidence(source, target, project_id=project_id)
    assert copied["pipeline_run"] == 1
    assert all(copied[table] == 1 for table in copied if table != "run_reconciliation_decision")
    assert _read(target, project_id) == _read(source, project_id)
    assert target.get_run("another", "one") is None
    # A second copy, and the same record from a replayed hook, change nothing.
    again = copy_run_evidence(source, target, project_id=project_id)
    assert set(again.values()) == {0}
    for method, record in _records(project_id):
        getattr(target, method)(record)
    assert _read(target, project_id) == _read(source, project_id)


def test_evidence_moves_between_sqlite_files(tmp_path) -> None:
    with (
        SQLiteRunEvidenceStore(tmp_path / "old.sqlite") as source,
        SQLiteRunEvidenceStore(tmp_path / "new.sqlite") as target,
    ):
        _fill(source, "shop")
        _check_copy(source, target, "shop")


def test_evidence_moves_to_postgres_and_back(tmp_path, postgres_dsn) -> None:
    project_id = f"shop-{uuid4().hex}"
    with (
        SQLiteRunEvidenceStore(tmp_path / "old.sqlite") as source,
        PostgresRunEvidenceStore(postgres_dsn) as middle,
        SQLiteRunEvidenceStore(tmp_path / "back.sqlite") as back,
    ):
        _fill(source, project_id)
        assert middle.get_run(project_id, "one") is None
        copied = copy_run_evidence(source, middle, project_id=project_id)
        assert copied["pipeline_run"] == 1
        _check_copy(middle, back, project_id)
        assert _read(back, project_id) == _read(source, project_id)
