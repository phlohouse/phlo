"""What Observatory's stored operational settings mean for the API.

Sends the notifications of an incident to their destinations, and works out the
coming maintenance windows.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from fastapi import Request
from phlo.capabilities import AlertSink, resolve_capability
from phlo.config.process import get_process_settings
from phlo.config.project import project_timezone
from phlo.plugins.observatory_settings import (
    get_operational_settings,
    operational_environment_target,
    operational_schedule_slot,
)
from phlo.yaml_reader import load_yaml


class NotificationUnavailableError(RuntimeError):
    """An operator-configured notification route is unavailable before sending."""


class NotificationDeliveryError(RuntimeError):
    """Delivery was not confirmed. A retry may duplicate an external delivery."""


def _notification_sink(name: str) -> AlertSink:
    resolution = resolve_capability("alert_sink", name)
    if resolution is None or not isinstance(resolution.provider, AlertSink):
        raise NotificationUnavailableError(f"Notification route {name} is not configured.")
    sink = resolution.provider
    validate_delivery = getattr(sink, "validate_delivery", None)
    if callable(validate_delivery):
        try:
            validate_delivery()
        except RuntimeError as exc:
            raise NotificationUnavailableError("Notification destination is unavailable.") from exc
    return sink


def preflight_incident_notification(*, notify_qa: bool) -> None:
    """Check routes without sending. Caller authorises the effect before enqueue."""
    _notification_sink("qa" if notify_qa else "alerting")


def get_operational_maintenance_windows(env: str) -> list[dict[str, str]] | None:
    """Describe upcoming UTC policy-sensor slots, never observed downtime.

    A durable preference alone is insufficient. The operator must bind this
    consumer to the environment and configure an allowlisted namespace policy.
    This read does not enable a sensor or authorise destructive execution.
    """
    if get_process_settings().phlo_observatory_environment != env:
        return None
    _location, ref = operational_environment_target(env)
    settings = get_operational_settings()
    path = Path(
        get_process_settings().get("PHLO_MAINTENANCE_POLICY_PATH", "maintenance_policy.yaml")
    )
    try:
        payload = load_yaml(path.read_text(encoding="utf-8")) or {}
        policies = payload.get("policies")
        if not isinstance(policies, list) or not any(
            isinstance(policy, dict)
            and policy.get("ref", "main") == ref
            and policy.get("namespace")
            for policy in policies
        ):
            return None
    except (OSError, yaml.YAMLError):
        return None
    schedules = []
    if settings.compact_nightly or settings.expire_snapshots_days is not None:
        schedules.append(
            (
                "maintenance",
                "Daily at 02:00",
                "Table maintenance policy evaluation; requires running Dagster sensor",
            )
        )
    if settings.orphan_cleanup:
        schedules.append(
            (
                "orphans",
                settings.orphan_cleanup,
                "Orphan discovery only; destructive orphan deletion is unavailable",
            )
        )
    # The end of each day where the schedules are, or a slot late in the day would be missed.
    now = datetime.now(project_timezone())
    items = []
    for offset in range(8):
        day = (now + timedelta(days=offset)).replace(hour=23, minute=59)
        for name, schedule, description in schedules:
            slot = operational_schedule_slot(schedule, day)
            if slot is not None and slot + timedelta(hours=1) > now:
                items.append(
                    {
                        "id": f"observatory:{env}:{name}:{slot.date()}:v{settings.settings_revision}",
                        "starts_at": slot.astimezone(UTC).isoformat(),
                        "ends_at": (slot.astimezone(UTC) + timedelta(hours=1)).isoformat(),
                        "description": description,
                    }
                )
    return sorted(items, key=lambda item: item["starts_at"])


def send_incident_notification(
    request: Request | None,
    *,
    env: str,
    incident_id: str,
    effect_id: str,
    severity: str,
    owner: str | None,
    asset_ids: list[str],
    notify_qa: bool,
) -> bool:
    """Deliver an authorised outbox effect, with no free text or secret values.

    The incident owner checks service.manage before enqueue. Recovery does not
    need a browser session. The durable outbox owns retries; sink exceptions
    and False mean unconfirmed, never success. Effect identity is carried in
    run_id and error_message for provider deduplication, not exactly-once claims.
    QA uses an explicit qa capability, never the owner's route.
    """
    if severity not in {"low", "medium", "high", "critical"}:
        raise ValueError("Invalid notification environment or severity.")
    operational_environment_target(env)
    if not incident_id or not effect_id:
        raise ValueError("Notification requires incident and effect identity.")
    settings = get_operational_settings()
    names = ["qa" if notify_qa else "alerting"]
    if settings.notify_owners and owner:
        names.append(f"owner:{owner}")
    if settings.notify_consumers:
        names.extend(f"consumer:{asset_id}" for asset_id in sorted(set(asset_ids)))
    sinks = [_notification_sink(name) for name in dict.fromkeys(names)]
    message = json.dumps(
        {
            "env": env,
            "incident_id": incident_id,
            "effect_id": effect_id,
            "severity": severity,
            "owner": owner,
            "asset_ids": sorted(set(asset_ids)),
            "notify_qa": notify_qa,
        },
        separators=(",", ":"),
    )
    for sink in sinks:
        try:
            confirmed = sink.send_alert(
                title=f"Incident {incident_id}",
                message=message,
                severity={
                    "low": "INFO",
                    "medium": "WARNING",
                    "high": "ERROR",
                    "critical": "CRITICAL",
                }[severity],
                asset_name=",".join(sorted(set(asset_ids))) or None,
                run_id=f"{env}:{effect_id}",
                error_message=f"incident-effect:{env}:{effect_id}",
            )
        except Exception as exc:
            raise NotificationDeliveryError("Notification outcome is uncertain.") from exc
        if confirmed is not True:
            raise NotificationDeliveryError("Notification delivery was not confirmed.")
    return True
