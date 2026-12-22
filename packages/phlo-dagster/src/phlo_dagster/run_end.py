"""Note a run's result in the run journal the moment its executor finishes.

Dagster tells the outside world that a run is over through run-status
sensors, which the daemon evaluates on a timer, so the ``pipeline.run``
event they write lands up to half a minute after the last step. Until then
``phlo logs`` could only guess that a run whose steps had all reported might
still have more to do, and showed it as running.

The executor is the one place every run passes through, in-process or not,
launched by ``phlo materialize``, a schedule or the UI: wrapping it lets the
run's own process write the result to the local journal as soon as the last
step has reported. The note is journal-only; the observer still gets its
``pipeline.run`` from the sensor, so nothing is counted twice there.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import dagster as dg
from dagster._core.definitions.executor_definition import ExecutorDefinition
from dagster._core.events import DagsterEventType
from dagster._core.executor.base import Executor
from phlo import telemetry
from phlo.runs.journal import PRIVATE_RUN_EVENT

RUN_EVENT = "pipeline.run"
# How long the run's last events may take to reach the journal before its result.
JOURNAL_FLUSH_SECONDS = 5.0
_PARTITION_TAG = "dagster/partition"


def _stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def note_private_run(run_id: str) -> None:
    """Mark the run in the run journal as built on a private copy (never raises)."""
    telemetry.write_to_journal(
        [
            {
                "schema_version": "2.0",
                "event_id": uuid.uuid4().hex,
                "event": PRIVATE_RUN_EVENT,
                "category": "pipeline",
                "severity": "info",
                "observed_at": _stamp(datetime.now(UTC)),
                "correlation": {"run_id": run_id},
                "producer": "dagster",
            }
        ]
    )


def note_run_end(
    run_id: str,
    *,
    failed: bool,
    started: datetime,
    job: str | None = None,
    partition: str | None = None,
) -> None:
    """Write the run's result to the run journal (never raises).

    The run's own events (its steps, their logs) are handed to the journal
    first. They are delivered in batches on a background thread, so without
    this a short run's steps could still be queued when its result is written,
    and were lost whenever the process ended before its exit flush finished:
    the run then read as having recorded no steps.
    """
    telemetry.flush(JOURNAL_FLUSH_SECONDS)
    ended = datetime.now(UTC)
    correlation = {
        key: value
        for key, value in {"run_id": run_id, "job_id": job, "partition_key": partition}.items()
        if value
    }
    telemetry.write_to_journal(
        [
            {
                "schema_version": "2.0",
                "event_id": uuid.uuid4().hex,
                "event": RUN_EVENT,
                "category": "pipeline",
                "outcome": "failure" if failed else "success",
                "severity": "error" if failed else "info",
                "observed_at": _stamp(ended),
                "started_at": _stamp(started),
                "ended_at": _stamp(ended),
                "duration_ms": (ended - started).total_seconds() * 1000.0,
                "correlation": correlation,
                "attributes": {
                    "dagster_status": "FAILURE" if failed else "SUCCESS",
                    "noted_by": "executor",
                },
                "producer": "dagster",
            }
        ]
    )


class RunEndNotingExecutor(Executor):
    """An executor that runs another and notes the run's result when it is done."""

    def __init__(self, inner: Executor) -> None:
        self._inner = inner

    @property
    def retries(self) -> Any:
        return self._inner.retries

    @property
    def step_dependency_config(self) -> Any:
        return self._inner.step_dependency_config

    def execute(self, plan_context: Any, execution_plan: Any) -> Iterator[Any]:
        started = datetime.now(UTC)
        failed = interrupted = False
        try:
            for event in self._inner.execute(plan_context, execution_plan):
                if _is_interrupt(event):
                    interrupted = True
                elif getattr(event, "event_type", None) == DagsterEventType.STEP_FAILURE:
                    failed = True
                yield event
        except Exception:
            _note(plan_context, failed=True, started=started)
            raise
        # A run stopped part way (KeyboardInterrupt, a closed generator, or an
        # executor that ended its steps because the run was cancelled) is left
        # to the sensor, which knows it was cancelled.
        if not interrupted:
            _note(plan_context, failed=failed, started=started)


def _is_interrupt(event: Any) -> bool:
    """Whether an event says the run was interrupted (cancelled), not that it failed."""
    kind = getattr(event, "event_type", None)
    if kind == DagsterEventType.ENGINE_EVENT:
        data = getattr(event, "event_specific_data", None)
        return "steps_interrupted" in (getattr(data, "metadata", None) or {})
    if kind == DagsterEventType.STEP_FAILURE:
        failure = getattr(event, "step_failure_data", None)
        return getattr(getattr(failure, "error_source", None), "value", None) == "INTERRUPT"
    return False


def _note(plan_context: Any, *, failed: bool, started: datetime) -> None:
    try:
        run = plan_context.dagster_run
        tags = dict(run.tags or {})
        note_run_end(
            run.run_id,
            failed=failed,
            started=started,
            job=run.job_name,
            partition=tags.get(_PARTITION_TAG),
        )
    except Exception:  # noqa: BLE001  # reason: noting the result must never fail the run
        return


def noting_run_end(executor_def: ExecutorDefinition) -> ExecutorDefinition:
    """``executor_def``, writing each run's result to the journal as it ends."""
    creation = executor_def.executor_creation_fn
    if creation is None:
        return executor_def

    def create(init_context: dg.InitExecutorContext) -> Executor:
        return RunEndNotingExecutor(creation(init_context))

    return ExecutorDefinition(
        name=executor_def.name,
        config_schema=executor_def.config_schema.as_field(),
        requirements=executor_def.get_requirements,
        executor_creation_fn=create,
        description=executor_def.description,
    )
