"""Send the alerts ``phlo.yaml`` asks for from the always-on Dagster daemon.

Each tick it looks whether ``phlo.yaml`` has an ``alerts:`` key, so alerts can be turned
on and off while Dagster runs. Without the key it does nothing. With it, it reads what changed since the last one:

* failed runs (Dagster ``RUN_FAILURE`` events),
* failed asset checks (``ASSET_CHECK_EVALUATION`` events that did not pass),
* assets older than their ``freshness_hours``, once per late spell,
* runs waiting for approval and every installed alert source (such as
  service health), through :func:`phlo.alerts.collect_source_events`.

Delivery goes through :func:`phlo.alerts.deliver`, which keeps what a destination
does not take and sends it on a later tick. The cursor advances only once every
alert is sent or kept, so none is lost (at-least-once delivery).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import dagster as dg
from dagster._core.definitions.asset_checks.asset_check_evaluation import AssetCheckEvaluation
from dagster._core.event_api import RunShardedEventsCursor
from phlo.alerts import (
    AlertEvent,
    alerts_enabled,
    collect_source_events,
    deliver,
    deliver_waiting,
)
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import redact_sensitive_text
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import with_named_limits
from phlo.orchestrators.platform_jobs import freshness_events

logger = get_logger(__name__)

_PAGE_SIZE = 100
_ERROR_LIMIT = 1500
# Run-sharded storages (local SQLite) ignore event ids and select by run update
# time, so events can be seen twice; remember recent keys to send each once.
_SEEN_LIMIT = 500
_RUN_MARGIN = timedelta(minutes=10)
# The sensor ticks every minute; after a longer silence the daemon was off.
_SILENCE = timedelta(minutes=10)


def _latest_storage_id(instance: Any, event_type: Any) -> int:
    # The storage method: the instance one is deprecated for Dagster 2.0.
    records = instance.event_log_storage.get_event_records(
        dg.EventRecordsFilter(event_type=event_type), limit=1, ascending=False
    )
    return int(records[0].storage_id) if records else 0


def _new_records(instance: Any, event_type: Any, after: int, since: datetime) -> list[Any]:
    cursor = RunShardedEventsCursor(id=after, run_updated_after=since)
    storage = instance.event_log_storage
    return list(
        storage.get_event_records(
            dg.EventRecordsFilter(event_type=event_type, after_cursor=cursor),
            # Without ids to go on from, a page would be the same one each time.
            limit=None if storage.is_run_sharded else _PAGE_SIZE,
            ascending=True,
        )
    )


def _run_subject(instance: Any, run_id: str, job: str) -> str:
    """Name what the run was for: its assets, else its job."""
    run = instance.get_run_by_id(run_id)
    selection = getattr(run, "asset_selection", None) if run is not None else None
    if selection:
        names = sorted(key.to_user_string() for key in selection)
        return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    return job


def _step_error(instance: Any, run_id: str) -> str | None:
    """The first failed step's error, which says why the run failed."""
    for entry in instance.all_logs(run_id, of_type=dg.DagsterEventType.STEP_FAILURE):
        error = getattr(getattr(entry.dagster_event, "event_specific_data", None), "error", None)
        if error is not None:
            # Dagster wraps user errors; the innermost cause is the real one.
            while getattr(error, "cause", None) is not None:
                error = error.cause
            step = entry.dagster_event.step_key or "step"
            return f"{step}: {redact_sensitive_text(error.message.strip())}"
    return None


def _run_failure_event(instance: Any, record: Any) -> AlertEvent:
    entry = record.event_log_entry
    run_id = entry.run_id
    job = entry.job_name or "run"
    subject = _run_subject(instance, run_id, job)
    error = _step_error(instance, run_id) or (
        getattr(entry.dagster_event, "message", None) or entry.user_message or ""
    )
    return AlertEvent(
        kind="run_failed",
        key=f"run:{run_id}",
        title=f"Run failed: {subject}",
        message=(f"{error.strip()[:_ERROR_LIMIT]}\n" if error else "")
        + f"Run id: {run_id}. Open it in Observatory or Dagster to see the full logs.",
        severity="error",
        subject=subject,
        run_id=run_id,
        details={"job": job},
    )


def _check_failure_event(instance: Any, record: Any) -> AlertEvent | None:
    entry = record.event_log_entry
    dagster_event = entry.dagster_event
    evaluation = getattr(dagster_event, "event_specific_data", None)
    if not isinstance(evaluation, AssetCheckEvaluation) or evaluation.passed:
        return None
    asset = evaluation.asset_key.to_user_string()
    severity = str(getattr(getattr(evaluation, "severity", None), "value", "ERROR")).lower()
    details: dict[str, Any] = {}
    for key, value in (evaluation.metadata or {}).items():
        raw = getattr(value, "value", value)
        if isinstance(raw, str | int | float | bool) or raw is None:
            details[str(key)] = raw
    description = str(getattr(evaluation, "description", "") or "")
    if not description:
        # phlo quality checks record what failed under these metadata keys.
        for key in ("violation", "failure", "reason"):
            if isinstance(details.get(key), str) and details[key]:
                description = details[key]
                break
    return AlertEvent(
        kind="check_failed",
        key=f"check:{entry.run_id}:{record.storage_id}",
        title=f"Quality check failed: {asset} / {evaluation.check_name}",
        message=(description[:_ERROR_LIMIT] + "\n" if description else "")
        + f"Check {evaluation.check_name} on {asset} did not pass.",
        severity="warning" if severity == "warn" else "error",
        subject=asset,
        run_id=entry.run_id,
        details=details,
    )


def _late_assets(
    instance: Any, repository: Any, now: datetime, awake_since: datetime
) -> list[AlertEvent]:
    """Alerts for assets past their freshness window or scheduled time.

    Dagster keeps a freshness policy's state to itself: it is not a check, so
    no check event reports it.
    """
    from phlo_dagster.asset_keys import asset_key_from_string
    from phlo_dagster.load_history import newest_visible_writes
    from phlo_dagster.pauses import paused_assets

    assets = [
        spec
        for spec in with_named_limits(get_capability_registry().list("asset"))
        if spec.run is not None and (spec.run.freshness_hours or spec.run.cron)
    ]
    written = newest_visible_writes(instance, [asset_key_from_string(spec.key) for spec in assets])
    paused = paused_assets(instance, repository)
    return freshness_events(
        assets,
        now,
        lambda key: written.get(asset_key_from_string(key)),
        awake_since=awake_since,
        stopped={spec.key for spec in assets if asset_key_from_string(spec.key) in paused},
    )


@dg.sensor(
    name="phlo_alerts",
    description="Send the alerts phlo.yaml asks for (failed runs and checks, late tables, "
    "held approvals, unhealthy services).",
    minimum_interval_seconds=60,
    default_status=dg.DefaultSensorStatus.RUNNING,
)
def phlo_alerts_sensor(context: dg.SensorEvaluationContext) -> dg.SensorResult:
    """Collect what changed since the last tick and deliver it before moving on."""
    if not alerts_enabled():
        # Without a cursor, so that turning them on later brings news and not history.
        return dg.SensorResult(skip_reason=dg.SkipReason("Alerts are off."), cursor="")
    instance = context.instance
    try:
        cursor: dict[str, Any] = json.loads(context.cursor) if context.cursor else {}
    except json.JSONDecodeError:
        cursor = {}
    if not isinstance(cursor, dict):
        cursor = {}

    deliver_waiting()
    events: list[AlertEvent] = []
    now = datetime.now(UTC)
    try:
        since = datetime.fromisoformat(cursor["at"]) - _RUN_MARGIN
    except (KeyError, TypeError, ValueError):
        since = now - _RUN_MARGIN
    seen: list[str] = [key for key in cursor.get("seen") or [] if isinstance(key, str)]
    # After a longer silence than this the daemon was off: nothing is late at once.
    awake_since = now
    if now - since <= _RUN_MARGIN + _SILENCE:
        awake_since = datetime.fromisoformat(cursor.get("awake_since") or now.isoformat())
    next_cursor: dict[str, Any] = {"at": now.isoformat(), "awake_since": awake_since.isoformat()}
    # Start from now: an operator turning alerts on wants news, not history.
    found: dict[str, None] = {}
    for name, event_type, convert in (
        ("runs", dg.DagsterEventType.RUN_FAILURE, _run_failure_event),
        ("checks", dg.DagsterEventType.ASSET_CHECK_EVALUATION, _check_failure_event),
    ):
        stored = cursor.get(name)
        first = not isinstance(stored, int)
        # On the first tick, mark what is already there as seen, so it is never sent.
        after = stored if isinstance(stored, int) else _latest_storage_id(instance, event_type)
        last = after
        for record in _new_records(instance, event_type, 0 if first else after, since):
            last = max(last, int(record.storage_id))
            event = convert(instance, record)
            if event is None:
                continue
            found[event.key] = None
            if event.key not in seen:
                seen.append(event.key)
                if not first:
                    events.append(event)
        next_cursor[name] = last
    # What this look found can be found again by the next one, however much it is.
    next_cursor["seen"] = [
        *(key for key in seen[-_SEEN_LIMIT:] if key not in found),
        *found,
    ]

    late = _late_assets(instance, context.repository_def, now, awake_since)
    already = set(cursor.get("late") or [])
    events.extend(event for event in late if event.key not in already)
    next_cursor["late"] = [event.key for event in late]

    source_events, next_cursor["sources"] = collect_source_events(cursor.get("sources") or {})
    events.extend(source_events)

    waiting = deliver(events)
    logger.info("phlo_alerts_tick", collected=len(events), waiting=len(waiting))
    return dg.SensorResult(cursor=json.dumps(next_cursor, sort_keys=True))
