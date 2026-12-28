"""DAGs built from capability specs: ids, schedules, retries, checks and lineage."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    PartitionSpec,
    RunGroupSpec,
    RunSpec,
    WatchSpec,
)
from phlo.exceptions import PhloConfigError

from phlo_airflow import naming, wap_schedules
from phlo_airflow.dags import build_dags
from phlo_airflow.naming import asset_dag_ids


def _noop(context):
    return []


@pytest.fixture(autouse=True)
def _no_wap_no_platform(monkeypatch):
    from types import SimpleNamespace as WapConfig

    monkeypatch.setattr("phlo.infrastructure.load_wap_config", lambda: WapConfig(enabled=False))
    monkeypatch.setattr("phlo_airflow.platform.platform_dags", lambda *_args: [])


def _asset(key, **run):
    return AssetSpec(
        key=key,
        group="sales",
        description=f"{key} table",
        kinds={"dlt"},
        run=RunSpec(fn=_noop, **run),
    )


def test_one_dag_per_asset_with_its_policy():
    dags = build_dags(
        assets=[
            _asset(
                "orders",
                cron="0 2 * * *",
                max_retries=2,
                retry_delay_seconds=5,
                max_runtime_seconds=60,
            )
        ],
        checks=[],
        resources=[],
    )
    dag = dags[naming.asset_dag_id("orders")]
    task = dag.get_task("materialize")
    assert task.retries == 2
    assert task.retry_delay == timedelta(seconds=5)
    assert task.execution_timeout == timedelta(seconds=60)
    assert dag.timetable.expression == "0 2 * * *"
    assert dag.max_active_runs == 1
    assert not dag.catchup
    assert {"phlo", "sales", "dlt"} <= set(dag.tags)
    assert [outlet.uri for outlet in task.outlets] == [naming.asset_uri("orders")]


def test_a_model_on_the_cron_of_its_load_starts_after_it():
    def model(key, *deps):
        run = RunSpec(fn=_noop, cron="0 6 * * *")
        return AssetSpec(key=key, group="gold", description=None, deps=list(deps), run=run)

    assets = [
        _asset("orders", cron="0 6 * * *"),
        _asset("customers", cron="0 6 * * *"),
        _asset("suppliers", cron="0 7 * * *"),
        # Read through a model that has no schedule of its own.
        replace(model("cleaned", "orders"), run=RunSpec(fn=_noop)),
        model("sales", "cleaned"),
    ]
    dags = build_dags(assets=assets, checks=[], resources=[])

    cron = dags[naming.cron_dag_id("0 6 * * *")]
    assert cron.timetable.expression == "0 6 * * *"
    assert {task.trigger_dag_id: task.upstream_task_ids for task in cron.tasks} == {
        "phlo_orders": set(),
        "phlo_customers": set(),
        "phlo_sales": {"run__phlo_orders"},
    }
    for key in ("orders", "customers", "sales"):
        assert type(dags[naming.asset_dag_id(key)].timetable).__name__ == "NullTimetable"
    # A cron whose assets do not read each other stays on the asset's own DAG.
    assert dags[naming.asset_dag_id("suppliers")].timetable.expression == "0 7 * * *"
    assert naming.cron_dag_id("0 7 * * *") not in dags


def test_no_cron_means_launched_only():
    dag = build_dags(assets=[_asset("orders")], checks=[], resources=[])[
        naming.asset_dag_id("orders")
    ]
    assert type(dag.timetable).__name__ == "NullTimetable"


def test_checks_run_after_materialize():
    check = AssetCheckSpec(name="not_empty", asset_key="orders", fn=lambda ctx: None)
    dag = build_dags(assets=[_asset("orders")], checks=[check], resources=[])[
        naming.asset_dag_id("orders")
    ]
    check_task = dag.get_task(naming.check_task_id("orders", "not_empty"))
    assert check_task.upstream_task_ids == {"materialize"}


def test_checks_without_a_function_are_not_tasks():
    check = AssetCheckSpec(name="declared_only", asset_key="orders")
    dag = build_dags(assets=[_asset("orders")], checks=[check], resources=[])[
        naming.asset_dag_id("orders")
    ]
    assert set(dag.task_ids) == {"materialize"}


def test_group_shares_one_dag():
    group = RunGroupSpec(name="shop", fn=lambda ctx, keys: None)
    assets = [_asset("orders", group=group), _asset("customers", group=group)]
    dags = build_dags(assets=assets, checks=[], resources=[])
    ids = asset_dag_ids(assets)
    assert ids["orders"] == ids["customers"]
    assert set(dags) == {ids["orders"]}
    outlets = {outlet.name for outlet in dags[ids["orders"]].get_task("materialize").outlets}
    assert outlets == {"orders", "customers"}


def test_assets_of_a_group_can_share_a_checks_name():
    """Airflow refused the DAG for its duplicate task, and with it every DAG of the project."""
    group = RunGroupSpec(name="shop", fn=lambda ctx, keys: None)
    assets = [_asset(key, group=group) for key in ("orders", "customers")]
    checks = [
        AssetCheckSpec(name="not_empty", asset_key=spec.key, fn=lambda ctx: None) for spec in assets
    ]
    dag = build_dags(assets=assets, checks=checks, resources=[])[asset_dag_ids(assets)["orders"]]
    named = {}
    for outlet in dag.get_task("materialize").outlets:
        [check] = outlet.extra["phlo"]["checks"]
        named[outlet.name] = check["task"]
    assert named == {
        "orders": "check__orders__not_empty",
        "customers": "check__customers__not_empty",
    }
    assert set(dag.task_ids) == {"materialize", *named.values()}


def test_a_retry_can_come_at_once():
    dag = build_dags(
        assets=[_asset("orders", max_retries=1, retry_delay_seconds=0)], checks=[], resources=[]
    )[naming.asset_dag_id("orders")]
    assert dag.get_task("materialize").retry_delay == timedelta(0)


def test_what_a_schedule_starts_knows_when_it_was_due():
    assets = [
        _asset("orders", cron="0 23 * * *"),
        replace(_asset("sales", cron="0 23 * * *"), deps=["orders"]),
    ]
    dag = build_dags(assets=assets, checks=[], resources=[])[naming.cron_dag_id("0 23 * * *")]
    assert {task.conf["due"] for task in dag.tasks} == {"{{ dag_run.run_after.isoformat() }}"}


def test_watch_dag_starts_the_asset_then_followers():
    watched = _asset(
        "orders",
        watch=WatchSpec(fn=lambda: None, interval_seconds=60, with_assets=("orders_daily",)),
    )
    follower = AssetSpec(
        key="orders_daily", group="sales", description=None, deps=["orders"], run=RunSpec(fn=_noop)
    )
    dags = build_dags(assets=[watched, follower], checks=[], resources=[])
    watch = dags[naming.watch_dag_id("orders")]
    assert watch.timetable.delta == timedelta(seconds=60)
    # A source that hangs must not keep the next look from starting.
    assert watch.get_task("source_changed").execution_timeout == timedelta(minutes=5)
    trigger_ids = [t.trigger_dag_id for t in watch.tasks if hasattr(t, "trigger_dag_id")]
    assert trigger_ids == [naming.asset_dag_id("orders"), naming.asset_dag_id("orders_daily")]


def test_watch_with_unknown_asset_fails_closed():
    watched = _asset(
        "orders", watch=WatchSpec(fn=lambda: None, interval_seconds=60, with_assets=("missing",))
    )
    with pytest.raises(PhloConfigError, match="missing"):
        build_dags(assets=[watched], checks=[], resources=[])


def test_duplicate_assets_are_refused():
    with pytest.raises(PhloConfigError, match="more than once"):
        build_dags(assets=[_asset("orders"), _asset("orders")], checks=[], resources=[])


def test_an_asset_named_like_a_phlo_dag_is_refused(monkeypatch):
    from types import SimpleNamespace as WapConfig

    monkeypatch.setattr("phlo.infrastructure.load_wap_config", lambda: WapConfig(enabled=True))
    assert naming.asset_dag_id("wap_requests") == naming.REQUESTS_DAG_ID
    with pytest.raises(PhloConfigError, match="phlo_wap_requests"):
        build_dags(assets=[_asset("wap_requests")], checks=[], resources=[])


def test_schedules_go_by_the_projects_time_zone(monkeypatch, tmp_path):
    (tmp_path / "phlo.yaml").write_text("timezone: America/New_York\n")
    monkeypatch.chdir(tmp_path)
    [dag] = build_dags(
        assets=[_asset("orders", cron="0 6 * * *")], checks=[], resources=[]
    ).values()
    assert dag.schedule.timezone == "America/New_York"


def test_wap_projects_run_cron_and_watch_as_wap_batches(monkeypatch):
    from types import SimpleNamespace as WapConfig

    monkeypatch.setattr("phlo.infrastructure.load_wap_config", lambda: WapConfig(enabled=True))
    watched = _asset(
        "orders",
        cron="0 2 * * *",
        watch=WatchSpec(fn=lambda: None, interval_seconds=60, with_assets=("orders_daily",)),
    )
    follower = AssetSpec(
        key="orders_daily",
        group="sales",
        description=None,
        deps={"orders"},
        partitions=PartitionSpec(kind="daily"),
        run=RunSpec(fn=_noop, cron="0 2 * * *"),
    )
    dags = build_dags(assets=[follower, watched], checks=[], resources=[])
    cron_id = naming.wap_cron_dag_id("0 2 * * *")
    assert set(dags) == {
        naming.asset_dag_id("orders"),
        naming.asset_dag_id("orders_daily"),
        naming.watch_dag_id("orders"),
        cron_id,
        # Starts the WAP launches asked for from the Observatory.
        naming.REQUESTS_DAG_ID,
        # Starts any of them whose start from the API was lost.
        wap_schedules.SWEEP_DAG_ID,
    }
    assert type(dags[wap_schedules.SWEEP_DAG_ID].timetable).__name__ == "CronTriggerTimetable"
    # Asset DAGs never run on their own under WAP: only a prepared batch starts them.
    assert type(dags[naming.asset_dag_id("orders")].timetable).__name__ == "NullTimetable"

    cron = dags[cron_id]
    assert type(cron.timetable).__name__ == "CronTriggerTimetable"
    triggers = [t for t in cron.topological_sort() if hasattr(t, "trigger_dag_id")]
    assert [t.trigger_dag_id for t in triggers] == [
        naming.asset_dag_id("orders"),
        naming.asset_dag_id("orders_daily"),
    ]
    assert "xcom_pull" in triggers[0].conf and "tojson" in triggers[0].conf
    start = cron.get_task(wap_schedules.START_TASK)
    assert start.retries == 0
    assert start.python_callable.args[:2] == ("cron", cron_id)
    assert start.python_callable.args[2] == [
        (naming.asset_dag_id("orders"), ["orders"], False),
        (naming.asset_dag_id("orders_daily"), ["orders_daily"], True),
    ]
    finish = cron.get_task(wap_schedules.FINISH_TASK)
    assert str(finish.trigger_rule) in {"all_done", "TriggerRule.ALL_DONE"}
    assert finish.upstream_task_ids == {triggers[-1].task_id}

    watch = dags[naming.watch_dag_id("orders")]
    poll = watch.get_task("source_changed")
    assert poll.python_callable.func.__name__ == "watch_change"
    assert watch.get_task(wap_schedules.START_TASK).upstream_task_ids == {"source_changed"}
    assert watch.get_task(wap_schedules.START_TASK).python_callable.args[0] == "watch"


def test_partitioned_asset_dag_builds():
    spec = AssetSpec(
        key="events",
        group=None,
        description=None,
        partitions=PartitionSpec(kind="daily"),
        run=RunSpec(fn=_noop, cron="0 3 * * *"),
    )
    assert naming.asset_dag_id("events") in build_dags(assets=[spec], checks=[], resources=[])


def test_dags_note_the_run_result():
    from phlo_airflow import run_end

    dag = build_dags(assets=[_asset("orders")], checks=[], resources=[])[
        naming.asset_dag_id("orders")
    ]
    assert dag.on_success_callback in (run_end.run_succeeded, [run_end.run_succeeded])
    assert dag.on_failure_callback in (run_end.run_failed, [run_end.run_failed])


def test_asset_dags_store_the_descriptor_the_observatory_reads():
    in_band = AssetCheckSpec(name="contract", asset_key="orders")
    as_task = AssetCheckSpec(name="not_empty", asset_key="orders", fn=lambda ctx: None)
    dag = build_dags(
        assets=[_asset("orders", cron="0 2 * * *")], checks=[in_band, as_task], resources=[]
    )[naming.asset_dag_id("orders")]
    assert naming.ASSET_TAG in dag.tags
    [outlet] = dag.get_task(naming.MATERIALIZE_TASK).outlets
    declared = outlet.extra["phlo"]
    assert declared["key"] == "orders"
    assert declared["dag_id"] == naming.asset_dag_id("orders")
    assert declared["cron"] == "0 2 * * *"
    assert declared["checks"] == [
        {"name": "contract", "description": None, "blocking": True, "task": None},
        {
            "name": "not_empty",
            "description": None,
            "blocking": True,
            "task": naming.check_task_id("orders", "not_empty"),
        },
    ]
