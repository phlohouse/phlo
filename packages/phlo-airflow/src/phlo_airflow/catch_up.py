"""Load the days a schedule missed, before its run of today (``schedules.catch_up_days``).

A cron DAG with daily assets begins with these tasks: ``missed_days`` finds the
days that have no load, ``load_missed`` starts one run for each, one after the
other and oldest first, and ``caught_up`` lets today's runs start however those
ended. Airflow's own ``catchup`` would run every tick since a DAG's start date,
and says nothing of a day whose run failed.

Under Write-Audit-Publish each missed day is a launch of its own, queued before
today's batch, which waits in line behind it.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from phlo.backup import cron as crons
from phlo.capabilities.specs import AssetSpec
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import missed_partition_keys
from phlo.orchestrators.partition_windows import partition_interval, scheduled_partition_key

from phlo_airflow import alerting, descriptor, naming

logger = get_logger(__name__)

FIND_TASK = "missed_days"
LOAD_TASK = "load_missed"
DONE_TASK = "caught_up"
_CAUGHT_UP_PREFIX = "phlo_caught_up__"
# Enough of an asset's first events to know from which day on it was loaded.
_FIRST_EVENTS = 25


def _loaded_days(events: Any, since: datetime) -> set[str]:
    """The days in an asset's events since ``since``, and in its first ones."""
    from phlo.config.env import resolve_project_root
    from phlo.wap_evidence import WapEvidence

    evidence = WapEvidence(resolve_project_root())
    # Read one after the other: each filter changes the one accessor.
    seen = list(events.ascending().limit(_FIRST_EVENTS))
    seen += events.limit(None).after(since.isoformat())
    found: set[str] = set()
    for event in seen:
        write = descriptor.written(event.extra)
        day = write.get("partition")
        if day and not evidence.is_unpublished(write.get("ref")):
            found.add(day)
    return found


def missed_runs(
    cron: str,
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    dag_ids: Mapping[str, str],
    *,
    wap: bool,
    **context: Any,
) -> list[dict[str, Any]]:
    """One DAG run to trigger for each day and DAG that has no load, oldest day first."""
    from airflow.sdk import Asset, Variable
    from phlo.config.project import load_schedules_config, project_timezone

    from phlo_airflow.runs import plan_runs
    from phlo_airflow.wap_schedules import _moment

    days = load_schedules_config().catch_up_days
    slot = _moment(context)
    by_key = {spec.key: spec for spec in assets}
    newest = max(
        (day for key in keys if (day := scheduled_partition_key(by_key[key].partitions, slot))),
        default=None,
    )
    # Once for each new day: a day that keeps failing is tried again daily, not hourly.
    remembered = f"{_CAUGHT_UP_PREFIX}{naming.cron_dag_id(cron)}"
    if not days or newest is None or Variable.get(remembered, default=None) == newest:
        return []
    schedule, zone = crons.parse(cron), project_timezone()
    missed: dict[str, list[str]] = {}
    for key in keys:
        partitions = by_key[key].partitions
        current = partition_interval(partitions, scheduled_partition_key(partitions, slot))
        if current is None:
            continue
        # A day is loaded after it began, and the first one looked at began this long ago.
        since = current.start - (current.end - current.start) * (days + 1)
        events = context["inlet_events"][Asset(name=key, uri=naming.asset_uri(key), group="phlo")]
        for day in missed_partition_keys(
            partitions, schedule, slot, zone, _loaded_days(events, since), days
        ):
            missed.setdefault(day, []).append(key)
    runs = [
        run
        for day, late in sorted(missed.items())
        for run in plan_runs(late, list(assets), dict(dag_ids), [day])
    ]
    if runs:
        logger.info("airflow_missed_days_found", cron=cron, days=sorted(missed))
    triggers = [_request(cron, run, slot) if wap else _trigger(run, slot) for run in runs]
    Variable.set(remembered, newest)
    return triggers


def _trigger(run: Any, slot: datetime) -> dict[str, Any]:
    return {
        "trigger_dag_id": run.dag_id,
        "trigger_run_id": f"missed__{run.partition}__{slot.isoformat()}",
        "conf": {
            "tags": {"phlo/trigger": "cron"},
            "partition": run.partition,
            "assets": list(run.assets),
        },
    }


def _request(cron: str, run: Any, slot: datetime) -> dict[str, Any]:
    """Queue a staged launch of the day, and return the run that starts it."""
    from phlo.orchestrators.wap.serial import project_launch_queue, request_launch

    from phlo_airflow.wap_schedules import (
        REQUESTS_DAG_ID,
        SCHEDULE_NAME_TAG,
        request_dag_run_id,
    )

    name = naming.wap_cron_dag_id(cron)
    queued = request_launch(
        project_launch_queue(),
        assets=run.assets,
        requested_by=name,
        request_id=f"{slot.isoformat()}:{run.dag_id}:{run.partition}",
        partition_key=run.partition,
        partitioned_keys=run.assets,
        tags={SCHEDULE_NAME_TAG: name},
    )
    return {
        "trigger_dag_id": REQUESTS_DAG_ID,
        "trigger_run_id": request_dag_run_id(queued.logical_run_id),
        "conf": {"logical_run_id": queued.logical_run_id},
    }


def add_tasks(
    dag: Any,
    cron: str,
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    dag_ids: Mapping[str, str],
    *,
    wap: bool,
) -> Any:
    """Add the tasks to a cron DAG; returns the one its runs follow, or None without daily assets."""
    from airflow.providers.standard.operators.empty import EmptyOperator
    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
    from airflow.sdk import Asset
    from phlo.orchestrators.asset_selection import resolve_selection

    by_key = {spec.key: spec for spec in assets}
    daily = [
        key
        for key in resolve_selection(",".join(keys), list(assets))
        if by_key[key].partitions is not None
    ]
    if not daily or not catches_up():
        return None
    find = PythonOperator(
        task_id=FIND_TASK,
        python_callable=functools.partial(missed_runs, cron, daily, assets, dag_ids, wap=wap),
        # What lets the task read the assets' history.
        inlets=[Asset(name=key, uri=naming.asset_uri(key), group="phlo") for key in daily],
        on_failure_callback=alerting.task_failed,
        dag=dag,
    )
    load = TriggerDagRunOperator.partial(
        task_id=LOAD_TASK,
        wait_for_completion=not wap,
        poke_interval=10,
        # A day that fails again is tried tomorrow, and must not hold today back.
        allowed_states=["success", "failed"],
        failed_states=[],
        skip_when_already_exists=True,
        max_active_tis_per_dagrun=1,
        dag=dag,
    ).expand_kwargs(find.output)
    done = EmptyOperator(task_id=DONE_TASK, trigger_rule="all_done", dag=dag)
    load >> done
    return done


def catches_up() -> bool:
    """Whether the project loads missed days at all."""
    from phlo.config.project import load_schedules_config

    return load_schedules_config().catch_up_days > 0
