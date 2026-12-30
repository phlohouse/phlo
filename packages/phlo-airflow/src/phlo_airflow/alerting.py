"""Alerts, freshness and watch state for phlo assets running on Airflow.

On Dagster a daemon sensor reads the event log for failed runs and checks.
On Airflow the task that failed reports itself: a failure callback (and a
failed non-blocking check) sends the alert through :func:`phlo.alerts.deliver`
when ``phlo.yaml`` has an ``alerts:`` setting. A small state record per asset,
kept in Airflow Variables, holds when it was last materialized (read by the
freshness check) and the last change a watched source reported.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.capabilities.alerts import AlertEvent
from phlo.exceptions import redact_sensitive_text
from phlo.logging import get_logger

from phlo_airflow import naming

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

logger = get_logger(__name__)

_CANCELLED = "phlo_cancelled"
_ERROR_LIMIT = 1500
_MATERIALIZED_PREFIX = "phlo_materialized__"
_FAILED_WRITE_PREFIX = "phlo_failed_write__"
_WATCH_PREFIX = "phlo_watch_cursor__"
_UNANSWERED_PREFIX = "phlo_watch_unanswered__"


def _variable_key(prefix: str, asset_key: str) -> str:
    return prefix + "".join(c if c.isalnum() or c in "_.-" else "_" for c in asset_key)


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
        logger.warning("airflow_alert_delivery_failed", error=str(exc), events=len(events))


def run_failed_event(context: Mapping[str, Any]) -> AlertEvent:
    """The alert for a failed phlo task."""
    dag = context.get("dag")
    dag_id = str(getattr(dag, "dag_id", "") or "")
    ti = context.get("ti") or context.get("task_instance")
    task_id = str(getattr(ti, "task_id", "") or "")
    dag_run_id = str(context.get("run_id") or "")
    run_id = naming.phlo_run_id(dag_id, dag_run_id) if dag_id and dag_run_id else dag_run_id
    error = redact_sensitive_text(str(context.get("exception") or "").strip())
    is_check = task_id.startswith("check__")
    subject = dag_id
    if is_check:
        shown = getattr(context.get("task"), "task_display_name", None) or task_id
        return AlertEvent(
            kind="check_failed",
            key=f"check:{run_id}:{task_id}",
            title=f"Quality check failed: {shown}",
            message=(error[:_ERROR_LIMIT] + "\n" if error else "")
            + f"Run id: {dag_run_id}. Open it in Airflow to see the full logs.",
            severity="error",
            subject=subject,
            run_id=run_id,
            details={"dag_id": dag_id, "task_id": task_id},
        )
    return AlertEvent(
        kind="run_failed",
        key=f"run:{run_id}",
        title=f"Run failed: {subject}",
        message=(error[:_ERROR_LIMIT] + "\n" if error else "")
        + f"Run id: {dag_run_id}. Open it in Airflow to see the full logs.",
        severity="error",
        subject=subject,
        run_id=run_id,
        details={"dag_id": dag_id, "task_id": task_id},
    )


def mark_cancelled(stopped: BaseException) -> None:
    """Remember that a task ended because someone cancelled its run."""
    vars(stopped)[_CANCELLED] = True


def task_failed(context: Mapping[str, Any]) -> None:
    """Airflow ``on_failure_callback`` for phlo tasks."""
    error = context.get("exception")
    if isinstance(error, BaseException) and vars(error).get(_CANCELLED):
        return
    send([run_failed_event(context)])


def check_failed(asset_key: str, check_name: str, run_id: str | None, message: str) -> None:
    """Alert for a check that failed without failing its run (non-blocking)."""
    send(
        [
            AlertEvent(
                kind="check_failed",
                key=f"check:{asset_key}:{check_name}:{run_id}",
                title=f"Quality check failed: {asset_key} / {check_name}",
                message=message[:_ERROR_LIMIT],
                severity="warning",
                subject=asset_key,
                run_id=run_id,
            )
        ]
    )


def record_materialized(asset_key: str, at: datetime | None = None) -> None:
    """Remember when ``asset_key`` last materialized, for the freshness check."""
    _record(_MATERIALIZED_PREFIX, asset_key, at)


def record_failed_write(asset_key: str) -> None:
    """Remember that a task which failed did write ``asset_key``; Airflow has no event for it."""
    _record(_FAILED_WRITE_PREFIX, asset_key)


def _record(prefix: str, asset_key: str, at: datetime | None = None) -> None:
    from airflow.sdk import Variable

    moment = (at or datetime.now(UTC)).astimezone(UTC).isoformat()
    try:
        Variable.set(_variable_key(prefix, asset_key), moment)
    except Exception as exc:  # noqa: BLE001  # reason: bookkeeping must not fail a successful run
        logger.warning("airflow_materialized_record_failed", asset_key=asset_key, error=str(exc))


def store_materialized(session: Any, asset_key: str, at: datetime) -> None:
    """:func:`record_materialized` for code that runs outside an Airflow task."""
    from airflow.models.variable import Variable

    Variable.set(
        _variable_key(_MATERIALIZED_PREFIX, asset_key),
        at.astimezone(UTC).isoformat(),
        session=session,
    )


def last_materialized(asset_key: str) -> datetime | None:
    """When ``asset_key`` last materialized on Airflow, if it has."""
    return _recorded(_MATERIALIZED_PREFIX, asset_key)


def last_failed_write(asset_key: str) -> datetime | None:
    """When a task that then failed last wrote ``asset_key``, if one has."""
    return _recorded(_FAILED_WRITE_PREFIX, asset_key)


def _recorded(prefix: str, asset_key: str) -> datetime | None:
    from airflow.sdk import Variable

    value = Variable.get(_variable_key(prefix, asset_key), default=None)
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def watch_changed(asset_key: str, poll: Callable[[], str | None]) -> bool:
    """Ask a watched source for its change key; True when it differs from the last one."""
    return watch_change(asset_key, poll) is not None


def watch_change(
    asset_key: str, poll: Callable[[], str | None], *, remember: bool = True
) -> str | None:
    """The watched source's new change key, or ``None`` when nothing changed.

    With ``remember`` the key is recorded at once; otherwise the caller records
    it with :func:`remember_watch_change` once it acted on the change, so a
    change whose launch failed is seen again on the next poll.
    """
    from airflow.sdk import Variable

    change = poll()
    silent_since = _variable_key(_UNANSWERED_PREFIX, asset_key)
    if Variable.get(silent_since, default=None):
        Variable.set(silent_since, "")
    if change is None:
        return None
    previous = Variable.get(_variable_key(_WATCH_PREFIX, asset_key), default=None)
    if previous == change:
        return None
    if remember:
        remember_watch_change(asset_key, change)
    return change


def watch_unanswered(asset_key: str, context: Mapping[str, Any]) -> None:
    """Airflow ``on_failure_callback`` of a watch's poll: tell once that its source is silent.

    Airflow looks again at the next interval, so one alert stands for every
    look until the source answers.
    """
    from airflow.sdk import Variable
    from airflow.sdk.exceptions import AirflowTaskTimeout
    from phlo.orchestrators.asset_schedules import WATCH_LIMIT_SECONDS

    if not isinstance(context.get("exception"), AirflowTaskTimeout):
        return
    silent_since = _variable_key(_UNANSWERED_PREFIX, asset_key)
    if Variable.get(silent_since, default=None):
        return
    now = datetime.now(UTC).isoformat(timespec="minutes")
    Variable.set(silent_since, now)
    send(
        [
            AlertEvent(
                kind="run_failed",
                key=f"watch:{asset_key}:{now}",
                title=f"Source did not answer: {asset_key}",
                message=f"The source of {asset_key} did not answer within "
                f"{WATCH_LIMIT_SECONDS / 60:g} minutes, so nothing knows whether it changed. "
                "Airflow keeps looking.",
                severity="error",
                subject=asset_key,
            )
        ]
    )


def remember_watch_change(asset_key: str, change: str) -> None:
    """Record ``change`` as the watched source's last seen change key."""
    from airflow.sdk import Variable

    Variable.set(_variable_key(_WATCH_PREFIX, asset_key), change)
    logger.info("airflow_watch_change", asset_key=asset_key, change=change)
