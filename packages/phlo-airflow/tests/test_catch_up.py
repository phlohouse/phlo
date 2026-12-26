"""Days that a schedule missed are loaded before its run of today."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import AssetSpec, PartitionSpec, RunSpec

from phlo_airflow import catch_up, descriptor, naming, wap_schedules
from phlo_airflow.dags import build_dags
from phlo_airflow.runs import plan_runs

CRON = "0 6 * * *"
TICK = datetime(2026, 3, 10, 6, tzinfo=UTC)
DAILY = PartitionSpec(kind="daily")


def _asset(key, deps=(), partitions=None, cron=CRON):
    return AssetSpec(
        key=key,
        group=None,
        description=None,
        deps=list(deps),
        partitions=partitions,
        run=RunSpec(fn=lambda _context: [], cron=cron),
    )


ASSETS = [_asset("orders", partitions=DAILY), _asset("sales", ("orders",))]


class Events:
    """An asset's events, as Airflow gives them to a task that names it as an inlet."""

    def __init__(self, *days: str) -> None:
        self._events = [
            SimpleNamespace(
                extra=descriptor.write_extra(metadata={}, partition=day, ref=None),
                timestamp=datetime.fromisoformat(f"{day}T12:00:00+00:00"),
            )
            for day in days
        ]
        self._after, self._limit = None, None

    def ascending(self):
        return self

    def after(self, moment):
        self._after = datetime.fromisoformat(moment)
        return self

    def limit(self, limit):
        self._limit = limit
        return self

    def __iter__(self):
        found = [e for e in self._events if self._after is None or e.timestamp >= self._after]
        return iter(found[: self._limit])


@pytest.fixture(autouse=True)
def variables(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    stored: dict = {}
    monkeypatch.setattr(
        "airflow.sdk.Variable.get", lambda key, default=None, **_: stored.get(key, default)
    )
    monkeypatch.setattr(
        "airflow.sdk.Variable.set", lambda key, value, **_: stored.update({key: value})
    )
    return stored


def _missed(*days: str, wap: bool = False, assets=ASSETS, others=None):
    loaded = {"orders": days, **(others or {})}
    history = {naming.asset_uri(key): Events(*its_days) for key, its_days in loaded.items()}
    context: dict = {
        "dag_run": SimpleNamespace(run_after=TICK),
    }

    class ByAsset:
        def __getitem__(self, asset):
            return history[asset.uri]

    context["inlet_events"] = ByAsset()
    return catch_up.missed_runs(
        CRON,
        [spec.key for spec in assets if spec.run.cron == CRON],
        assets,
        {spec.key: f"phlo_{spec.key}" for spec in assets},
        plan=plan_runs,
        trigger=wap_schedules.request_missed_day if wap else catch_up.trigger_missed_day,
        **context,
    )


def test_each_missed_day_gets_a_run_oldest_first_and_once_a_day():
    runs = _missed("2026-01-05", "2026-03-05", "2026-03-07")
    assert [run["conf"]["partition"] for run in runs] == [
        "2026-03-02",
        "2026-03-03",
        "2026-03-04",
        "2026-03-06",
        "2026-03-08",
    ]
    assert runs[0]["trigger_dag_id"] == "phlo_orders"
    assert runs[0]["conf"]["assets"] == ["orders"]
    assert len({run["trigger_run_id"] for run in runs}) == 5
    assert _missed("2026-03-05") == []


def test_what_the_missed_day_reads_is_loaded_before_it():
    shops, orders = _asset("shops"), _asset("orders", ("shops",), partitions=DAILY)
    assets = [shops, orders, _asset("sales", ("orders",))]
    runs = _missed("2026-03-07", assets=assets)
    assert [(run["trigger_dag_id"], run["conf"].get("partition")) for run in runs] == [
        ("phlo_shops", None),
        ("phlo_orders", "2026-03-08"),
    ]
    assert runs[0]["trigger_run_id"].startswith("missed__first__")


def test_a_table_built_without_the_missed_day_is_built_again():
    """The day of ``orders`` failed, and the tables that read it were built all the same."""
    assets = [
        _asset("orders", partitions=DAILY),
        _asset("lines", ("orders",), partitions=DAILY),
        _asset("report", ("lines",), partitions=DAILY),
        _asset("stock", partitions=DAILY),
    ]
    every_day = ("2026-03-06", "2026-03-07", "2026-03-08")
    runs = _missed(
        "2026-03-06",
        "2026-03-08",
        assets=assets,
        others=dict.fromkeys(["lines", "report", "stock"], every_day),
    )
    assert [(run["conf"]["assets"], run["conf"]["partition"]) for run in runs] == [
        (["orders"], "2026-03-07"),
        (["lines"], "2026-03-07"),
        (["report"], "2026-03-07"),
    ]


def test_so_is_one_on_another_schedule():
    """``lines`` ran at its own time, without the day of ``orders`` that had failed."""
    later = "0 9 * * *"
    assets = [
        _asset("lines", ("orders",), partitions=DAILY, cron=later),
        _asset("new", ("orders",), partitions=DAILY, cron=later),
        _asset("orders", partitions=DAILY),
    ]
    days = ("2026-03-06", "2026-03-07", "2026-03-08")
    runs = _missed("2026-03-06", "2026-03-08", assets=assets, others={"lines": days, "new": ()})
    assert [(run["trigger_dag_id"], run["conf"]["partition"]) for run in runs] == [
        ("phlo_orders", "2026-03-07"),
        ("phlo_lines", "2026-03-07"),
    ]


def test_the_task_can_read_the_history_of_tables_on_other_schedules(monkeypatch):
    monkeypatch.setattr("phlo_airflow.platform.platform_dags", lambda *_args: [])
    lines = _asset("lines", ("orders",), partitions=DAILY, cron="0 9 * * *")
    dags = build_dags(assets=[*ASSETS, lines], checks=[], resources=[])
    find = dags[naming.cron_dag_id(CRON)].get_task(catch_up.FIND_TASK)
    assert {asset.name for asset in find.inlets} == {"orders", "lines"}


def test_a_new_project_misses_nothing():
    assert _missed() == []


def test_under_wap_a_missed_day_is_a_queued_launch_of_its_own():
    from phlo.orchestrators.wap.serial import project_launch_queue

    [run] = _missed("2026-03-07", wap=True)
    assert run["trigger_dag_id"] == wap_schedules.REQUESTS_DAG_ID
    [queued] = project_launch_queue().queued()
    assert run["conf"] == {"logical_run_id": queued.logical_run_id}
    assert queued.launch["partition_key"] == "2026-03-08"
    assert list(queued.assets) == ["orders"]


def test_under_wap_a_missed_day_waits_for_what_it_reads():
    """Each request is a launch of its own, so the queue has to know that one reads the other."""
    from phlo.orchestrators.wap.launch import write_wap_report
    from phlo.orchestrators.wap.serial import project_launch_queue

    shops, orders = _asset("shops"), _asset("orders", ("shops",), partitions=DAILY)
    assets = [shops, orders, _asset("sales", ("orders",))]
    runs = _missed("2026-03-06", wap=True, assets=assets)
    queue = project_launch_queue()
    first, *days = [queue.get(run["conf"]["logical_run_id"]) for run in runs]
    assert first is not None and first.assets == ("shops",)
    assert first.launch["partition_key"] is None
    assert first.launch["partitioned_keys"] == []
    assert [day.launch["partition_key"] for day in days] == ["2026-03-07", "2026-03-08"]
    assert queue.blockers(first.logical_run_id) == []
    assert queue.blockers(days[0].logical_run_id) == [first.logical_run_id]

    # Also while it runs, and no longer once it is published.
    queue.dequeue(first.logical_run_id)
    write_wap_report(first.logical_run_id, status="launched", asset_selection=["shops"])
    assert queue.blockers(days[0].logical_run_id) == [first.logical_run_id]
    write_wap_report(first.logical_run_id, status="failed")
    assert queue.blockers(days[0].logical_run_id) == []


@pytest.mark.parametrize("wap", [False, True])
def test_todays_runs_follow_the_missed_days(monkeypatch, wap):
    monkeypatch.setattr("phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=wap))
    monkeypatch.setattr("phlo_airflow.platform.platform_dags", lambda *_args: [])
    dags = build_dags(assets=ASSETS, checks=[], resources=[])
    dag = dags[naming.wap_cron_dag_id(CRON) if wap else naming.cron_dag_id(CRON)]
    assert dag.get_task(catch_up.LOAD_TASK).upstream_task_ids == {catch_up.FIND_TASK}
    assert dag.get_task(catch_up.DONE_TASK).upstream_task_ids == {catch_up.LOAD_TASK}
    first = wap_schedules.START_TASK if wap else "run__phlo_orders"
    assert catch_up.DONE_TASK in dag.get_task(first).upstream_task_ids


def test_a_project_that_does_not_catch_up_has_no_such_tasks(tmp_path, monkeypatch):
    (tmp_path / "phlo.yaml").write_text("schedules: {catch_up_days: 0}\n")
    monkeypatch.setattr("phlo_airflow.platform.platform_dags", lambda *_args: [])
    dags = build_dags(assets=ASSETS[:1], checks=[], resources=[])
    assert set(dags) == {"phlo_orders"}
    assert dags["phlo_orders"].timetable.expression == CRON
