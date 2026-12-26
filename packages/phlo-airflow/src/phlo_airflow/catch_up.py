"""Load the days a schedule missed, before its run of today (``schedules.catch_up_days``).

A cron DAG with daily assets begins with these tasks: ``missed_days`` finds the
days that have no load, ``load_missed`` starts one run for each, one after the
other and oldest first, and ``caught_up`` lets today's runs start however those
ended. Airflow's own ``catchup`` would run every tick since a DAG's start date,
and says nothing of a day whose run failed.

Under Write-Audit-Publish each missed day is a launch of its own, queued before
today's batch, which waits in line behind it. A launch also waits for the
earlier ones of the tables it reads.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from phlo.backup import cron as crons
from phlo.capabilities.specs import AssetSpec
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import (
    built_before,
    daily_readers,
    missed_partition_keys,
    with_readers,
)
from phlo.orchestrators.asset_selection import reachable
from phlo.orchestrators.partition_windows import partition_interval, scheduled_partition_key

from phlo_airflow import alerting, descriptor, naming
from phlo_airflow.timetables import run_moment

logger = get_logger(__name__)

FIND_TASK = "missed_days"
LOAD_TASK = "load_missed"
DONE_TASK = "caught_up"
_CAUGHT_UP_PREFIX = "phlo_caught_up__"
# Enough of an asset's first events to know from which day on it was loaded.
_FIRST_EVENTS = 25

Plan = Callable[
    [Sequence[str], Sequence[AssetSpec], dict[str, str], Sequence[str | None]], list[Any]
]
Trigger = Callable[[str, Any, datetime, Sequence[str]], dict[str, Any]]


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
    plan: Plan,
    trigger: Trigger,
    **context: Any,
) -> list[dict[str, Any]]:
    """One DAG run to trigger for each day and DAG that has no load, oldest day first.

    ``keys`` are all of the schedule's. Those without partitions that the
    missed ones read go first. Tables that were built for a missed day without
    it are built again with it, on whichever schedule they are.
    """
    from airflow.sdk import Asset, Variable
    from phlo.config.project import load_schedules_config, project_timezone

    days = load_schedules_config().catch_up_days
    slot = run_moment(context)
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

    @functools.cache
    def loaded(key: str) -> set[str]:
        partitions = by_key[key].partitions
        current = partition_interval(partitions, scheduled_partition_key(partitions, slot))
        if current is None:
            return set()
        # A day is loaded after it began, and the first one looked at began this long ago.
        since = current.start - (current.end - current.start) * (days + 1)
        events = context["inlet_events"][Asset(name=key, uri=naming.asset_uri(key), group="phlo")]
        return _loaded_days(events, since)

    late_days: dict[str, list[str]] = {}
    for key in keys:
        partitions = by_key[key].partitions
        if partitions is None:
            continue
        for day in missed_partition_keys(partitions, schedule, slot, zone, loaded(key), days):
            late_days.setdefault(day, []).append(key)
    missed = with_readers(late_days, assets, loaded)
    upstream = {spec.key: {dep for dep in spec.deps if dep in by_key} for spec in assets}
    late_keys = {key for late in missed.values() for key in late}
    first = built_before(late_keys, keys, assets)
    runs = plan(first, list(assets), dict(dag_ids), [None])
    runs += [
        run
        for day, late in missed.items()
        for run in plan(late, list(assets), dict(dag_ids), [day])
    ]
    if runs:
        logger.info("airflow_missed_days_found", cron=cron, days=list(missed))
    triggers: list[dict[str, Any]] = []
    earlier: set[str] = set()
    for run in runs:
        read = reachable(set(run.assets), upstream) - set(run.assets)
        triggers.append(trigger(cron, run, slot, sorted(read & earlier)))
        earlier.update(run.assets)
    Variable.set(remembered, newest)
    return triggers


def trigger_missed_day(
    _cron: str, run: Any, slot: datetime, _after: Sequence[str] = ()
) -> dict[str, Any]:
    """The run of the asset's own DAG that loads the day, or that goes before the days.

    Airflow starts these one after the other, so none has to wait by itself.
    """
    conf: dict[str, Any] = {"tags": {"phlo/trigger": "cron"}, "assets": list(run.assets)}
    if run.partition:
        conf["partition"] = run.partition
    return {
        "trigger_dag_id": run.dag_id,
        "trigger_run_id": f"missed__{run.partition or 'first'}__{slot.isoformat()}",
        "conf": conf,
    }


def add_tasks(
    dag: Any,
    cron: str,
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    dag_ids: Mapping[str, str],
    *,
    plan: Plan,
    trigger: Trigger = trigger_missed_day,
    wait: bool = True,
) -> Any:
    """Add the tasks to a cron DAG; returns the one its runs follow, or None without daily assets.

    ``plan`` says which DAG runs build which assets for a day, and ``trigger``
    how one of them is started.
    """
    from airflow.providers.standard.operators.empty import EmptyOperator
    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
    from airflow.sdk import Asset
    from phlo.orchestrators.asset_selection import resolve_selection

    by_key = {spec.key: spec for spec in assets}
    ordered = resolve_selection(",".join(keys), list(assets))
    daily = [key for key in ordered if by_key[key].partitions is not None]
    if not daily or not catches_up():
        return None
    find = PythonOperator(
        task_id=FIND_TASK,
        python_callable=functools.partial(
            missed_runs, cron, ordered, assets, dag_ids, plan=plan, trigger=trigger
        ),
        # What lets the task read the assets' history.
        inlets=[
            Asset(name=key, uri=naming.asset_uri(key), group="phlo")
            for key in [*daily, *daily_readers(daily, assets)]
        ],
        on_failure_callback=alerting.task_failed,
        dag=dag,
    )
    load = TriggerDagRunOperator.partial(
        task_id=LOAD_TASK,
        wait_for_completion=wait,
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
