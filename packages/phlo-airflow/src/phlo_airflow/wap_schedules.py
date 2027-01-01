"""Cron and watch on Airflow when write-audit-publish is enabled.

A WAP run must belong to a launch that phlo prepared (staging ref, sealed
manifest, launch tags). Under WAP a cron or a watched change therefore starts
a batch DAG instead of the asset DAGs themselves:

* ``start_batch`` prepares the launch, as ``phlo run`` does, and
  hands each asset DAG run its conf (launch tags, partition) and run ID;
* one ``TriggerDagRunOperator`` per asset DAG, upstream first, each waiting
  for its run before the next starts;
* ``finish_batch`` records the runs that started, so promotion can judge the
  batch and publish it as one commit.

Assets sharing a cron form one ``phlo_wap_cron_<hash>`` DAG; a watched asset's
``phlo_watch_<key>`` DAG launches it and its ``with_assets``. The batch's
logical run ID derives from its trigger (the DAG and tick, or the DAG and the
source's change key), so a cleared or repeated trigger finds the existing
report and starts nothing. The schedule or sensor is recorded as the
publication's author.
"""

from __future__ import annotations

import functools
import hashlib
import json
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, cast

from phlo.capabilities.specs import AssetSpec
from phlo.logging import get_logger

from phlo_airflow import naming
from phlo_airflow.timetables import run_moment

logger = get_logger(__name__)

START_TASK = "start_batch"
FINISH_TASK = "finish_batch"
SCHEDULE_NAME_TAG = "phlo/schedule_name"
SENSOR_NAME_TAG = "phlo/sensor_name"
TRIGGER_TAG = "phlo/trigger"
# How long each run of a scheduled batch may take before the batch counts as
# abandoned (as ``phlo run --timeout``'s default).
RUN_TIMEOUT_SECONDS = 6 * 3600.0
# How often a batch waiting behind an earlier run of its assets looks again.
QUEUE_POLL_SECONDS = 15.0
QUEUE_POLL_MAX_SECONDS = 120.0
_KIND_TAG = {"cron": SCHEDULE_NAME_TAG, "watch": SENSOR_NAME_TAG}


def logical_run_id(kind: str, name: str, occurrence: str) -> str:
    """The batch's logical run ID: one per trigger occurrence."""
    digest = hashlib.sha256("\0".join((kind, name, occurrence)).encode()).hexdigest()[:20]
    return f"airflow-{digest}"


# How often one trigger is launched when nothing of the launch before it ran.
LAUNCH_ATTEMPTS = 5


def _latest_attempt(kind: str, name: str, occurrence: str) -> tuple[str, dict[str, Any] | None]:
    """The launch of a trigger that counts now, and its report when it has one.

    A launch that ended before any of its runs started built nothing, so the
    trigger goes on to another, with a report and staging branch of its own.
    """
    from phlo.orchestrators.wap.launch import _evidence

    evidence = _evidence()
    logical = logical_run_id(kind, name, occurrence)
    report = evidence.read_report(logical)
    for attempt in range(2, LAUNCH_ATTEMPTS + 1):
        if report is None or report.get("failure_reason") not in _NOTHING_RAN:
            break
        logical = logical_run_id(kind, name, f"{occurrence}#{attempt}")
        report = evidence.read_report(logical)
    return logical, report


# Why a launch ended, when that was before its runs: it was overtaken while it
# prepared, or its task died then.
_NOTHING_RAN = frozenset({"launch_rejected", "launch_abandoned"})


def _occurrence(kind: str, context: Mapping[str, Any]) -> str:
    if kind == "watch":
        change = context["ti"].xcom_pull(task_ids="source_changed")
        if change:
            return str(change)
    return run_moment(context).isoformat()


def start_batch(
    kind: str,
    name: str,
    runs: Sequence[tuple[str, list[str], bool]],
    partitions: Mapping[str, Any],
    watched_asset: str | None = None,
    **context: Any,
) -> dict[str, Any]:
    """Prepare the WAP launch and each asset DAG run's conf and run ID.

    ``runs`` is the batch's plan: (DAG id, asset keys, whether partitioned).
    Partitioned runs build the newest complete partition at the trigger.
    Runs that write the same table cannot both publish, so the batch first
    waits until earlier runs of its assets have settled (see
    ``phlo.orchestrators.wap.serial``) and prepares its launch after them.
    A watched source's change is recorded only once its launch is prepared,
    so a change whose launch failed is seen again on the next poll. A batch that
    another launch of its assets overtook while it prepared goes back in line.
    """
    from airflow.sdk.exceptions import AirflowSkipException
    from phlo.orchestrators.wap.serial import (
        StartOvertaken,
        holding_place,
        project_launch_queue,
    )

    from phlo_airflow import wap
    from phlo_airflow.runtime import scheduled_partition_key

    occurrence = _occurrence(kind, context)
    logical, existing = _latest_attempt(kind, name, occurrence)
    if existing:
        if existing.get("status") == "branch_created":
            # Its task died, or still prepares it. If nothing comes of it, the
            # change is launched again once its report says so.
            raise AirflowSkipException(f"{logical} is being prepared.")
        _remember(watched_asset, occurrence)
        raise AirflowSkipException(
            f"{logical} was already launched ({existing.get('status') or 'unknown'})."
        )
    assets = [key for _, keys, _ in runs for key in keys]
    tags = {_KIND_TAG[kind]: name, TRIGGER_TAG: kind}
    moment = run_moment(context)
    partition_keys = {
        # A run's partitioned assets share one partitioning; its first key
        # may be an unpartitioned asset in the same run.
        str(index): scheduled_partition_key(
            next(partitions[key] for key in keys if partitions.get(key) is not None), moment
        )
        for index, (_, keys, partitioned) in enumerate(runs)
        if partitioned
    }
    queue = project_launch_queue()
    while True:
        queued = queue.enqueue(
            logical,
            assets,
            build=json.dumps(partition_keys, sort_keys=True) if partition_keys else None,
            # This task launches it: if the task dies, the launch leaves the line.
            held=True,
        )
        if queued.logical_run_id != logical:
            # The waiting launch may still fail or read the source before this
            # change: it is seen again until a launch that covers it is prepared.
            raise AirflowSkipException(
                f"{queued.logical_run_id} is already waiting to build the same assets; "
                "this trigger joins it."
            )
        launched = logical
        try:
            with holding_place(queue, logical):
                _wait_for_earlier_runs(queue, queued, RUN_TIMEOUT_SECONDS * len(runs))
                batch = wap.start_batch(
                    assets,
                    logical_run_id=logical,
                    tags=tags,
                    run_timeout=RUN_TIMEOUT_SECONDS * len(runs),
                )
                queue.confirm_start(logical)
            break
        except StartOvertaken:
            logical, existing = _latest_attempt(kind, name, occurrence)
            if existing or logical == launched:
                raise
            logger.warning("airflow_wap_batch_overtaken", logical_run_id=launched, next=logical)
        finally:
            # Only its own place: another task may be in line with the next attempt.
            queue.dequeue(launched)
    _remember(watched_asset, occurrence)
    confs: dict[str, Any] = {}
    run_ids: dict[str, str] = {}
    for index, (dag_id, keys, _) in enumerate(runs):
        # A group DAG builds only the batch's assets of its group.
        conf: dict[str, Any] = {"tags": batch.tags, "assets": list(keys)}
        if partition_keys.get(str(index)):
            conf["partition"] = partition_keys[str(index)]
        confs[str(index)] = conf
        run_ids[str(index)] = f"{batch.batch_id}__{index}_{dag_id}"
    logger.info(
        "airflow_wap_scheduled_batch_started",
        kind=kind,
        name=name,
        logical_run_id=logical,
        branch=batch.launch.branch,
        assets=assets,
    )
    return {
        "batch_id": batch.batch_id,
        "logical_run_id": logical,
        "branch": batch.launch.branch,
        "confs": confs,
        "run_ids": run_ids,
        "dag_ids": {str(index): dag_id for index, (dag_id, _, _) in enumerate(runs)},
    }


def request_missed_day(
    cron: str, run: Any, slot: datetime, after: Sequence[str] = ()
) -> dict[str, Any]:
    """Queue a staged launch of a day that a schedule missed, and return the run that starts it.

    It waits until the launches of ``after``, which it reads, are published.
    """
    from phlo.orchestrators.wap.serial import project_launch_queue, request_launch

    name = naming.wap_cron_dag_id(cron)
    queued = request_launch(
        project_launch_queue(),
        assets=run.assets,
        requested_by=name,
        request_id=f"{slot.isoformat()}:{run.dag_id}:{run.partition}",
        partition_key=run.partition,
        partitioned_keys=run.assets if run.partition else (),
        after=after,
        tags={SCHEDULE_NAME_TAG: name},
    )
    return {
        "trigger_dag_id": naming.REQUESTS_DAG_ID,
        "trigger_run_id": naming.request_dag_run_id(queued.logical_run_id),
        "conf": {"logical_run_id": queued.logical_run_id},
    }


def start_request(
    assets: Sequence[AssetSpec], dag_ids: Mapping[str, str], **context: Any
) -> dict[str, Any]:
    """Prepare a WAP launch asked for through the API, as ``phlo run`` would.

    The API queued it (``phlo.orchestrators.wap.serial.request_launch``) and
    started this run with its logical run ID. The run takes the launch over,
    waits until no earlier run of its assets is unsettled, prepares it and
    hands its one asset DAG run the launch's conf and run ID.
    """
    from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
    from phlo.orchestrators.wap.launch import _evidence
    from phlo.orchestrators.wap.serial import (
        REQUESTED_LAUNCH_KIND,
        holding_place,
        project_launch_queue,
        record_failed_request,
    )

    from phlo_airflow import wap
    from phlo_airflow.runs import plan_runs

    conf = getattr(context.get("dag_run"), "conf", None) or {}
    logical = str(conf.get("logical_run_id") or "")
    queue = project_launch_queue()
    # Check the record is a request before taking it over: a cron, watch or
    # manual launch named here belongs to its own launcher and is left alone.
    found = queue.get(logical) if logical else None
    is_request = found is not None and found.launch.get("kind") == REQUESTED_LAUNCH_KIND
    queued = queue.hold(logical) if is_request else None
    if queued is None:
        existing = _evidence().read_report(logical) if logical else None
        if existing:
            raise AirflowSkipException(
                f"{logical} was already launched ({existing.get('status') or 'unknown'})."
            )
        if found is None and logical.startswith(f"{REQUESTED_LAUNCH_KIND}-"):
            # Nothing else will give this request an outcome.
            record_failed_request(
                logical, RuntimeError("its queue record was gone when the request ran")
            )
        raise AirflowFailException(
            f"No write-audit-publish request is queued as {logical!r}; nothing was launched."
        )
    launch = queued.launch
    partition = launch.get("partition_key")
    # Only the run that wins the claim owns the record and removes it. Any
    # other run leaves it alone: once its holder stops, it leaves the line
    # within ``WAITER_STALE_AFTER``.
    owned = False
    try:
        runs = plan_runs(list(queued.assets), assets, dict(dag_ids), [partition])
        if len(runs) != 1:
            # The API asks for one DAG's assets at a time; never publish part of a request.
            raise AirflowFailException(
                f"{logical} needs {len(runs)} DAG runs; requested launches run one DAG. "
                "Nothing was launched."
            )
        [run] = runs
        tags = {str(k): str(v) for k, v in (launch.get("tags") or {}).items()}
        with holding_place(queue, logical):
            # A backfill queues every partition at once: allow a run's time
            # for each launch ahead in line, not one in all.
            _wait_for_earlier_runs(queue, queued, RUN_TIMEOUT_SECONDS, per_blocker=True)
            with queue.claim(logical) as claimed:
                if not claimed or _evidence().read_report(logical):
                    raise AirflowSkipException(f"{logical} is being launched by another run.")
                owned = True
                batch = wap.start_batch(
                    list(queued.assets),
                    environment=launch.get("environment"),
                    logical_run_id=logical,
                    tags={**tags, TRIGGER_TAG: naming.REQUEST_TRIGGER},
                    run_timeout=RUN_TIMEOUT_SECONDS,
                )
                queue.confirm_start(logical)
    except AirflowSkipException:
        raise
    except BaseException as exc:
        # Nothing asks again for an API request: give it a visible outcome.
        record_failed_request(logical, exc)
        raise
    finally:
        if owned:
            queue.dequeue(logical)
    run_conf: dict[str, Any] = {"tags": batch.tags, "assets": list(run.assets)}
    if run.partition:
        run_conf["partition"] = run.partition
    logger.info(
        "airflow_wap_request_started",
        logical_run_id=logical,
        branch=batch.launch.branch,
        dag_id=run.dag_id,
    )
    return {
        "batch_id": batch.batch_id,
        "logical_run_id": logical,
        "branch": batch.launch.branch,
        "confs": {"0": run_conf},
        "run_ids": {"0": f"{batch.batch_id}__0_{run.dag_id}"},
        "dag_ids": {"0": run.dag_id},
    }


def requests_dag(dag: Any, *, assets: Sequence[AssetSpec], dag_ids: Mapping[str, str]) -> Any:
    """Add the tasks that start one requested WAP launch: start, its DAG run, finish."""
    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator

    start = PythonOperator(
        task_id=START_TASK,
        python_callable=functools.partial(start_request, list(assets), dict(dag_ids)),
        retries=0,
        dag=dag,
    )
    pull = f"ti.xcom_pull(task_ids='{START_TASK}')"
    trigger = TriggerDagRunOperator(
        task_id="run",
        trigger_dag_id=f"{{{{ {pull}['dag_ids']['0'] }}}}",
        trigger_run_id=f"{{{{ {pull}['run_ids']['0'] }}}}",
        conf=cast("dict[str, Any]", f"{{{{ {pull}['confs']['0'] | tojson }}}}"),
        # The asset DAG run is the batch; promotion follows it once recorded.
        wait_for_completion=False,
        dag=dag,
    )
    finish = PythonOperator(
        task_id=FINISH_TASK,
        python_callable=finish_batch,
        trigger_rule="all_done",
        retries=2,
        dag=dag,
    )
    start >> trigger >> finish
    return dag


SWEEP_DAG_ID = "phlo_wap_request_sweep"
# A request the API queued but could not start (Airflow restarting, the
# request cut off part way through a large backfill) is started by the sweep
# once it has waited this long with no run of its own.
SWEEP_GRACE_SECONDS = 300.0


def unstarted_requests(**_context: Any) -> list[dict[str, Any]]:
    """Requested launches still queued with no ``phlo_wap_requests`` run.

    Returns one trigger per launch for the sweep's mapped start task. Dagster's
    queued-launch sensor does the same; without it, a request whose start was
    lost would hold its assets until the queue's stale bound.
    """
    from phlo.orchestrators.wap.launch import _evidence
    from phlo.orchestrators.wap.serial import (
        REQUESTED_LAUNCH_KIND,
        drop_stale_launches,
        project_launch_queue,
        record_failed_request,
    )

    from phlo_airflow import wap

    api = wap.TaskSdkApi()
    evidence = _evidence()
    queue = project_launch_queue()
    # Past the queue's stale bound a request is no longer started late: it
    # leaves the line, as the Dagster sensor drops it.
    drop_stale_launches(queue)
    now = datetime.now(UTC)
    triggers: list[dict[str, Any]] = []
    for queued in queue.queued():
        if queued.launch.get("kind") != REQUESTED_LAUNCH_KIND or queued.held:
            continue  # Not a request, or its run is waiting in line right now.
        if (now - queued.queued_at).total_seconds() < SWEEP_GRACE_SECONDS:
            continue  # The API is most likely still starting it.
        if evidence.read_report(queued.logical_run_id) is not None:
            # Prepared or given an outcome, but its run died before removing
            # the record: it no longer waits for anything.
            queue.dequeue(queued.logical_run_id)
            continue
        run_id = naming.request_dag_run_id(queued.logical_run_id)
        state = api.dag_run_state(naming.REQUESTS_DAG_ID, run_id)
        if state in {"queued", "running"}:
            # Waiting for the DAG's active-run limit (a long backfill): still
            # wanted, so it must not lapse before its run starts.
            queue.keep_waiting(queued.logical_run_id)
            continue
        if state == "failed":
            # Its run died before taking the launch over (killed, say): give
            # the request a visible outcome and free its assets.
            record_failed_request(
                queued.logical_run_id,
                RuntimeError(
                    f"its {naming.REQUESTS_DAG_ID} run {run_id} failed before preparing it"
                ),
            )
            queue.dequeue(queued.logical_run_id)
            continue
        if state is not None:
            continue  # Succeeded: its finish task records the outcome.
        triggers.append(
            {"trigger_run_id": run_id, "conf": {"logical_run_id": queued.logical_run_id}}
        )
    if triggers:
        logger.info("airflow_wap_requests_swept", count=len(triggers))
    return triggers


def sweep_dag(dag: Any) -> Any:
    """Add the tasks that start requested launches whose start was lost."""
    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator

    find = PythonOperator(task_id="find", python_callable=unstarted_requests, dag=dag)
    TriggerDagRunOperator.partial(
        task_id="start",
        trigger_dag_id=naming.REQUESTS_DAG_ID,
        wait_for_completion=False,
        # Started meanwhile by the API: one run per request, never two.
        skip_when_already_exists=True,
        dag=dag,
    ).expand_kwargs(find.output)
    return dag


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _wait_for_earlier_runs(
    queue: Any,
    place: Any,
    timeout_seconds: float,
    *,
    per_blocker: bool = False,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> None:
    """Hold the batch until no earlier run of its assets is unsettled, then mark it starting.

    ``per_blocker`` allows ``timeout_seconds`` for each launch ahead in line
    when it starts waiting. Each poll reads the queue once; a launch far back
    in a long line polls less often, so many waiters do not rescan the queue
    every few seconds.
    """
    from airflow.sdk.exceptions import AirflowFailException

    sleep = sleep or _sleep
    clock = clock or time.monotonic
    started = clock()
    deadline: float | None = None
    logged: list[str] = []
    logical = place.logical_run_id
    while True:
        place = queue.keep_place(place)
        blockers = queue.line().blockers(place) or queue.start(place)
        if not blockers:
            return
        if deadline is None:
            deadline = started + timeout_seconds * (max(1, len(blockers)) if per_blocker else 1)
        if blockers != logged:
            logger.info("airflow_wap_batch_waiting", logical_run_id=logical, waiting_for=blockers)
            logged = blockers
        if clock() >= deadline:
            raise AirflowFailException(
                f"{logical} waited too long for earlier runs of its assets: {', '.join(blockers)}."
            )
        sleep(min(QUEUE_POLL_MAX_SECONDS, QUEUE_POLL_SECONDS * max(1, len(blockers) // 8)))


def _remember(watched_asset: str | None, change: str) -> None:
    if watched_asset is not None:
        from phlo_airflow import alerting

        alerting.remember_watch_change(watched_asset, change)


def finish_batch(**context: Any) -> None:
    """Record the runs the batch started; promotion judges the batch from them.

    The batch DAG run fails when preparing the launch or any asset run failed,
    so a failed trigger shows as failed in Airflow, not hidden behind this
    task's success.
    """
    from airflow.sdk.exceptions import AirflowFailException

    from phlo_airflow import wap

    api = wap.TaskSdkApi()
    dag_run = context.get("dag_run")
    states = api.task_states(str(getattr(dag_run, "dag_id", "")), str(context.get("run_id")))
    started = context["ti"].xcom_pull(task_ids=START_TASK)
    if isinstance(started, dict):
        runs = []
        for index, run_id in sorted(started["run_ids"].items(), key=lambda item: int(item[0])):
            dag_id = started["dag_ids"][index]
            # A run whose trigger never fired does not exist; only started runs
            # count. Its trigger task succeeding proves it started even when
            # Airflow cannot say its state right now.
            triggered = any(states.get(task) == "success" for task in ("run", f"run__{dag_id}"))
            if triggered or api.dag_run_state(dag_id, run_id) is not None:
                runs.append((dag_id, run_id))
        # A planned run that never started means the selection did not all
        # run: the batch must not publish the part that did.
        wap.record_batch_runs(
            started["logical_run_id"], runs, complete=len(runs) == len(started["run_ids"])
        )
        logger.info(
            "airflow_wap_scheduled_batch_finished",
            logical_run_id=started["logical_run_id"],
            runs=len(runs),
        )
    elif (
        getattr(dag_run, "dag_id", None) == naming.REQUESTS_DAG_ID
        and states.get(START_TASK) != "skipped"
    ):
        # Skipped: launched, or being launched, by another run of the request.
        _record_request_that_never_started(getattr(dag_run, "conf", None) or {})
    failed = sorted(
        task for task, state in states.items() if state in {"failed", "upstream_failed"}
    )
    if failed:
        raise AirflowFailException(
            f"The WAP batch did not run cleanly: {', '.join(failed)} failed."
        )


def _record_request_that_never_started(conf: Mapping[str, Any]) -> None:
    """Give a request whose start task died (killed, timed out) an outcome.

    Its start task left no result, and may have died holding the queue record,
    which then lapses: without this, the request would end with no report.
    """
    from phlo.orchestrators.wap.launch import _evidence
    from phlo.orchestrators.wap.serial import REQUESTED_LAUNCH_KIND, record_failed_request

    from phlo_airflow import wap

    logical = str(conf.get("logical_run_id") or "")
    if not logical.startswith(f"{REQUESTED_LAUNCH_KIND}-"):
        return
    report = _evidence().read_report(logical)
    if report is None:
        record_failed_request(logical, RuntimeError("its start task ended without preparing it"))
    elif "airflow_batch_runs" not in report and report.get("status") == "launched":
        # Prepared, then died before handing over its run: no run started, so
        # it settles as failed now rather than at the batch's deadline.
        wap.record_batch_runs(logical, [], complete=False)


def batch_dag(
    dag: Any,
    *,
    kind: str,
    keys: Sequence[str],
    assets: Sequence[AssetSpec],
    dag_ids: Mapping[str, str],
    upstream: Any = None,
    watched_asset: str | None = None,
) -> Any:
    """Add the batch's tasks to ``dag``: start, one trigger per asset DAG, finish."""
    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
    from phlo.orchestrators.asset_selection import resolve_selection

    from phlo_airflow.runs import plan_runs

    ordered = resolve_selection(",".join(keys), assets)
    by_key = {spec.key: spec for spec in assets}
    planned = plan_runs(ordered, assets, dict(dag_ids), [None])
    runs = [
        (run.dag_id, run.assets, any(by_key[key].partitions is not None for key in run.assets))
        for run in planned
    ]
    start = PythonOperator(
        task_id=START_TASK,
        python_callable=functools.partial(
            start_batch,
            kind,
            dag.dag_id,
            runs,
            {spec.key: spec.partitions for spec in assets},
            watched_asset,
        ),
        retries=0,
        dag=dag,
    )
    if upstream is not None:
        upstream >> start
    previous = start
    pull = f"ti.xcom_pull(task_ids='{START_TASK}')"
    for index, (dag_id, _, _) in enumerate(runs):
        trigger = TriggerDagRunOperator(
            task_id=f"run__{dag_id}",
            trigger_dag_id=dag_id,
            trigger_run_id=f"{{{{ {pull}['run_ids']['{index}'] }}}}",
            # A template rendering to JSON: the operator parses a string conf at run time.
            conf=cast("dict[str, Any]", f"{{{{ {pull}['confs']['{index}'] | tojson }}}}"),
            wait_for_completion=True,
            poke_interval=10,
            dag=dag,
        )
        previous >> trigger
        previous = trigger
    finish = PythonOperator(
        task_id=FINISH_TASK,
        python_callable=finish_batch,
        trigger_rule="all_done",
        retries=2,
        dag=dag,
    )
    previous >> finish
    return dag
