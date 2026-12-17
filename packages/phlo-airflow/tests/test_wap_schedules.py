"""Cron and watch on Airflow under Write-Audit-Publish: one prepared batch per trigger."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import PartitionSpec

from phlo_airflow import wap, wap_schedules

TICK = datetime(2026, 12, 17, 2, tzinfo=UTC)
RUNS = [("phlo_orders", ["orders"], False), ("phlo_events", ["events"], True)]
PARTITIONS = {"orders": None, "events": PartitionSpec(kind="daily")}


class Ti:
    def __init__(self, xcoms=None):
        self.xcoms = xcoms or {}

    def xcom_pull(self, task_ids):
        return self.xcoms.get(task_ids)


@pytest.fixture
def launches(monkeypatch):
    started: list = []
    reports: dict = {}
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report=lambda logical: reports.get(logical)),
    )

    def start_batch(assets, **kwargs):
        started.append({"assets": assets, **kwargs})
        reports[kwargs["logical_run_id"]] = {"status": "launched"}
        launch = SimpleNamespace(branch="pipeline-run-x", tags={"phlo/run_id": "launch"})
        return wap.WapBatch(
            launch=launch,
            batch_id="airflow-batch-1",
            extra_tags=kwargs["tags"],
        )

    monkeypatch.setattr(wap, "start_batch", start_batch)
    return started


def _context(**xcoms):
    return {"dag_run": SimpleNamespace(run_after=TICK), "ti": Ti(xcoms)}


def test_a_cron_tick_launches_one_batch_with_the_schedule_as_author(launches):
    result = wap_schedules.start_batch("cron", "phlo_wap_cron_x", RUNS, PARTITIONS, **_context())
    (started,) = launches
    assert started["assets"] == ["orders", "events"]
    assert started["tags"] == {"phlo/schedule_name": "phlo_wap_cron_x", "phlo/trigger": "cron"}
    assert started["logical_run_id"] == wap_schedules.logical_run_id(
        "cron", "phlo_wap_cron_x", TICK.isoformat()
    )
    orders, events = result["confs"]["0"], result["confs"]["1"]
    assert orders == {
        "tags": {**started["tags"], "phlo/run_id": "launch", wap.BATCH_TAG: "airflow-batch-1"}
    }
    # The partitioned run builds the newest complete day at the tick.
    assert events["partition"] == "2026-12-16"
    assert result["run_ids"] == {
        "0": "airflow-batch-1__0_phlo_orders",
        "1": "airflow-batch-1__1_phlo_events",
    }
    assert result["dag_ids"] == {"0": "phlo_orders", "1": "phlo_events"}


def test_a_repeated_trigger_launches_nothing(launches):
    from airflow.sdk.exceptions import AirflowSkipException

    wap_schedules.start_batch("cron", "c", RUNS, PARTITIONS, **_context())
    with pytest.raises(AirflowSkipException, match="already launched"):
        wap_schedules.start_batch("cron", "c", RUNS, PARTITIONS, **_context())
    assert len(launches) == 1


def test_a_watch_batch_is_identified_by_the_change_key(launches, monkeypatch):
    from phlo_airflow import alerting

    remembered: list = []
    monkeypatch.setattr(alerting, "remember_watch_change", lambda *a: remembered.append(a))
    wap_schedules.start_batch(
        "watch",
        "phlo_watch_orders",
        RUNS[:1],
        PARTITIONS,
        "orders",
        **_context(source_changed="etag-7"),
    )
    # The change counts as seen only once its launch was prepared.
    assert remembered == [("orders", "etag-7")]
    (started,) = launches
    assert started["tags"] == {"phlo/sensor_name": "phlo_watch_orders", "phlo/trigger": "watch"}
    assert started["logical_run_id"] == wap_schedules.logical_run_id(
        "watch", "phlo_watch_orders", "etag-7"
    )


def test_finish_records_only_the_runs_that_started(monkeypatch):
    recorded: list = []
    states = {("phlo_orders", "b__0"): "failed"}
    monkeypatch.setattr(
        wap.TaskSdkApi, "dag_run_state", lambda self, dag, run: states.get((dag, run))
    )
    monkeypatch.setattr(wap, "record_batch_runs", lambda lid, runs: recorded.append((lid, runs)))
    started = {
        "logical_run_id": "airflow-1",
        "run_ids": {"0": "b__0", "1": "b__1"},
        "dag_ids": {"0": "phlo_orders", "1": "phlo_events"},
    }
    monkeypatch.setattr(
        wap.TaskSdkApi,
        "task_states",
        lambda self, dag, run: {"start_batch": "success", "run__phlo_orders": "failed"},
    )
    from airflow.sdk.exceptions import AirflowFailException

    with pytest.raises(AirflowFailException, match="run__phlo_orders failed"):
        wap_schedules.finish_batch(
            ti=Ti({wap_schedules.START_TASK: started}),
            dag_run=SimpleNamespace(dag_id="phlo_wap_cron_x"),
            run_id="scheduled__1",
        )
    assert recorded == [("airflow-1", [("phlo_orders", "b__0")])]


def test_finish_after_a_skipped_start_records_nothing(monkeypatch):
    monkeypatch.setattr(wap, "record_batch_runs", lambda *a: pytest.fail("recorded"))
    monkeypatch.setattr(
        wap.TaskSdkApi, "task_states", lambda self, dag, run: {"start_batch": "skipped"}
    )
    wap_schedules.finish_batch(ti=Ti(), dag_run=SimpleNamespace(dag_id="d"), run_id="r")


def test_a_failed_launch_leaves_the_change_to_be_seen_again(monkeypatch):
    from phlo_airflow import alerting

    remembered: list = []
    monkeypatch.setattr(alerting, "remember_watch_change", lambda *a: remembered.append(a))
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report=lambda logical: None),
    )

    def refused(assets, **kwargs):
        raise ValueError("no launch")

    monkeypatch.setattr(wap, "start_batch", refused)
    with pytest.raises(ValueError):
        wap_schedules.start_batch(
            "watch", "w", RUNS[:1], PARTITIONS, "orders", **_context(source_changed="etag-8")
        )
    assert remembered == []
