"""phlo's own periodic work from ``schedules`` in phlo.yaml: tidying tables, and the heartbeat.

Each is contributed only when the project asks for it, like retention.
"""

from __future__ import annotations

from typing import Any

import dagster as dg
from phlo.config.project import project_timezone
from phlo.orchestrators.job_names import JOB_NAME_TAG
from phlo.orchestrators.platform_jobs import (
    HEARTBEAT_SECONDS,
    heartbeat_enabled,
    send_heartbeat,
    tidy_cron,
    tidy_tables,
)
from phlo.plugins.base import PluginMetadata

from phlo_dagster.dagster_ext import DagsterExtensionPlugin

TIDY_JOB_NAME = "phlo_tidy"
TIDY_SCHEDULE_NAME = "phlo_tidy_schedule"
HEARTBEAT_SENSOR_NAME = "phlo_heartbeat"


@dg.op(name="tidy_tables", description="Join small files and delete old versions of every table.")
def tidy_op(context) -> None:
    """Tidy every table and record what it did."""
    report = tidy_tables()
    context.add_output_metadata({"tables": dg.MetadataValue.json(report.get("tables", []))})


@dg.job(
    name=TIDY_JOB_NAME,
    description="Joins small files and deletes old versions, when `schedules.tidy` says so.",
    tags={JOB_NAME_TAG: "Tidy every table"},
)
def tidy_job() -> None:
    """Run the tidy op."""
    tidy_op()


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


def build_upkeep_definitions() -> dg.Definitions:
    """What ``schedules`` asks for, or nothing."""
    jobs, schedules = [], []
    if cron := tidy_cron():
        jobs.append(tidy_job)
        schedules.append(
            dg.ScheduleDefinition(
                name=TIDY_SCHEDULE_NAME,
                job=tidy_job,
                cron_schedule=cron,
                execution_timezone=project_timezone().key,
                default_status=dg.DefaultScheduleStatus.RUNNING,
            )
        )
    sensors = [heartbeat_sensor] if heartbeat_enabled() else []
    return dg.Definitions(jobs=jobs, schedules=schedules, sensors=sensors)


class UpkeepDagsterExtension(DagsterExtensionPlugin):
    """Contribute the tidying schedule and the heartbeat when the project asks for them."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for discovery and identification."""
        return PluginMetadata(
            name="upkeep",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Tidying tables and a heartbeat, from schedules in phlo.yaml",
        )

    def get_definitions(self) -> Any:
        """Return the definitions; a setting that cannot be read fails loudly at load."""
        return build_upkeep_definitions()
