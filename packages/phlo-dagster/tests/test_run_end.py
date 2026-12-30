"""A run's result is noted in the run journal as soon as its executor is done."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

import dagster as dg
import pytest
from dagster._core.definitions.reconstruct import ReconstructableJob

from phlo_dagster import run_end

if TYPE_CHECKING:
    from pathlib import Path

# Read by the op, also in the multiprocess executor's step subprocesses.
_FAILS = "PHLO_TEST_RUN_END_FAILS"


@dg.op
def first() -> int:
    return 1


@dg.op
def second(value: int) -> int:
    if os.environ.get(_FAILS):
        raise RuntimeError("broken")
    return value


@dg.job(executor_def=run_end.noting_run_end(dg.in_process_executor))
def in_process_job() -> None:
    second(first())


@dg.job(
    executor_def=run_end.noting_run_end(dg.multiprocess_executor).configured({"max_concurrent": 2})
)
def multiprocess_job() -> None:
    second(first())


def _noted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Send journal notes to a file the step subprocesses cannot touch."""
    out = tmp_path / "noted.jsonl"

    def write(records: list[dict[str, Any]]) -> None:
        with out.open("a") as handle:
            for record in records:
                handle.write(json.dumps(record) + "\n")

    monkeypatch.setattr(run_end.telemetry, "write_to_journal", write)
    return out


def _records(out: Path) -> list[dict[str, Any]]:
    if not out.exists():
        return []
    return [json.loads(line) for line in out.read_text().splitlines()]


@pytest.fixture
def failing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_FAILS, "1")


@pytest.mark.parametrize("job", [in_process_job, multiprocess_job])
def test_a_finished_run_notes_its_success(monkeypatch, tmp_path, job) -> None:
    out = _noted(monkeypatch, tmp_path)
    with dg.instance_for_test() as instance:
        result = dg.execute_job(_reconstructable(job.name), instance=instance)

    assert result.success
    [record] = _records(out)
    assert record["event"] == "pipeline.run"
    assert record["outcome"] == "success"
    assert record["correlation"] == {"run_id": result.run_id, "job_id": job.name}
    assert record["attributes"]["noted_by"] == "executor"
    assert record["started_at"] <= record["ended_at"]


@pytest.mark.usefixtures("failing")
@pytest.mark.parametrize("job", [in_process_job, multiprocess_job])
def test_a_failed_step_notes_a_failed_run(monkeypatch, tmp_path, job) -> None:
    out = _noted(monkeypatch, tmp_path)
    with dg.instance_for_test() as instance:
        result = dg.execute_job(_reconstructable(job.name), instance=instance, raise_on_error=False)

    assert not result.success
    [record] = _records(out)
    assert record["outcome"] == "failure"
    assert record["severity"] == "error"


def test_wrapping_keeps_the_executor_names() -> None:
    assert in_process_job.executor_def.name == "in_process"
    assert multiprocess_job.executor_def.name == "multiprocess"


def test_noting_never_fails_a_run(monkeypatch) -> None:
    def broken(_records: list[dict[str, Any]]) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(run_end.telemetry, "write_to_journal", broken)
    with dg.instance_for_test() as instance:
        result = dg.execute_job(_reconstructable("in_process_job"), instance=instance)
    assert result.success


def _in_process() -> dg.JobDefinition:
    return in_process_job


def _multiprocess() -> dg.JobDefinition:
    return multiprocess_job


def _reconstructable(name: str) -> ReconstructableJob:
    """The job loaded by file path, so step subprocesses find it from any directory."""
    function = {"in_process_job": "_in_process", "multiprocess_job": "_multiprocess"}[name]
    return ReconstructableJob.for_file(__file__, function)


def test_the_runs_own_events_reach_the_journal_before_its_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A short run's steps are delivered before its result, not left to the exit flush."""
    calls: list[str] = []
    monkeypatch.setattr(run_end.telemetry, "flush", lambda *_args: calls.append("flush"))
    monkeypatch.setattr(
        run_end.telemetry, "write_to_journal", lambda records: calls.append(records[0]["event"])
    )

    run_end.note_run_end("run-1", failed=True, started=run_end.datetime.now(run_end.UTC))

    assert calls == ["flush", run_end.RUN_EVENT]


class _InterruptedExecutor:
    """An executor whose run was cancelled: it reports the interrupt and returns."""

    retries = None
    step_dependency_config = None

    def __init__(self, events: list[Any]) -> None:
        self.events = events

    def execute(self, plan_context: Any, execution_plan: Any) -> Any:
        yield from self.events


def _engine_interrupt() -> Any:
    from dagster._core.events import DagsterEvent, DagsterEventType, EngineEventData

    return DagsterEvent(
        event_type_value=DagsterEventType.ENGINE_EVENT.value,
        job_name="job",
        event_specific_data=EngineEventData.interrupted(["step"]),
    )


def test_a_cancelled_run_is_left_to_the_sensor(monkeypatch) -> None:
    noted: list[bool] = []
    monkeypatch.setattr(run_end, "_note", lambda *_a, failed, started: noted.append(failed))
    executor = run_end.RunEndNotingExecutor(_InterruptedExecutor([_engine_interrupt()]))

    list(executor.execute(None, None))

    # Noting it would record a failure (or a success) for a cancelled run.
    assert noted == []


def test_a_run_that_ends_normally_is_noted(monkeypatch) -> None:
    noted: list[bool] = []
    monkeypatch.setattr(run_end, "_note", lambda *_a, failed, started: noted.append(failed))
    executor = run_end.RunEndNotingExecutor(_InterruptedExecutor([]))

    list(executor.execute(None, None))

    assert noted == [False]
