"""The email digest of failed runs, and custom alerts from Dagster code.

Alerts about failed runs themselves come from ``phlo_dagster.alerts_sensor``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from dagster import (
    DagsterRunStatus,
    DefaultSensorStatus,
    RunsFilter,
    SkipReason,
    sensor,
)
from phlo.capabilities import AlertSink, resolve_capability
from phlo.config.process import get_process_settings
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import (
    get_operational_settings,
    operational_environment_target,
    operational_schedule_slot,
)

logger = get_logger(__name__)


def _load_alert_sink(name: str = "alerting") -> AlertSink:
    """Resolve the configured alert sink capability.

    Raise RuntimeError when the alert_sink:alerting capability is unavailable.
    """
    resolution = resolve_capability("alert_sink", name)
    if resolution is None:
        raise RuntimeError(
            "Alerting integration requires an alert_sink:alerting capability. "
            "Install phlo-alerting or another provider exposing that capability."
        )
    return resolution.provider


@sensor(
    name="email_digest_sensor",
    minimum_interval_seconds=300,
    default_status=DefaultSensorStatus.STOPPED,
)
def email_digest_sensor(context):
    """Consume the durable digest cadence using Dagster's existing sensor daemon."""
    env = get_process_settings().phlo_observatory_environment
    if not env:
        return SkipReason("No operational consumer environment is bound.")
    location, ref = operational_environment_target(env)
    settings = get_operational_settings()
    now = datetime.now(UTC)
    slot = operational_schedule_slot(settings.email_digest, now)
    if slot is None or context.cursor == slot.isoformat():
        return SkipReason("No new email digest slot is due.")
    runs = context.instance.get_runs(
        filters=RunsFilter(
            statuses=[DagsterRunStatus.FAILURE],
            tags={"phlo/ref": ref},
            updated_after=(slot - timedelta(days=1)).astimezone(UTC),
        )
    )
    items = []
    for run in runs:
        origin = run.remote_job_origin
        if (
            origin is None
            or origin.repository_origin.code_location_origin.location_name != location
        ):
            continue
        items.append({"run_id": run.run_id, "job": run.job_name})
    confirmed = _load_alert_sink("digest").send_alert(
        title=f"Pipeline failure digest ({env})",
        message=json.dumps({"env": env, "slot": slot.isoformat(), "failed_runs": items}),
        severity="WARNING" if items else "INFO",
        run_id=f"digest:{env}:{slot.isoformat()}",
        error_message=f"digest:{env}:{slot.isoformat()}",
    )
    if confirmed is not True:
        raise RuntimeError("Email digest delivery was not confirmed.")
    context.update_cursor(slot.isoformat())
    return None


# Convenience function for applications to send custom alerts
def send_alert(
    title: str,
    message: str,
    severity: str | None = "ERROR",
    asset_name: str | None = None,
    run_id: str | None = None,
    error_message: str | None = None,
) -> bool:
    """Send a custom alert and return True when delivery succeeds."""
    return _load_alert_sink().send_alert(
        title=title,
        message=message,
        severity=severity,
        asset_name=asset_name,
        run_id=run_id,
        error_message=error_message,
    )
