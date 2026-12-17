"""phlo's own scheduled jobs on Airflow: alerts, freshness and retention.

On Dagster these are sensors and jobs in the daemon. Here each is a DAG that
exists only when the project opts in, exactly as there:

* ``phlo_platform_alerts`` (with an ``alerts:`` setting): every minute, sends
  what installed alert sources report (held approvals, service health) and a
  ``check_failed`` alert for each asset past its ``freshness`` window;
* ``phlo_platform_retention`` (with any ``retention`` policy): daily, deletes
  rows past each table's window through the table store that can;
* ``phlo_platform_wap`` (with ``wap.enabled``): every minute, publishes staged
  ``phlo materialize`` batches whose runs succeeded and whose blocking checks
  passed, holding ``approve=`` assets for a person;
* ``phlo_platform_wap_cleanup`` (with ``wap.enabled``): hourly, removes staging
  branches and candidate snapshots past retention.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from phlo.capabilities.alerts import AlertEvent
from phlo.capabilities.specs import AssetSpec
from phlo.logging import get_logger

from phlo_airflow import alerting, naming

logger = get_logger(__name__)

ALERTS_DAG = naming.platform_dag_id("alerts")
RETENTION_DAG = naming.platform_dag_id("retention")
# Daily, off the hour so it does not queue behind midnight ingestion runs.
RETENTION_CRON = "17 3 * * *"
WAP_DAG = naming.platform_dag_id("wap")
WAP_CLEANUP_DAG = naming.platform_dag_id("wap_cleanup")
_WAP_CURSOR_VARIABLE = "phlo_wap_promotion_cursor"
_SOURCE_STATE_VARIABLE = "phlo_alert_source_state"
_STALE_SENT_VARIABLE = "phlo_alert_stale_sent"


def freshness_events(
    assets: Iterable[AssetSpec], now: datetime, last: Any
) -> tuple[list[AlertEvent], set[str]]:
    """Alerts for assets older than their freshness fail window, and which are stale.

    ``last`` maps an asset key to when it last materialized (or None).
    """
    events: list[AlertEvent] = []
    stale: set[str] = set()
    for spec in assets:
        window = spec.run.freshness_hours if spec.run else None
        if not window:
            continue
        warn_hours, fail_hours = window
        materialized = last(spec.key)
        age = None if materialized is None else now - materialized
        if age is not None and age <= timedelta(hours=fail_hours):
            continue
        stale.add(spec.key)
        when = "never" if materialized is None else materialized.isoformat(timespec="minutes")
        events.append(
            AlertEvent(
                kind="check_failed",
                key=f"freshness:{spec.key}:{when}",
                title=f"Freshness check failed: {spec.key}",
                message=(
                    f"{spec.key} should materialize at least every {fail_hours} hours "
                    f"(warning after {warn_hours}); it last materialized {when}."
                ),
                severity="error",
                subject=spec.key,
                details={"freshness_hours": fail_hours},
            )
        )
    return events, stale


def send_alerts(assets: list[AssetSpec]) -> int:
    """One tick of the alerts DAG; the state advances only after delivery."""
    from airflow.sdk import Variable
    from phlo.alerts import collect_source_events, notify

    state = Variable.get(_SOURCE_STATE_VARIABLE, default=None, deserialize_json=True) or {}
    events, next_state = collect_source_events(state)
    stale_events, stale = freshness_events(assets, datetime.now(UTC), alerting.last_materialized)
    already = set(Variable.get(_STALE_SENT_VARIABLE, default=None, deserialize_json=True) or [])
    # One freshness alert per stale spell, not one a minute.
    events.extend(event for event in stale_events if event.subject not in already)
    sent = notify(events) if events else 0
    Variable.set(_SOURCE_STATE_VARIABLE, next_state, serialize_json=True)
    Variable.set(_STALE_SENT_VARIABLE, sorted(stale), serialize_json=True)
    return sent


def enforce_retention() -> dict[str, Any]:
    """Apply every configured retention policy; fail when a table could not be processed."""
    from phlo.retention import collect_policies, run_retention

    report = run_retention(collect_policies())
    result = report.to_dict()
    logger.info("airflow_retention_finished", rows=report.rows, tables=len(report.outcomes))
    if report.failed:
        raise RuntimeError(
            "retention could not process every table: " + json.dumps(result, default=str)
        )
    return json.loads(json.dumps(result, default=str))


def promote_wap(assets: list[AssetSpec]) -> str | None:
    """One promotion tick; the cursor advances only after the scan finished."""
    from airflow.sdk import Variable
    from phlo.orchestrators.wap import promotion

    from phlo_airflow import wap

    cursor = Variable.get(_WAP_CURSOR_VARIABLE, default=None)
    next_cursor = promotion.promote_wap_runs(
        wap.AirflowWapRunStore(),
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

    from phlo_airflow.dags import START_DATE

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


def platform_dags(assets: list[AssetSpec]) -> list[Any]:
    """The platform DAGs this project opted into."""
    import functools

    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.sdk import CronTriggerTimetable
    from phlo.alerts import alerts_enabled
    from phlo.retention import collect_policies

    from phlo_airflow import wap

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
            CronTriggerTimetable(RETENTION_CRON, timezone="UTC"),
            "Deletes rows past each table's retention window.",
        )
        PythonOperator(task_id="enforce_retention", python_callable=enforce_retention, dag=dag)
        dags.append(dag)
    if wap.wap_enabled():
        dag = _platform_dag(
            WAP_DAG,
            timedelta(minutes=1),
            "Publishes staged Write-Audit-Publish batches whose checks passed.",
        )
        PythonOperator(
            task_id="promote",
            python_callable=functools.partial(promote_wap, assets),
            dag=dag,
        )
        dags.append(dag)
        dag = _platform_dag(
            WAP_CLEANUP_DAG,
            timedelta(hours=1),
            "Removes Write-Audit-Publish staging refs past retention.",
        )
        PythonOperator(task_id="clean_staging_refs", python_callable=clean_wap_refs, dag=dag)
        dags.append(dag)
    return dags
