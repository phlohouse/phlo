"""A DAG run's result becomes one ``pipeline.run`` event."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from phlo_airflow import run_end


def test_run_result_is_emitted_with_its_window(monkeypatch):
    emitted = []
    monkeypatch.setattr(run_end.telemetry, "emit", lambda name, **kw: emitted.append((name, kw)))
    monkeypatch.setattr(run_end.telemetry, "flush", lambda: None)
    started = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    ended = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
    context = {
        "dag": SimpleNamespace(dag_id="phlo_orders"),
        "dag_run": SimpleNamespace(
            run_id="manual__1", conf={"partition": "2026-01-01"}, start_date=started, end_date=ended
        ),
    }
    run_end.run_failed(context)
    name, fields = emitted[0]
    assert name == "pipeline.run"
    assert fields["outcome"] == "failure"
    assert fields["correlation"] == {
        "run_id": "phlo_orders~manual__1",
        "job_id": "phlo_orders",
        "job_name": "phlo_orders",
        "partition_key": "2026-01-01",
    }
    assert fields["duration_ms"] == 60000.0


def test_a_broken_context_never_raises(monkeypatch):
    monkeypatch.setattr(run_end.telemetry, "emit", lambda *a, **k: 1 / 0)
    run_end.run_succeeded({"run_id": "x"})
    run_end.run_succeeded({})
