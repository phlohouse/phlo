"""The heartbeat of ``schedules.heartbeat`` in phlo.yaml, sent while Dagster's schedules run."""

from __future__ import annotations

from typing import Any

import dagster as dg
from phlo.orchestrators.platform_jobs import HEARTBEAT_SECONDS, heartbeat_enabled, send_heartbeat
from phlo.plugins.base import PluginMetadata

from phlo_dagster.dagster_ext import DagsterExtensionPlugin

HEARTBEAT_SENSOR_NAME = "phlo_heartbeat"


@dg.sensor(
    name=HEARTBEAT_SENSOR_NAME,
    description="Tell the address in schedules.heartbeat that schedules run.",
    minimum_interval_seconds=int(HEARTBEAT_SECONDS),
    default_status=dg.DefaultSensorStatus.RUNNING,
)
def heartbeat_sensor(_context: dg.SensorEvaluationContext) -> dg.SkipReason:
    """Send one heartbeat; a tick that cannot shows as failed in Dagster."""
    send_heartbeat()
    return dg.SkipReason("Heartbeat sent.")


class HeartbeatDagsterExtension(DagsterExtensionPlugin):
    """Contribute the heartbeat when the project asks for it."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for discovery and identification."""
        return PluginMetadata(
            name="heartbeat",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="A heartbeat while schedules run, from schedules in phlo.yaml",
        )

    def get_definitions(self) -> Any:
        """Return the sensor, or nothing when no address is set."""
        return dg.Definitions(sensors=[heartbeat_sensor] if heartbeat_enabled() else [])
