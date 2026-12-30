"""When phlo's DAGs run."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

START_DATE = datetime(2025, 1, 1, tzinfo=UTC)


def cron_timetable(cron: str) -> Any:
    """A cron as Airflow runs it, on the clock of the project's time zone."""
    from airflow.sdk import CronTriggerTimetable
    from phlo.config.project import project_timezone

    return CronTriggerTimetable(cron, timezone=project_timezone().key)


def run_moment(context: Mapping[str, Any]) -> datetime:
    """The tick that a DAG run is for."""
    dag_run = context.get("dag_run")
    moment = getattr(dag_run, "run_after", None) or context.get("logical_date")
    return moment if isinstance(moment, datetime) else datetime.now(UTC)
