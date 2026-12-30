"""Ended runs, steps and stages reach the hook bus, where exporters read them."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo import telemetry
from phlo.hooks import WorkEvent, get_hook_bus
from phlo.plugins.hooks import HookFilter, HookRegistration

if TYPE_CHECKING:
    from collections.abc import Iterator

pytest.importorskip("observe_core", reason="SDK not installed")


@pytest.fixture
def ended(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[WorkEvent]]:
    monkeypatch.setenv("PHLO_OBSERVE_ENABLED", "true")
    telemetry.reset_for_tests()
    events: list[WorkEvent] = []
    get_hook_bus().register(
        HookRegistration(
            hook_name="ended",
            handler=events.append,
            filters=HookFilter(event_types={"work.end"}),
        ),
        plugin_name="test",
    )
    assert telemetry.configure(drains=[])
    yield events
    telemetry.reset_for_tests()
    get_hook_bus().clear()


def _step(name: str = "dlt_orders"):
    return telemetry.orchestrator_step("test", name=name, step=name)


def test_a_step_says_what_it_belongs_to_and_what_it_wrote(ended: list[WorkEvent]) -> None:
    scope = telemetry.orchestrator_run_scope(
        "test", run_id="run-1", job_name="nightly", partition_key="2025-03-03"
    )
    with scope, _step():
        with telemetry.stage("write"):
            pass
        for asset, rows in (("orders", 20), ("payments", 4)):
            with telemetry.orchestrator_materialization(
                "test", run_id="run-1", asset_key=asset, rows=rows
            ):
                pass
    telemetry.flush()

    stage, step = ended
    assert (stage.kind, stage.name, step.kind, step.name) == (
        "stage",
        "write",
        "step",
        "dlt_orders",
    )
    assert stage.parent_span_id == step.correlation.span_id
    assert step.parent_span_id is None
    assert step.correlation.run_id == "run-1" and step.correlation.partition_key == "2025-03-03"
    assert step.attributes["rows"] == 24
    assert step.started_at <= stage.started_at <= stage.timestamp <= step.timestamp


def test_a_failed_step_says_why(ended: list[WorkEvent]) -> None:
    scope = telemetry.orchestrator_run_scope("test", run_id="run-1", job_name="nightly")
    with pytest.raises(FileNotFoundError), scope, _step():
        raise FileNotFoundError("payments.csv is not there")
    telemetry.flush()

    (step,) = ended
    assert step.outcome == "failure"
    assert "payments.csv is not there" in (step.error or "")


def test_a_run_has_the_name_of_its_job(ended: list[WorkEvent]) -> None:
    telemetry.emit(
        "pipeline.run",
        category="pipeline",
        outcome="cancelled",
        correlation={"run_id": "run-1", "job_name": "nightly"},
    )
    telemetry.emit("application.log", attributes={"message": "not work"})
    telemetry.flush()

    (run,) = ended
    assert (run.kind, run.name, run.outcome) == ("run", "nightly", "cancelled")


def test_an_exporter_follows_runs_without_a_run_journal(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PHLO_OBSERVE_ENABLED", "OBSERVE_DRAINS", "OBSERVE_HTTP_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PHLO_RUN_JOURNAL", "false")
    monkeypatch.setenv("PHLO_OBSERVE_PRETTY", "false")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    telemetry.reset_for_tests()
    try:
        telemetry.configure()
        assert not telemetry.enabled()

        # A command learns the address of the store only after its first log lines.
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:14317")
        telemetry.configure_run_journal()
        assert telemetry.enabled()

        # Whoever switched it off keeps it off.
        monkeypatch.setenv("PHLO_OBSERVE_ENABLED", "false")
        telemetry.reset_for_tests()
        telemetry.configure_run_journal()
        assert not telemetry.enabled()
    finally:
        telemetry.reset_for_tests()
