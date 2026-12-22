"""What the Airflow adapter declares for the Observatory: read model, events, ref tags."""

from __future__ import annotations

import pytest
from phlo.orchestrators.read_model_support import event_run_row

from phlo_airflow.adapter import AirflowOrchestratorAdapter
from phlo_airflow.event_source import AirflowEventSourceProvider
from phlo_airflow.read_model import AirflowReadModel


def test_the_adapter_declares_its_read_model_and_ref_tag_services():
    adapter = AirflowOrchestratorAdapter()
    [spec] = adapter.get_orchestrator_read_models()
    assert spec.name == "airflow"
    assert isinstance(spec.provider, AirflowReadModel)
    assert adapter.code_location() == "airflow"
    assert adapter.run_ref_tag_services() == frozenset({"airflow", "airflow-scheduler"})


@pytest.mark.parametrize(("active", "declared"), [("airflow", 1), ("dagster", 0)])
def test_event_source_only_while_airflow_runs_the_project(monkeypatch, active, declared):
    import phlo.orchestrators.selection as selection

    monkeypatch.setattr(selection, "active_orchestrator_name", lambda name=None: active)
    assert len(AirflowEventSourceProvider().get_event_sources()) == declared


def test_run_rows_use_the_shared_shape():
    from datetime import UTC, datetime

    from phlo.capabilities.orchestrator_reads import OrchestratorRun

    row = event_run_row(
        OrchestratorRun(
            run_id="phlo_orders~r1",
            job_id="phlo_orders",
            status="SUCCESS",
            created_at=datetime(2026, 12, 17, tzinfo=UTC),
            location="airflow",
            tags={"phlo/ref": "main"},
        )
    )
    assert row == {
        "runId": "phlo_orders~r1",
        "launchRunId": None,
        "status": "SUCCESS",
        "tags": [{"key": "phlo/ref", "value": "main"}],
        "repositoryOrigin": {"repositoryLocationName": "airflow"},
    }
