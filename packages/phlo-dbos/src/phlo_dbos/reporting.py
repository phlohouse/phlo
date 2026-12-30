"""Tell phlo about runs on DBOS: their end, and alerts for what failed."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo import telemetry
from phlo.capabilities.alerts import AlertEvent
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from phlo_dbos.store import Store

logger = get_logger(__name__)

PRODUCER = "dbos"
_ERROR_LIMIT = 1500
_OUTCOMES = {"success": "success", "cancelled": "cancelled"}


def project_name() -> str | None:
    """The project's name, when it has one."""
    from phlo.capabilities.runtime import configured_project_id

    return configured_project_id()


def send(events: list[AlertEvent]) -> None:
    """Send alerts when ``phlo.yaml`` asks for them.

    What a destination does not take now is sent again later; a failure is never raised.
    """
    from phlo.alerts import alerts_enabled, deliver

    if not events:
        return
    try:
        if alerts_enabled():
            deliver(events)
    except Exception as exc:  # noqa: BLE001  # reason: an alert outage must not change the run's outcome
        logger.warning("dbos_alert_delivery_failed", error=str(exc), events=len(events))


def failure_events(run: Mapping[str, Any], assets: Iterable[Mapping[str, Any]]) -> list[AlertEvent]:
    """An alert for each asset that failed in ``run`` and each check that did not pass."""
    from phlo.runs.journal import short_run_id

    run_id = run["run_id"]
    where = f"Run id: {run_id}. See it with: phlo logs --run {short_run_id(run_id)}"
    events = []
    for row in assets:
        if row["run_id"] != run_id:
            continue
        failed_checks = [
            check for check in (row["result"] or {}).get("checks", []) if not check["passed"]
        ]
        for check in failed_checks:
            blocked = bool(check.get("blocked"))
            events.append(
                AlertEvent(
                    kind="check_failed",
                    key=f"check:{row['asset']}:{check['check']}:{run_id}",
                    title=f"Quality check failed: {row['asset']} / {check['check']}",
                    message=(
                        f"Check {check['check']} on {row['asset']} did not pass"
                        f"{' and stopped the assets after it' if blocked else ''}.\n{where}"
                    ),
                    severity="error" if blocked else "warning",
                    subject=row["asset"],
                    run_id=run_id,
                    details={"job": run["job"]},
                )
            )
        if row["state"] == "failed" and not failed_checks:
            events.append(
                AlertEvent(
                    kind="run_failed",
                    key=f"run:{row['asset']}:{run_id}",
                    title=f"Run failed: {row['asset']}",
                    message=f"{str(row['error'] or '')[:_ERROR_LIMIT]}\n{where}".lstrip(),
                    severity="error",
                    subject=row["asset"],
                    run_id=run_id,
                    details={"job": run["job"]},
                )
            )
    return events


def report_failures(run: Mapping[str, Any], assets: Iterable[Mapping[str, Any]]) -> None:
    """Send the alerts for what failed among ``assets``, which a run has just finished with.

    A run on a private copy sends none: nothing live failed.
    """
    from phlo.config.process import get_process_settings

    if not get_process_settings().phlo_private_run:
        send(failure_events(run, assets))


def run_ended(run: Mapping[str, Any]) -> None:
    """Note a run's result, which ``phlo logs`` reads."""
    try:
        _emit_run(run)
    except Exception as exc:  # noqa: BLE001  # reason: noting the result must never fail the run
        logger.warning("dbos_run_end_not_noted", run_id=run["run_id"], error=str(exc))


def launch_given_up(store: Store, launch_id: str, message: str) -> None:
    """End a launch nothing will run any more, and report what that failed.

    Assets that had failed before then were reported when they did.
    """
    runs, assets = store.fail_launch(launch_id, message)
    for run in runs:
        run_ended(run)
        report_failures(run, assets)


def _emit_run(run: Mapping[str, Any]) -> None:
    run_id, outcome = run["run_id"], _OUTCOMES.get(run["state"], "failure")
    ended = datetime.fromtimestamp(run["finished_at"], UTC)
    started = datetime.fromtimestamp(run["started_at"] or run["finished_at"], UTC)
    correlation = {
        "run_id": run_id,
        "job_id": run["job"],
        "job_name": run["job"],
        "partition_key": run["partition_key"],
    }
    entity = telemetry.run_entity_for(PRODUCER, run_id)
    telemetry.emit(
        "pipeline.run",
        category="pipeline",
        outcome=outcome,
        severity="error" if outcome == "failure" else "info",
        correlation={key: value for key, value in correlation.items() if value},
        entities={"run": entity} if entity else None,
        attributes={"dbos_state": run["state"]},
        producer=PRODUCER,
        started_at=started,
        ended_at=ended,
        duration_ms=max((ended - started).total_seconds() * 1000.0, 0.0),
    )
    telemetry.flush()
