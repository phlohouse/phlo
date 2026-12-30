"""phlo's own scheduled jobs on Airflow: alerts, freshness and retention.

On Dagster these are sensors and jobs in the daemon. Here each is a DAG that
exists only when the project opts in, exactly as there:

* ``phlo_platform_alerts`` (with an ``alerts:`` setting): every minute, sends
  what installed alert sources report (held approvals, service health) and a
  ``check_failed`` alert for each asset past its ``freshness`` window or its
  scheduled time;
* ``phlo_platform_retention`` (with any ``retention`` policy): daily, deletes
  rows past each table's window through the table store that can;
* ``phlo_platform_tidy`` (with ``schedules.tidy``): joins every table's small
  files and deletes its old versions;
* ``phlo_platform_heartbeat`` (with ``schedules.heartbeat``): every 5 minutes,
  tells an outside service that schedules run;
* ``phlo_platform_wap`` (with ``wap.enabled``): every minute, publishes staged
  ``phlo run`` batches whose runs succeeded and whose blocking checks
  passed, holding ``approve=`` assets for a person;
* ``phlo_platform_wap_cleanup`` (with ``wap.enabled``): hourly, removes staging
  branches and candidate snapshots past retention.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger
from phlo.orchestrators.platform_jobs import (
    HEARTBEAT_SECONDS,
    enforce_retention,
    freshness_events,
    heartbeat_enabled,
    send_heartbeat,
    tidy_cron,
    tidy_tables,
)

from phlo_airflow import alerting, naming

if TYPE_CHECKING:
    from collections.abc import Collection

    from phlo.capabilities.alerts import AlertEvent
    from phlo.capabilities.specs import AssetSpec

logger = get_logger(__name__)

ALERTS_DAG = naming.platform_dag_id("alerts")
HEARTBEAT_DAG = naming.platform_dag_id("heartbeat")
TIDY_DAG = naming.platform_dag_id("tidy")
RETENTION_DAG = naming.platform_dag_id("retention")
# Daily, off the hour so it does not queue behind midnight ingestion runs.
RETENTION_CRON = "17 3 * * *"
WAP_DAG = naming.platform_dag_id("wap")
WAP_CLEANUP_DAG = naming.platform_dag_id("wap_cleanup")
_WAP_CURSOR_VARIABLE = "phlo_wap_promotion_cursor"
_SOURCE_STATE_VARIABLE = "phlo_alert_source_state"
_STALE_SENT_VARIABLE = "phlo_alert_stale_sent"
_AWAKE_VARIABLE = "phlo_alerts_awake"
# The alerts DAG runs every minute; after a longer silence Airflow was off.
_SILENCE = timedelta(minutes=10)


def _awake_since(now: datetime) -> datetime:
    """Since when this DAG has run without a break, so after one nothing is late at once."""
    from airflow.sdk import Variable

    seen = Variable.get(_AWAKE_VARIABLE, default=None, deserialize_json=True) or {}
    since = now
    if seen and now - datetime.fromisoformat(seen["last"]) <= _SILENCE:
        since = datetime.fromisoformat(seen["since"])
    Variable.set(
        _AWAKE_VARIABLE,
        {"since": since.isoformat(), "last": now.isoformat()},
        serialize_json=True,
    )
    return since


def _paused_dags() -> set[str]:
    """The DAGs that a person paused; none when Airflow does not say, so alerts still go out."""
    import asyncio

    from phlo.capabilities.orchestrator_reads import (
        OrchestratorActionRefused,
        OrchestratorInvalid,
        OrchestratorUnavailable,
    )

    from phlo_airflow.read_model import AirflowReadModel

    try:
        return asyncio.run(AirflowReadModel().paused_dags())
    except (OrchestratorActionRefused, OrchestratorInvalid, OrchestratorUnavailable):
        logger.warning("airflow_paused_dags_unreadable", exc_info=True)
        return set()


def _without_paused(late: list[AlertEvent], assets: list[AssetSpec]) -> list[AlertEvent]:
    """Leave out tables that are late only because somebody paused their schedule."""
    scheduled = {event.subject for event in late if "cron" in event.details}
    paused = _paused_dags() if scheduled else set()
    if not paused:
        return late
    dag_ids = naming.asset_dag_ids(assets)
    stopped = {
        spec.key
        for spec in assets
        if spec.key in scheduled
        and spec.run is not None
        and spec.run.cron is not None
        and paused
        & {
            dag_ids[spec.key],
            naming.cron_dag_id(spec.run.cron),
            naming.wap_cron_dag_id(spec.run.cron),
        }
    }
    return [event for event in late if event.subject not in stopped]


def send_alerts(assets: list[AssetSpec]) -> int:
    """One tick of the alerts DAG; the state advances only once the events are taken."""
    from airflow.sdk import Variable
    from phlo.alerts import collect_source_events, deliver, deliver_waiting

    deliver_waiting()
    state = Variable.get(_SOURCE_STATE_VARIABLE, default=None, deserialize_json=True) or {}
    events, next_state = collect_source_events(state)
    now = datetime.now(UTC)
    late = freshness_events(assets, now, alerting.last_materialized, awake_since=_awake_since(now))
    late = _without_paused(late, assets)
    already = set(Variable.get(_STALE_SENT_VARIABLE, default=None, deserialize_json=True) or [])
    # One freshness alert per stale spell, not one a minute.
    events.extend(event for event in late if event.key not in already)
    deliver(events)
    Variable.set(_SOURCE_STATE_VARIABLE, next_state, serialize_json=True)
    Variable.set(_STALE_SENT_VARIABLE, [event.key for event in late], serialize_json=True)
    return len(events)


def promote_wap(assets: list[AssetSpec], dag_ids: Collection[str] | None = None) -> str | None:
    """One promotion tick; the cursor advances only after the scan finished.

    ``dag_ids`` are the project's DAGs: a batch that needs another one never ends by itself.
    """
    from airflow.sdk import Variable
    from phlo.orchestrators.wap import promotion

    from phlo_airflow import wap

    cursor = Variable.get(_WAP_CURSOR_VARIABLE, default=None)
    next_cursor = promotion.promote_wap_runs(
        wap.AirflowWapRunStore(dag_ids=dag_ids),
        cursor=cursor,
        approval_policy=promotion.approval_policy(wap.approval_assets(assets)),
        asset_tags={spec.key: dict(spec.tags or {}) for spec in assets},
    )
    if next_cursor and next_cursor != cursor:
        Variable.set(_WAP_CURSOR_VARIABLE, next_cursor)
    return next_cursor


def clean_wap_refs() -> dict[str, str | None]:
    """Remove staging branches and candidate snapshots past retention."""
    from phlo.orchestrators.wap import promotion

    from phlo_airflow import wap

    store = wap.AirflowWapRunStore()
    return {
        "branches": promotion.cleanup_wap_branches(store),
        "candidates": promotion.cleanup_wap_candidates(store),
    }


def _platform_dag(dag_id: str, schedule: Any, description: str) -> Any:
    from airflow.sdk import DAG

    from phlo_airflow.timetables import START_DATE

    return DAG(
        dag_id,
        schedule=schedule,
        start_date=START_DATE,
        catchup=False,
        max_active_runs=1,
        is_paused_upon_creation=False,
        description=description,
        tags=[naming.TAG, "platform"],
        auto_register=False,
    )


def platform_dags(assets: list[AssetSpec], dag_ids: Collection[str] | None = None) -> list[Any]:
    """The platform DAGs this project opted into."""
    import functools

    from airflow.providers.standard.operators.python import PythonOperator
    from phlo.alerts import alerts_enabled
    from phlo.retention import collect_policies

    from phlo_airflow import wap
    from phlo_airflow.timetables import cron_timetable

    dags: list[Any] = []
    if alerts_enabled():
        dag = _platform_dag(
            ALERTS_DAG,
            timedelta(minutes=1),
            "Sends the alerts phlo.yaml asks for: alert sources and stale assets.",
        )
        PythonOperator(
            task_id="send_alerts",
            python_callable=functools.partial(send_alerts, assets),
            dag=dag,
        )
        dags.append(dag)
    if collect_policies():
        dag = _platform_dag(
            RETENTION_DAG,
            cron_timetable(RETENTION_CRON),
            "Deletes rows past each table's retention window.",
        )
        PythonOperator(
            task_id="enforce_retention",
            python_callable=enforce_retention,
            on_failure_callback=alerting.task_failed,
            dag=dag,
        )
        dags.append(dag)
    if tidy := tidy_cron():
        dag = _platform_dag(
            TIDY_DAG,
            cron_timetable(tidy),
            "Joins every table's small files and deletes its old versions.",
        )
        PythonOperator(
            task_id="tidy_tables",
            python_callable=tidy_tables,
            on_failure_callback=alerting.task_failed,
            dag=dag,
        )
        dags.append(dag)
    if heartbeat_enabled():
        dag = _platform_dag(
            HEARTBEAT_DAG,
            timedelta(seconds=HEARTBEAT_SECONDS),
            "Tells the address in schedules.heartbeat that schedules run.",
        )
        PythonOperator(task_id="send_heartbeat", python_callable=send_heartbeat, dag=dag)
        dags.append(dag)
    if wap.wap_enabled():
        dag = _platform_dag(
            WAP_DAG,
            timedelta(minutes=1),
            "Puts write-audit-publish data live once its checks passed.",
        )
        PythonOperator(
            task_id="promote",
            python_callable=functools.partial(promote_wap, assets, dag_ids),
            dag=dag,
        )
        dags.append(dag)
        dag = _platform_dag(
            WAP_CLEANUP_DAG,
            timedelta(hours=1),
            "Deletes old private copies of write-audit-publish runs.",
        )
        PythonOperator(task_id="clean_staging_refs", python_callable=clean_wap_refs, dag=dag)
        dags.append(dag)
    return dags
