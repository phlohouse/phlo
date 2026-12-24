"""Dagster job and daily schedule that enforce the project's retention policies.

Contributed as a Dagster extension and present only when some ``retention``
policy is configured, so a project that never opts in gets no job and no
schedule. The job calls ``phlo.retention`` and never names a table engine: the
table store that declares it can enforce retention is found by capability.
Each run records, per table, what was deleted (run output metadata plus an
asset observation on the asset that declared the policy).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import dagster as dg
from phlo.config.project import project_timezone
from phlo.logging import get_logger
from phlo.plugins.base import PluginMetadata
from phlo.retention import RetentionReport, TablePolicy, collect_policies, run_retention

from phlo_dagster.asset_keys import asset_key_from_string
from phlo_dagster.dagster_ext import DagsterExtensionPlugin

logger = get_logger(__name__)

RETENTION_JOB_NAME = "phlo_retention"
RETENTION_SCHEDULE_NAME = "phlo_retention_daily"
# Daily, off the hour so it does not queue behind midnight ingestion runs.
DEFAULT_RETENTION_CRON = "17 3 * * *"


@dg.op(name="enforce_retention", description="Delete rows past each table's retention window.")
def enforce_retention_op(context) -> Iterator[Any]:
    """Apply every configured retention policy and record the outcome."""
    policies = collect_policies()
    report = run_retention(policies)
    for outcome in report.outcomes:
        if outcome.asset_key:
            yield dg.AssetObservation(
                asset_key=asset_key_from_string(outcome.asset_key),
                metadata={"phlo/retention_run": dg.MetadataValue.json(outcome.to_dict())},
            )
    context.log.info(
        "retention deleted %d rows across %d tables", report.rows, len(report.outcomes)
    )
    metadata = {
        "rows_deleted": report.rows,
        "tables": dg.MetadataValue.json(report.to_dict()["tables"]),
        "enforcer": report.enforcer or "",
    }
    if report.failed:
        raise dg.Failure(
            description="retention could not process every table",
            metadata=metadata,
        )
    yield dg.Output(None, metadata=metadata)


@dg.job(name=RETENTION_JOB_NAME, description="Enforce the project's opt-in retention policies.")
def retention_job() -> None:
    """Run the retention op."""
    enforce_retention_op()


def build_retention_definitions(configured: list[TablePolicy] | None = None) -> dg.Definitions:
    """Return the retention job and schedule, or nothing when no policy is configured."""
    policies = collect_policies() if configured is None else configured
    if not policies:
        return dg.Definitions()
    schedule = dg.ScheduleDefinition(
        name=RETENTION_SCHEDULE_NAME,
        job=retention_job,
        cron_schedule=DEFAULT_RETENTION_CRON,
        execution_timezone=project_timezone().key,
        default_status=dg.DefaultScheduleStatus.RUNNING,
    )
    return dg.Definitions(jobs=[retention_job], schedules=[schedule])


class RetentionDagsterExtension(DagsterExtensionPlugin):
    """Contribute the retention job and schedule when any policy is configured."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for discovery and identification."""
        return PluginMetadata(
            name="retention",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Scheduled enforcement of opt-in data retention policies",
        )

    def get_definitions(self) -> Any:
        """Return the job and schedule; a misconfigured policy fails loudly at load."""
        return build_retention_definitions()


__all__ = [
    "RETENTION_JOB_NAME",
    "RETENTION_SCHEDULE_NAME",
    "RetentionDagsterExtension",
    "RetentionReport",
    "build_retention_definitions",
    "enforce_retention_op",
    "retention_job",
]
