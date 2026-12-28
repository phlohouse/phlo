"""Translate phlo capability specs into Airflow DAGs.

Mapping (ADR 0123):

* one asset -> one DAG (``phlo_<asset key>``) with a ``materialize`` task whose
  outlet is the asset's Airflow ``Asset``, so Airflow draws phlo's lineage;
* a provider group (one source landing several tables) -> one DAG and task;
* each declared asset check -> a task after ``materialize``; a failed blocking
  check fails the run;
* ``cron`` -> a cron trigger in the project's time zone; no cron -> the
  DAG runs only when launched (``phlo materialize``, the Observatory, Airflow).
  Assets on one cron that read each other are started in order by a
  ``phlo_cron_<hash>`` DAG instead, so a model waits for the load it reads;
* a day that such a schedule missed is loaded before today's
  (:mod:`phlo_airflow.catch_up`), so a cron with daily assets has a
  ``phlo_cron_<hash>`` DAG too;
* daily partitions -> the run's ``partition`` conf, else the newest complete day;
* retries, retry delay and ``max_runtime_seconds`` -> the task's own settings;
* ``watch`` -> a polling DAG that starts the asset's DAG (and ``with_assets``)
  when the source reports a change.

Under Write-Audit-Publish an asset run needs a prepared launch, so cron and
``watch`` start batch DAGs instead (:mod:`phlo_airflow.wap_schedules`): assets
sharing a cron form one ``phlo_wap_cron_<hash>`` DAG, and a watched asset's
DAG launches it and its ``with_assets``; each trigger is one WAP batch,
published as one commit.
"""

from __future__ import annotations

import functools
from collections.abc import Iterable, Mapping
from datetime import timedelta
from graphlib import TopologicalSorter
from typing import Any

from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, ResourceSpec
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.orchestrators.asset_schedules import WATCH_LIMIT_SECONDS
from phlo.orchestrators.asset_selection import reachable, resolve_selection
from phlo.orchestrators.grouping import group_asset_specs
from phlo.orchestrators.results import checks_by_asset

from phlo_airflow import (
    alerting,
    catch_up,
    descriptor,
    execution,
    naming,
    run_end,
    wap_schedules,
)
from phlo_airflow.runs import plan_runs
from phlo_airflow.runtime import CONF_DUE, CONF_TAGS
from phlo_airflow.timetables import START_DATE, cron_timetable

logger = get_logger(__name__)

DEFAULT_RETRY_DELAY_SECONDS = 30


def _schedule(spec: AssetSpec, *, started_elsewhere: bool) -> Any:
    if started_elsewhere or spec.run is None or not spec.run.cron:
        return None
    if spec.run.isolated_write is not None:
        return None
    return cron_timetable(spec.run.cron)


def _task_policy(spec: AssetSpec) -> dict[str, Any]:
    run = spec.run
    policy: dict[str, Any] = {"retries": 0}
    if run is None:
        return policy
    if run.max_retries:
        delay = run.retry_delay_seconds
        policy["retries"] = run.max_retries
        policy["retry_delay"] = timedelta(
            seconds=DEFAULT_RETRY_DELAY_SECONDS if delay is None else delay
        )
    if run.max_runtime_seconds:
        policy["execution_timeout"] = timedelta(seconds=run.max_runtime_seconds)
    return policy


def _dag(dag_id: str, *, schedule: Any, description: str | None, tags: Iterable[str]) -> Any:
    from airflow.sdk import DAG

    return DAG(
        dag_id,
        schedule=schedule,
        start_date=START_DATE,
        catchup=False,
        # One run at a time per asset: two runs writing one table would race.
        max_active_runs=1,
        is_paused_upon_creation=False,
        description=(description or "")[:500] or None,
        tags=sorted({naming.TAG, *[tag for tag in tags if tag]}),
        auto_register=False,
        # The run's result, once its last task is done, for phlo logs and the observer.
        on_success_callback=run_end.run_succeeded,
        on_failure_callback=run_end.run_failed,
    )


def _outlets(specs: Iterable[AssetSpec], dag_id: str, checks: list[AssetCheckSpec]) -> list[Any]:
    """Each asset's Airflow ``Asset``, carrying the spec's descriptor for readers."""
    from airflow.sdk import Asset

    return [
        Asset(
            name=spec.key,
            uri=naming.asset_uri(spec.key),
            group="phlo",
            extra=descriptor.asset_descriptor(
                spec,
                dag_id=dag_id,
                checks=[check for check in checks if check.asset_key == spec.key],
            ),
        )
        for spec in specs
    ]


def _check_tasks(
    dag: Any,
    upstream: Any,
    specs: Mapping[str, AssetSpec],
    checks: list[AssetCheckSpec],
    resources: Mapping[str, Any],
) -> None:
    from phlo_airflow.operators import PhloTask

    for check in checks:
        if check.fn is None:
            continue
        task = PhloTask(
            task_id=naming.check_task_id(check.asset_key, check.name),
            python_callable=functools.partial(
                execution.run_check, check, specs.get(check.asset_key), resources
            ),
            dag=dag,
            on_failure_callback=alerting.task_failed,
            # Alerts and Airflow show this in place of the id, which also holds the asset.
            task_display_name=f"{check.asset_key}: {check.name}",
            doc_md=check.description,
        )
        upstream >> task


def _asset_dag(
    spec: AssetSpec,
    checks: list[AssetCheckSpec],
    resources: Mapping[str, Any],
    *,
    started_elsewhere: bool,
) -> Any:
    from phlo_airflow.operators import PhloTask

    dag = _dag(
        naming.asset_dag_id(spec.key),
        schedule=_schedule(spec, started_elsewhere=started_elsewhere),
        description=spec.description,
        tags=[naming.ASSET_TAG, spec.group or "", *sorted(spec.kinds)],
    )
    materialize = PhloTask(
        task_id=naming.MATERIALIZE_TASK,
        python_callable=functools.partial(execution.run_asset, spec, resources),
        outlets=_outlets([spec], dag.dag_id, checks),
        dag=dag,
        on_failure_callback=alerting.task_failed,
        doc_md=spec.description,
        **_task_policy(spec),
    )
    _check_tasks(dag, materialize, {spec.key: spec}, checks, resources)
    return dag


def _group_dag(
    members: list[AssetSpec],
    checks: list[AssetCheckSpec],
    resources: Mapping[str, Any],
) -> Any:
    from phlo_airflow.operators import PhloTask

    first = members[0]
    assert first.run is not None and first.run.group is not None
    group = first.run.group
    keys = [spec.key for spec in members]
    dag = _dag(
        naming.group_dag_id(group.name, keys),
        schedule=None,
        description=f"Runs {', '.join(keys)} together ({group.name}).",
        tags=[naming.ASSET_TAG, first.group or "", *sorted(first.kinds)],
    )
    materialize = PhloTask(
        task_id=naming.MATERIALIZE_TASK,
        python_callable=functools.partial(execution.run_group, group, members, resources),
        outlets=_outlets(members, dag.dag_id, checks),
        dag=dag,
        on_failure_callback=alerting.task_failed,
    )
    _check_tasks(dag, materialize, {spec.key: spec for spec in members}, checks, resources)
    return dag


def _started_by(trigger: str) -> dict[str, Any]:
    """The conf of the runs that a schedule or watch starts one after another.

    All of them build the day that was newest when the first one was due, also
    those that only start after midnight.
    """
    return {
        CONF_TAGS: {"phlo/trigger": trigger},
        CONF_DUE: "{{ dag_run.run_after.isoformat() }}",
    }


def _watch_dag(
    spec: AssetSpec,
    dag_ids: Mapping[str, str],
    deps: Mapping[str, set[str]],
    assets: list[AssetSpec],
    *,
    wap_enabled: bool,
) -> Any:
    from airflow.providers.standard.operators.python import ShortCircuitOperator
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator

    assert spec.run is not None and spec.run.watch is not None
    watch = spec.run.watch
    dag = _dag(
        naming.watch_dag_id(spec.key),
        schedule=timedelta(seconds=watch.interval_seconds),
        description=f"Starts {spec.key} when its source changes.",
        tags=["watch", "wap"] if wap_enabled else ["watch"],
    )
    selected = [spec.key, *watch.with_assets]
    for key in selected:
        if key not in dag_ids:
            raise PhloConfigError(
                message=f"{spec.key} watches with {key}, which is not a phlo asset in this project."
            )
    # Under WAP the change key is the batch's identity, so the poll hands it on.
    poll = ShortCircuitOperator(
        task_id="source_changed",
        python_callable=(
            # Under WAP the batch records the change once its launch is prepared.
            functools.partial(alerting.watch_change, spec.key, watch.fn, remember=False)
            if wap_enabled
            else functools.partial(alerting.watch_changed, spec.key, watch.fn)
        ),
        # One look runs at a time, so one that hangs would be the last.
        execution_timeout=timedelta(seconds=WATCH_LIMIT_SECONDS),
        on_failure_callback=functools.partial(alerting.watch_unanswered, spec.key),
        dag=dag,
    )
    if wap_enabled:
        return wap_schedules.batch_dag(
            dag,
            kind="watch",
            keys=selected,
            assets=assets,
            dag_ids=dag_ids,
            upstream=poll,
            watched_asset=spec.key,
        )
    # The watched asset first, then the assets that follow it, in dependency order.
    order = [
        key
        for key in TopologicalSorter({key: deps.get(key, set()) for key in selected}).static_order()
        if key in selected
    ]
    previous = poll
    for key in order:
        trigger = TriggerDagRunOperator(
            task_id=f"run__{key}".replace("/", "_"),
            trigger_dag_id=dag_ids[key],
            conf=_started_by("watch"),
            wait_for_completion=True,
            poke_interval=10,
            dag=dag,
        )
        previous >> trigger
        previous = trigger
    return dag


def _by_cron(assets: Iterable[AssetSpec]) -> dict[str, list[str]]:
    by_cron: dict[str, list[str]] = {}
    for spec in assets:
        if spec.run and spec.run.cron and spec.run.isolated_write is None:
            by_cron.setdefault(spec.run.cron, []).append(spec.key)
    return dict(sorted(by_cron.items()))


def _ordered_crons(assets: list[AssetSpec]) -> dict[str, list[str]]:
    """The crons one DAG has to start.

    Some of their assets read each other, or are loaded by the day, and a day
    that was missed comes first.
    """
    daily = {spec.key for spec in assets if spec.partitions} if catch_up.catches_up() else set()
    return {
        cron: keys
        for cron, keys in _by_cron(assets).items()
        if daily & set(keys) or any(_upstream(assets, key) & set(keys) for key in keys)
    }


def _upstream(assets: Iterable[AssetSpec], key: str) -> set[str]:
    return reachable({key}, {spec.key: set(spec.deps) for spec in assets}) - {key}


def _cron_dag(
    cron: str, keys: list[str], assets: list[AssetSpec], dag_ids: Mapping[str, str]
) -> Any:
    """Start each asset's DAG once the DAGs it reads from succeeded, others side by side."""
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
    from phlo.config.project import project_timezone

    dag = _dag(
        naming.cron_dag_id(cron),
        schedule=cron_timetable(cron),
        description=f"Runs {', '.join(sorted(keys))} on {cron} ({project_timezone().key}), in order.",
        tags=["schedule"],
    )
    caught_up = catch_up.add_tasks(dag, cron, keys, assets, dag_ids, plan=plan_runs)
    started: dict[str, Any] = {}
    for key in resolve_selection(",".join(keys), assets):
        started[key] = TriggerDagRunOperator(
            task_id=f"run__{dag_ids[key]}",
            trigger_dag_id=dag_ids[key],
            conf=_started_by("cron"),
            wait_for_completion=True,
            poke_interval=10,
            dag=dag,
        )
        for earlier in _upstream(assets, key) & started.keys():
            started[earlier] >> started[key]
        if caught_up is not None:
            caught_up >> started[key]
    return dag


def _wap_cron_dags(assets: list[AssetSpec], dag_ids: Mapping[str, str]) -> list[Any]:
    """Under WAP, one batch DAG per cron: each tick is one WAP batch of its assets."""
    from phlo.config.project import project_timezone

    dags = []
    for cron, keys in _by_cron(assets).items():
        dag = _dag(
            naming.wap_cron_dag_id(cron),
            schedule=cron_timetable(cron),
            description=f"Runs {', '.join(sorted(keys))} as one WAP batch on {cron} ({project_timezone().key}).",
            tags=["schedule", "wap"],
        )
        dags.append(
            wap_schedules.batch_dag(
                dag,
                kind="cron",
                keys=keys,
                assets=assets,
                dag_ids=dag_ids,
                upstream=catch_up.add_tasks(
                    dag,
                    cron,
                    keys,
                    assets,
                    dag_ids,
                    plan=plan_runs,
                    trigger=wap_schedules.request_missed_day,
                    # Each launch waits in line, and today's batch behind them.
                    wait=False,
                ),
            )
        )
    return dags


def _wap_requests_dag(assets: list[AssetSpec], dag_ids: Mapping[str, str]) -> Any:
    """Under WAP, the DAG that starts launches asked for from the Observatory.

    Each run starts one queued launch (``wap_schedules.start_request``).
    Launches of different assets run side by side; the WAP queue keeps two
    runs of the same asset apart.
    """
    from airflow.sdk import DAG

    dag = DAG(
        wap_schedules.REQUESTS_DAG_ID,
        schedule=None,
        start_date=START_DATE,
        catchup=False,
        max_active_runs=16,
        is_paused_upon_creation=False,
        description="Starts Write-Audit-Publish runs asked for from the Observatory.",
        tags=sorted({naming.TAG, "wap"}),
        auto_register=False,
    )
    return wap_schedules.requests_dag(dag, assets=assets, dag_ids=dag_ids)


def _wap_request_sweep_dag() -> Any:
    """Under WAP, start requested launches whose start from the API was lost."""
    from airflow.sdk import DAG

    dag = DAG(
        wap_schedules.SWEEP_DAG_ID,
        schedule="*/5 * * * *",
        start_date=START_DATE,
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=False,
        description="Starts Observatory Write-Audit-Publish requests whose start was lost.",
        tags=sorted({naming.TAG, "wap"}),
        auto_register=False,
    )
    return wap_schedules.sweep_dag(dag)


def _add_dag(dags: dict[str, Any], dag: Any) -> None:
    """Add a DAG, refusing one whose ID another DAG already has.

    Asset DAG IDs come from asset keys, so an asset keyed like one of phlo's
    own DAGs (``wap_requests``, ``wap_cron_...``) would otherwise replace it
    without a word.
    """
    if dag.dag_id in dags:
        raise PhloConfigError(
            message=f"Two Airflow DAGs would be named {dag.dag_id}. "
            "Rename the asset whose key gives that DAG ID; phlo uses it for its own DAG."
        )
    dags[dag.dag_id] = dag


def build_dags(
    *,
    assets: Iterable[AssetSpec],
    checks: Iterable[AssetCheckSpec],
    resources: Iterable[ResourceSpec],
) -> dict[str, Any]:
    """Build every DAG for the given specs, keyed by DAG id."""
    from phlo.infrastructure import load_wap_config

    from phlo_airflow import platform

    asset_list = list(assets)
    check_list = list(checks)
    resource_map = {resource.name: resource.resource for resource in resources}
    wap_enabled = bool(load_wap_config().enabled)
    asset_checks = checks_by_asset(asset_list, check_list)

    dags: dict[str, Any] = {}
    dag_for_asset: dict[str, str] = {}
    ordered = {} if wap_enabled else _ordered_crons(asset_list)
    in_order = {key for keys in ordered.values() for key in keys}
    for members in group_asset_specs(asset_list):
        run = members[0].run
        if len(members) > 1 and run is not None and run.group is not None:
            member_checks = [c for spec in members for c in asset_checks.get(spec.key, [])]
            dag = _group_dag(members, member_checks, resource_map)
        else:
            spec = members[0]
            dag = _asset_dag(
                spec,
                asset_checks.get(spec.key, []),
                resource_map,
                started_elsewhere=wap_enabled or spec.key in in_order,
            )
        _add_dag(dags, dag)
        for spec in members:
            dag_for_asset[spec.key] = dag.dag_id

    for cron, keys in ordered.items():
        _add_dag(dags, _cron_dag(cron, keys, asset_list, dag_for_asset))
    deps = {spec.key: set(spec.deps) for spec in asset_list}
    for spec in asset_list:
        if spec.run and spec.run.watch and spec.run.isolated_write is None:
            dag = _watch_dag(spec, dag_for_asset, deps, asset_list, wap_enabled=wap_enabled)
            _add_dag(dags, dag)
    if wap_enabled:
        for dag in _wap_cron_dags(asset_list, dag_for_asset):
            _add_dag(dags, dag)
        dag = _wap_requests_dag(asset_list, dag_for_asset)
        _add_dag(dags, dag)
        _add_dag(dags, _wap_request_sweep_dag())

    for dag in platform.platform_dags(asset_list, frozenset(dags)):
        _add_dag(dags, dag)

    logger.debug(
        "airflow_dags_built",
        asset_count=len(asset_list),
        dag_count=len(dags),
    )
    return dags


def asset_dag_ids(assets: Iterable[AssetSpec]) -> dict[str, str]:
    """Which DAG runs each asset, as :func:`build_dags` names them."""
    result: dict[str, str] = {}
    for members in group_asset_specs(list(assets)):
        run = members[0].run
        if len(members) > 1 and run is not None and run.group is not None:
            dag_id = naming.group_dag_id(run.group.name, [spec.key for spec in members])
        else:
            dag_id = naming.asset_dag_id(members[0].key)
        for spec in members:
            result[spec.key] = dag_id
    return result
