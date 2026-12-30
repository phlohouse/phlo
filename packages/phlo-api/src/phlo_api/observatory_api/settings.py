"""The coming maintenance windows, from Observatory's stored operational settings."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from phlo.config.process import get_process_settings
from phlo.config.project import project_timezone
from phlo.plugins.observatory_settings import (
    get_operational_settings,
    operational_environment_target,
    operational_schedule_slot,
)
from phlo.yaml_reader import load_yaml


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
