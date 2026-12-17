"""The phlo runtime context for code running inside an Airflow task.

Asset functions receive an orchestrator-agnostic ``RuntimeContext``. This one
reads Airflow's task context: the DAG run's id and ``conf`` (where
``phlo materialize`` puts the partition and launch tags), the task's try number
and the run's data interval.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from phlo._correlation import resolve_project_identity
from phlo.capabilities.runtime import (
    DataInterval,
    RuntimeContext,
    RuntimeRouting,
    attempt_from_tags,
    capability_overrides_from_tags,
    configured_project_id,
    runtime_ref_from_tags,
)
from phlo.capabilities.specs import PartitionSpec
from phlo.orchestrators.partition_keys import DAILY_START_DATE, DAILY_TIMEZONE

# Keys of a DAG run's conf that phlo reads.
CONF_PARTITION = "partition"
CONF_TAGS = "tags"
# The assets a run builds, when it runs only some of a group DAG's assets.
CONF_ASSETS = "assets"


def _conf(context: Mapping[str, Any]) -> dict[str, Any]:
    dag_run = context.get("dag_run")
    conf = getattr(dag_run, "conf", None) if dag_run is not None else None
    return dict(conf) if isinstance(conf, Mapping) else {}


def _timezone(partitions: PartitionSpec | None) -> ZoneInfo:
    return ZoneInfo((partitions.timezone if partitions else None) or DAILY_TIMEZONE)


def scheduled_partition_key(
    partitions: PartitionSpec | None, moment: datetime | None
) -> str | None:
    """The newest complete day at ``moment``, as a scheduled daily run takes it.

    Matches what Dagster's cron automation picks for a daily-partitioned asset:
    a day's partition exists once that day has ended in the partition's timezone.
    """
    if partitions is None or partitions.kind != "daily" or moment is None:
        return None
    if moment.tzinfo is None:
        raise ValueError("Airflow passed a naive run time")
    newest = moment.astimezone(_timezone(partitions)).date() - timedelta(days=1)
    start = partitions.start_date or datetime.fromisoformat(DAILY_START_DATE).date()
    return newest.isoformat() if newest >= start else None


def partition_interval(partitions: PartitionSpec | None, key: str | None) -> DataInterval | None:
    """The calendar window a daily partition key covers, in its timezone."""
    if partitions is None or partitions.kind != "daily" or not key:
        return None
    zone = _timezone(partitions)
    day = datetime.fromisoformat(key).date()
    start = datetime(day.year, day.month, day.day, tzinfo=zone)
    end = start + timedelta(days=1)
    # Rebuild the end from the calendar so a DST change keeps the day whole.
    end = datetime(end.year, end.month, end.day, tzinfo=zone)
    return DataInterval(start=start, end=end)


@dataclass(frozen=True)
class AirflowRuntime(RuntimeContext):
    """``RuntimeContext`` over an Airflow task context."""

    context: Mapping[str, Any]
    asset_key: str | None = None
    partitions: PartitionSpec | None = None
    asset_capability_overrides: dict[str, str] = field(default_factory=dict)
    runtime_resources: dict[str, Any] = field(default_factory=dict)
    group_execution: bool = False

    @property
    def dag_id(self) -> str:
        dag = self.context.get("dag")
        return str(getattr(dag, "dag_id", "") or "")

    @property
    def job_name(self) -> str:
        """Airflow's DAG id plays the part of a job name."""
        return self.dag_id

    @property
    def run_id(self) -> str | None:
        value = self.context.get("run_id")
        return str(value) if value else None

    @property
    def conf(self) -> dict[str, Any]:
        return _conf(self.context)

    @property
    def requested_assets(self) -> frozenset[str] | None:
        """The assets this DAG run was asked to build, or None for all of the DAG's assets."""
        requested = self.conf.get(CONF_ASSETS)
        if requested is None:
            return None
        if not isinstance(requested, list) or not all(
            isinstance(key, str) and key.strip() for key in requested
        ):
            raise ValueError(f"DAG run conf {CONF_ASSETS!r} must be a list of asset keys")
        return frozenset(requested)

    @property
    def partition_key(self) -> str | None:
        """The partition this run writes: the requested one, else the newest complete day."""
        if self.partitions is None:
            return None
        requested = self.conf.get(CONF_PARTITION)
        if isinstance(requested, str) and requested.strip():
            return requested.strip()
        dag_run = self.context.get("dag_run")
        moment = getattr(dag_run, "run_after", None) or self.context.get("logical_date")
        return scheduled_partition_key(self.partitions, moment)

    @property
    def data_interval(self) -> DataInterval | None:
        return partition_interval(self.partitions, self.partition_key)

    @property
    def tags(self) -> dict[str, str]:
        """Launch tags from the run's conf, plus where the run came from."""
        raw = self.conf.get(CONF_TAGS)
        tags = (
            {str(key): str(value) for key, value in raw.items()} if isinstance(raw, Mapping) else {}
        )
        tags.setdefault("phlo/orchestrator", "airflow")
        if self.dag_id:
            tags.setdefault("airflow/dag_id", self.dag_id)
        return tags

    @property
    def logger(self) -> Any:
        """A logger whose records land in the task's Airflow log."""
        return logging.getLogger(f"phlo.asset.{self.asset_key or self.dag_id}")

    @property
    def resources(self) -> dict[str, Any]:
        return dict(self.runtime_resources)

    def _try_number(self) -> int:
        ti = self.context.get("ti") or self.context.get("task_instance")
        number = getattr(ti, "try_number", None)
        return number if isinstance(number, int) and number > 0 else 1

    @property
    def routing(self) -> RuntimeRouting:
        tags = self.tags
        capability_overrides = capability_overrides_from_tags(tags)
        for capability_type, provider_name in self.asset_capability_overrides.items():
            capability_overrides.setdefault(capability_type, provider_name)
        attempt, attempt_error = attempt_from_tags(tags)
        if "phlo/attempt" not in tags:
            # Each Airflow try is an attempt; without this every retry would
            # repeat attempt 1 and its evidence would clash.
            attempt = self._try_number()
        project = resolve_project_identity(tags, configured_project_id())
        mode = tags.get("phlo/interval_mode", "scheduled")
        if mode not in ("scheduled", "replay"):
            raise ValueError("Interval mode must be 'scheduled' or 'replay'")
        return RuntimeRouting(
            environment=tags.get("environment") or tags.get("env"),
            ref=runtime_ref_from_tags(tags),
            partition_key=self.partition_key,
            run_id=tags.get("phlo/run_id") or self.run_id,
            project_id=project.project_id,
            project_error=project.error,
            attempt=attempt,
            attempt_error=attempt_error,
            resources=self.resources,
            feature_flags={
                key.removeprefix("feature/"): value
                for key, value in tags.items()
                if key.startswith("feature/")
            },
            capability_overrides=capability_overrides,
            data_interval=self.data_interval,
            interval_mode="replay" if mode == "replay" else "scheduled",
        )

    def get_resource(self, name: str) -> Any:
        return self.runtime_resources[name]
