"""Tasks running phlo assets and checks: partitions, tags, results and refusals."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from airflow.sdk.exceptions import AirflowFailException
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunSpec,
)

from phlo_airflow import execution
from phlo_airflow.runtime import AirflowRuntime, partition_interval, scheduled_partition_key

DAILY = PartitionSpec(kind="daily", timezone="Europe/London")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=False)
    )
    monkeypatch.setattr(execution.alerting, "record_materialized", lambda key: None)
    monkeypatch.setattr(execution.alerting, "check_failed", lambda *args: None)


def _context(conf=None, *, run_after=None, try_number=1):
    return {
        "dag": SimpleNamespace(dag_id="phlo_orders"),
        "run_id": "manual__1",
        "dag_run": SimpleNamespace(conf=conf or {}, run_after=run_after),
        "ti": SimpleNamespace(try_number=try_number),
    }


def test_scheduled_run_takes_the_newest_complete_day():
    moment = datetime(2026, 3, 10, 0, 30, tzinfo=UTC)
    assert scheduled_partition_key(DAILY, moment) == "2026-03-09"


def test_partition_before_the_start_is_none():
    spec = PartitionSpec(kind="daily", start_date=datetime(2026, 3, 10).date())
    assert scheduled_partition_key(spec, datetime(2026, 3, 10, 12, tzinfo=UTC)) is None


def test_partition_interval_is_one_local_day_across_dst():
    interval = partition_interval(DAILY, "2026-03-29")  # UK clocks go forward
    assert interval is not None
    assert (interval.end - interval.start).total_seconds() == 23 * 3600


def test_requested_partition_and_tags_come_from_conf():
    runtime = AirflowRuntime(
        context=_context(
            {"partition": "2026-01-02", "tags": {"phlo/trigger": "cli"}}, try_number=3
        ),
        asset_key="orders",
        partitions=DAILY,
    )
    assert runtime.partition_key == "2026-01-02"
    assert runtime.tags["phlo/trigger"] == "cli"
    assert runtime.tags["phlo/orchestrator"] == "airflow"
    assert runtime.routing.attempt == 3
    assert runtime.routing.run_id == "manual__1"


def test_unpartitioned_asset_has_no_partition():
    runtime = AirflowRuntime(context=_context({"partition": "2026-01-02"}), asset_key="orders")
    assert runtime.partition_key is None


def _spec(fn, **run):
    return AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=fn, **run))


def test_run_asset_returns_a_summary():
    spec = _spec(lambda ctx: [MaterializeResult(metadata={"row_count": 4})])
    summary = execution.run_asset(spec, {}, **_context())
    assert summary["materializations"][0]["metadata"] == {"row_count": 4}


def test_failed_status_fails_the_task():
    spec = _spec(lambda ctx: [MaterializeResult(status="failed")])
    with pytest.raises(execution.AssetRunFailed):
        execution.run_asset(spec, {}, **_context())


def test_failed_blocking_check_fails_the_task():
    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        run=RunSpec(
            fn=lambda ctx: [CheckResult(check_name="nn", asset_key="orders", passed=False)]
        ),
        checks=[AssetCheckSpec(name="nn", asset_key="orders", blocking=True)],
    )
    with pytest.raises(execution.AssetRunFailed, match="blocking check nn"):
        execution.run_asset(spec, {}, **_context())


def test_wap_projects_are_refused_without_retry(monkeypatch):
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    with pytest.raises(AirflowFailException, match="Write-Audit-Publish"):
        execution.run_asset(_spec(lambda ctx: []), {}, **_context())


def test_declared_check_task():
    check = AssetCheckSpec(
        name="fresh",
        asset_key="orders",
        fn=lambda ctx: CheckResult(check_name="fresh", asset_key="orders", passed=False),
    )
    with pytest.raises(AirflowFailException):
        execution.run_check(check, None, {}, **_context())
    warn = AssetCheckSpec(
        name="fresh",
        asset_key="orders",
        blocking=False,
        fn=lambda ctx: CheckResult(check_name="fresh", asset_key="orders", passed=False),
    )
    assert execution.run_check(warn, None, {}, **_context())["passed"] is False


def test_failure_detail_reads_nested_provider_error() -> None:
    """A failed result names the provider's error, not only its status."""
    from phlo_airflow.execution import _failure_detail

    assert _failure_detail({"dbt_metadata": {"error": " boom "}}) == "boom"
    assert _failure_detail({"error": "top"}) == "top"
    assert _failure_detail({"status": "failure"}) is None
    assert _failure_detail(None) is None
