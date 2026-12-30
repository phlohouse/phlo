"""The process that runs assets on a private copy (see :mod:`phlo_dagster.private_run`).

``python -m phlo_dagster.private_run_child REQUEST RESULT``; both arguments are
JSON files.
"""

from __future__ import annotations

import sys
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger
from phlo.orchestrators.private_runs import answer_request, note_private_run

from phlo_dagster.private_run import ASSET_ERRORS_METADATA

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

logger = get_logger(__name__)


def _name(key: Any) -> str:
    """Return the phlo asset key of a Dagster one, as the adapter split it."""
    return ".".join(key.path)


def _failure_text(event: Any) -> str:
    data = event.step_failure_data
    described = getattr(data.user_failure_data, "description", None)
    error = data.error
    # Dagster puts an error of its own, which gives no reason, around the asset's.
    while getattr(error, "cause", None) and "DagsterExecutionStepExecutionError" in error.message:
        error = error.cause
    return str(described or getattr(error, "message", None) or "the step failed").strip()


def _asset_errors(event: Any) -> dict[str, str]:
    """Each failed asset's own error, from a step that builds several of them."""
    metadata = getattr(event.step_failure_data.user_failure_data, "metadata", None) or {}
    errors = getattr(metadata.get(ASSET_ERRORS_METADATA), "value", None)
    return {str(key): str(error).strip() for key, error in (errors or {}).items()}


def summarize(
    keys: Sequence[str], events: Iterable[Any], step_assets: Mapping[str, Sequence[str]]
) -> list[dict[str, Any]]:
    """Turn a run's Dagster events into one outcome per asset, in ``keys`` order."""
    built: dict[str, float | None] = {}
    failed_checks: dict[str, list[str]] = {}
    failures: dict[str, str] = {}
    errors: dict[str, str] = {}
    durations: dict[str, float] = {}
    for event in events:
        kind = event.event_type_value
        if kind == "ASSET_MATERIALIZATION":
            metadata = event.step_materialization_data.materialization.metadata
            took = metadata.get("transform_duration_ms")
            value = getattr(took, "value", None)
            built[_name(event.asset_key)] = (
                float(value) / 1000 if isinstance(value, (int, float)) else None
            )
        elif kind == "ASSET_CHECK_EVALUATION":
            check = event.asset_check_evaluation_data
            if not check.passed and not check.metadata.get("not_run"):
                failed_checks.setdefault(_name(check.asset_key), []).append(check.check_name)
        elif kind == "STEP_FAILURE":
            failures[event.step_key] = _failure_text(event)
            errors.update(_asset_errors(event))
        elif kind == "STEP_SUCCESS":
            durations[event.step_key] = event.step_success_data.duration_ms / 1000
    outcomes = []
    for key in keys:
        steps = [step for step, assets in step_assets.items() if key in assets]
        alone = next((step for step in steps if len(step_assets[step]) == 1), None)
        error = errors.get(key)
        if error is None and alone in failures:
            error = failures[alone]
        if key in built and error is None:
            status = "success"
        elif error is not None:
            status = "failed"
        else:
            status = "skipped"
        duration = built.get(key)
        outcomes.append(
            {
                "key": key,
                "status": status,
                "duration_seconds": durations.get(alone)
                if duration is None and alone
                else duration,
                "error": error,
                "failed_checks": sorted(failed_checks.get(key, [])),
            }
        )
    return outcomes


def next_scheduled_run(repository: Any, keys: set[Any], now: datetime) -> datetime | None:
    """Return when a running schedule next starts a job with one of ``keys``.

    Read from the project's real Dagster instance, which knows which
    schedules are on. None when nothing is scheduled or it cannot be read.
    """
    from dagster import DagsterInstance, DefaultScheduleStatus
    from dagster._core.scheduler.instigation import InstigatorStatus, InstigatorType
    from dagster._utils.schedules import schedule_execution_time_iterator

    with DagsterInstance.get() as instance:
        states = {
            state.instigator_name: state.status
            for state in instance.all_instigator_state(instigator_type=InstigatorType.SCHEDULE)
        }
    ticks = []
    for schedule in repository.schedule_defs:
        status = states.get(schedule.name, InstigatorStatus.DECLARED_IN_CODE)
        running = status == InstigatorStatus.RUNNING or (
            status == InstigatorStatus.DECLARED_IN_CODE
            and schedule.default_status == DefaultScheduleStatus.RUNNING
        )
        if not running:
            continue
        with suppress(Exception):
            layer = repository.get_job(schedule.job_name).asset_layer
            if keys & set(layer.selected_asset_keys):
                times = schedule_execution_time_iterator(
                    now.timestamp(), schedule.cron_schedule, schedule.execution_timezone or "UTC"
                )
                ticks.append(next(tick for tick in times if tick > now))
    return min(ticks).astimezone(UTC) if ticks else None


def _execute(request: Mapping[str, Any]) -> dict[str, Any]:
    from dagster import DagsterInstance

    from phlo_dagster.asset_keys import asset_key_from_string
    from phlo_dagster.framework import definitions
    from phlo_dagster.partition_keys import last_daily_partition_key
    from phlo_dagster.run_end import note_run_end

    names = [str(name) for name in request["assets"]]
    keys = [asset_key_from_string(name) for name in names]
    repository = definitions.defs.get_repository_def()
    missing = [
        name for name, key in zip(names, keys, strict=True) if not repository.asset_graph.has(key)
    ]
    if missing:
        raise SystemExit(f"Dagster does not have {', '.join(missing)}")
    job = repository.get_implicit_job_def_for_assets(keys)
    if job is None:
        raise SystemExit("The assets are partitioned differently, so one run cannot build them")
    partitioned = any(job.asset_layer.get(key).partitions_def is not None for key in keys)
    partition = (request["partition"] or last_daily_partition_key()) if partitioned else None
    if request["partition"] and not partitioned:
        raise SystemExit("A partition was given, but none of the assets are partitioned")
    run_id = str(uuid.uuid4())
    started = datetime.now(UTC)
    note_private_run(run_id, producer="dagster")
    with DagsterInstance.ephemeral() as instance:
        result = job.execute_in_process(
            instance=instance,
            asset_selection=keys,
            partition_key=partition,
            run_id=run_id,
            tags={"phlo/ref": request["ref"], "phlo/private_run": "true"},
            raise_on_error=False,
        )
    note_run_end(
        run_id, failed=not result.success, started=started, job=job.name, partition=partition
    )
    step_assets: dict[str, list[str]] = {}
    for name, key in zip(names, keys, strict=True):
        node = job.asset_layer.get_op_output_handle(key).node_handle
        step_assets.setdefault(str(node), []).append(name)
    scheduled = None
    try:
        scheduled = next_scheduled_run(repository, set(keys), datetime.now(UTC))
    except Exception:  # noqa: BLE001  # reason: a note for the user, never worth failing the run
        logger.warning("private_run_schedules_unreadable", exc_info=True)
    outcomes = summarize(names, result.all_events, step_assets)
    failures = [
        _failure_text(event)
        for event in result.all_events
        if event.event_type_value == "STEP_FAILURE"
    ]
    # An error no asset was blamed for must still reach the user.
    unclaimed = failures if failures and all(item["error"] is None for item in outcomes) else []
    return {
        "run_id": run_id,
        "partition": partition,
        "assets": outcomes,
        "error": "; ".join(unclaimed) or None,
        "next_scheduled": scheduled.isoformat() if scheduled else None,
    }


if __name__ == "__main__":
    sys.exit(answer_request(_execute))
