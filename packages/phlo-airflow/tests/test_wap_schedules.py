"""Cron and watch on Airflow under write-audit-publish: one prepared batch per trigger."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import PartitionSpec

from phlo_airflow import alerting, naming, wap, wap_schedules

TICK = datetime(2026, 12, 17, 2, tzinfo=UTC)
RUNS = [("phlo_orders", ["orders"], False), ("phlo_events", ["events"], True)]
PARTITIONS = {"orders": None, "events": PartitionSpec(kind="daily")}


class Ti:
    def __init__(self, xcoms=None):
        self.xcoms = xcoms or {}

    def xcom_pull(self, task_ids):
        return self.xcoms.get(task_ids)


@pytest.fixture
def launches(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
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
        "tags": {**started["tags"], "phlo/run_id": "launch", wap.BATCH_TAG: "airflow-batch-1"},
        "assets": ["orders"],
    }
    assert events["assets"] == ["events"]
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
    monkeypatch.setattr(
        wap,
        "record_batch_runs",
        lambda lid, runs, complete: recorded.append((lid, runs, complete)),
    )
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
    # phlo_events never started, so the batch is incomplete and never publishes.
    assert recorded == [("airflow-1", [("phlo_orders", "b__0")], False)]


def test_finish_after_a_skipped_start_records_nothing(monkeypatch):
    monkeypatch.setattr(wap, "record_batch_runs", lambda *a: pytest.fail("recorded"))
    monkeypatch.setattr(
        wap.TaskSdkApi, "task_states", lambda self, dag, run: {"start_batch": "skipped"}
    )
    wap_schedules.finish_batch(ti=Ti(), dag_run=SimpleNamespace(dag_id="d"), run_id="r")


def test_a_failed_launch_leaves_the_change_to_be_seen_again(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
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


def _unsettled(root, logical, assets):
    import json

    from phlo.wap_evidence import WapEvidence

    evidence = WapEvidence(root)
    evidence.directory.mkdir(parents=True, exist_ok=True)
    path = evidence.report_path(logical)
    path.write_text(
        json.dumps(
            {
                "status": "launched",
                "created_at": datetime.now(UTC).isoformat(),
                "airflow_batch_assets": assets,
            }
        )
    )
    return path


def test_a_batch_waits_for_an_earlier_run_of_its_assets(launches, monkeypatch, tmp_path):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    report = _unsettled(tmp_path, "airflow-earlier", ["events"])
    waits: list = []

    def sleep(seconds):
        waits.append(seconds)
        assert launches == []  # nothing is prepared while the earlier run is open
        report.write_text(report.read_text().replace('"launched"', '"promoted"'))

    monkeypatch.setattr(wap_schedules, "_sleep", sleep)
    wap_schedules.start_batch("cron", "phlo_wap_cron_x", RUNS, PARTITIONS, **_context())

    assert waits == [wap_schedules.QUEUE_POLL_SECONDS]
    assert len(launches) == 1
    assert WapLaunchQueue(tmp_path).queued() == []


def test_a_batch_that_waits_too_long_fails_and_leaves_the_queue(launches, tmp_path):
    from airflow.sdk.exceptions import AirflowFailException
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    _unsettled(tmp_path, "airflow-earlier", ["orders"])
    queue = WapLaunchQueue(tmp_path)
    place = queue.enqueue("airflow-later", ["orders"])
    clock = iter([0.0, 10.0, 20.0])

    with pytest.raises(AirflowFailException, match="airflow-earlier"):
        wap_schedules._wait_for_earlier_runs(
            queue, place, 15.0, sleep=lambda s: None, clock=lambda: next(clock)
        )


def test_batches_of_other_assets_do_not_wait(launches, monkeypatch, tmp_path):
    _unsettled(tmp_path, "airflow-earlier", ["customers"])
    monkeypatch.setattr(wap_schedules, "_sleep", lambda s: pytest.fail("waited"))
    wap_schedules.start_batch("cron", "phlo_wap_cron_x", RUNS, PARTITIONS, **_context())
    assert len(launches) == 1


def test_a_tick_while_a_batch_waits_joins_it(launches, tmp_path):
    from airflow.sdk.exceptions import AirflowSkipException
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    WapLaunchQueue(tmp_path).enqueue(
        "airflow-waiting", ["orders", "events"], build='{"1": "2026-12-16"}'
    )
    with pytest.raises(AirflowSkipException, match="airflow-waiting"):
        wap_schedules.start_batch("cron", "phlo_wap_cron_x", RUNS, PARTITIONS, **_context())
    assert launches == []


def test_a_change_that_joins_a_waiting_batch_is_seen_again(launches, monkeypatch, tmp_path):
    """The batch it joins may fail, or have read the source before the change."""
    from airflow.sdk.exceptions import AirflowSkipException
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    from phlo_airflow import alerting

    remembered: list = []
    monkeypatch.setattr(alerting, "remember_watch_change", lambda *seen: remembered.append(seen))
    WapLaunchQueue(tmp_path).enqueue("airflow-waiting", ["orders"])
    watch = ("watch", "phlo_watch_orders", RUNS[:1], PARTITIONS, "orders")

    with pytest.raises(AirflowSkipException, match="airflow-waiting"):
        wap_schedules.start_batch(*watch, **_context(source_changed="v2"))
    assert remembered == []

    WapLaunchQueue(tmp_path).dequeue("airflow-waiting")
    wap_schedules.start_batch(*watch, **_context(source_changed="v2"))
    assert remembered == [("orders", "v2")]


def _orders_spec():
    from phlo.capabilities.specs import AssetSpec, RunSpec

    return AssetSpec(
        key="orders",
        group="sales",
        description=None,
        partitions=PartitionSpec(kind="daily"),
        run=RunSpec(fn=lambda *_a, **_k: None),
    )


def _request_context(logical):
    return {"dag_run": SimpleNamespace(run_after=TICK, conf={"logical_run_id": logical})}


def test_a_requested_launch_is_prepared_and_handed_its_dag_run(launches, tmp_path):
    """The Observatory queued it; the requests DAG prepares it like phlo run."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queue = WapLaunchQueue(tmp_path)
    queued = request_launch(
        queue,
        assets=["orders"],
        requested_by="alice",
        request_id="k-1",
        partition_key="2026-12-16",
        partitioned_keys=["orders"],
        tags={"phlo/actor": "alice"},
        environment="dev",
    )

    result = wap_schedules.start_request(
        [_orders_spec()], {"orders": "phlo_orders"}, **_request_context(queued.logical_run_id)
    )

    (started,) = launches
    assert started["assets"] == ["orders"]
    assert started["logical_run_id"] == queued.logical_run_id
    assert started["environment"] == "dev"
    assert started["tags"] == {"phlo/actor": "alice", "phlo/trigger": "request"}
    assert result["dag_ids"] == {"0": "phlo_orders"}
    assert result["confs"]["0"]["partition"] == "2026-12-16"
    assert result["confs"]["0"]["assets"] == ["orders"]
    assert result["run_ids"] == {"0": "airflow-batch-1__0_phlo_orders"}
    assert queue.get(queued.logical_run_id) is None


def test_a_request_started_twice_launches_once(launches, monkeypatch, tmp_path):
    from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queued = request_launch(
        WapLaunchQueue(tmp_path), assets=["orders"], requested_by="a", request_id="k"
    )
    specs, dag_ids = [_orders_spec()], {"orders": "phlo_orders"}
    wap_schedules.start_request(specs, dag_ids, **_request_context(queued.logical_run_id))
    with pytest.raises(AirflowSkipException, match="already launched"):
        wap_schedules.start_request(specs, dag_ids, **_request_context(queued.logical_run_id))
    written: dict = {}
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.write_wap_report",
        lambda logical, **fields: written.setdefault(logical, fields),
    )
    with pytest.raises(AirflowFailException, match="No write-audit-publish request is queued"):
        wap_schedules.start_request(specs, dag_ids, **_request_context("request-unknown"))
    assert len(launches) == 1
    # Nothing else would give the vanished request an outcome.
    assert written["request-unknown"]["status"] == "launch_rejected"


def test_a_request_run_that_loses_the_claim_leaves_the_record_to_its_owner(launches, tmp_path):
    from airflow.sdk.exceptions import AirflowSkipException
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queue = WapLaunchQueue(tmp_path)
    queued = request_launch(queue, assets=["orders"], requested_by="a", request_id="k")
    specs, dag_ids = [_orders_spec()], {"orders": "phlo_orders"}
    with queue.claim(queued.logical_run_id) as owner:
        assert owner
        with pytest.raises(AirflowSkipException, match="another run"):
            wap_schedules.start_request(specs, dag_ids, **_request_context(queued.logical_run_id))
        assert queue.get(queued.logical_run_id) is not None
    assert launches == []


def test_a_request_that_fails_to_prepare_ends_rejected(launches, monkeypatch, tmp_path):
    """Nothing asks again for an Observatory request, so a failure must be visible."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    written: dict = {}
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.write_wap_report",
        lambda logical, **fields: written.setdefault(logical, fields),
    )

    def start_batch(assets, **kwargs):
        raise RuntimeError("catalogue unavailable")

    monkeypatch.setattr(wap, "start_batch", start_batch)
    queue = WapLaunchQueue(tmp_path)
    queued = request_launch(queue, assets=["orders"], requested_by="a", request_id="k")
    with pytest.raises(RuntimeError, match="catalogue unavailable"):
        wap_schedules.start_request(
            [_orders_spec()], {"orders": "phlo_orders"}, **_request_context(queued.logical_run_id)
        )
    fields = written[queued.logical_run_id]
    assert (fields["status"], fields["failure_reason"]) == ("launch_rejected", "launch_failed")
    assert "catalogue unavailable" in fields["launch_error"]
    assert queue.get(queued.logical_run_id) is None


def test_the_requests_dag_starts_one_launch_and_records_its_run():
    from airflow.sdk import DAG

    dag = wap_schedules.requests_dag(
        DAG(naming.REQUESTS_DAG_ID, schedule=None, auto_register=False),
        assets=[_orders_spec()],
        dag_ids={"orders": "phlo_orders"},
    )
    assert [task.task_id for task in dag.topological_sort()] == [
        wap_schedules.START_TASK,
        "run",
        wap_schedules.FINISH_TASK,
    ]
    assert dag.get_task(wap_schedules.FINISH_TASK).trigger_rule == "all_done"


def test_the_sweep_starts_only_requests_whose_start_was_lost(monkeypatch, tmp_path):
    """The API queued them, but only some got a phlo_wap_requests run."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queue = WapLaunchQueue(tmp_path)
    lost, started, launched, waiting = (
        request_launch(queue, assets=[name], requested_by="a", request_id=name).logical_run_id
        for name in ("lost", "started", "launched", "waiting")
    )
    queue.hold(waiting)  # Its run is waiting in line right now.
    # Prepared already (its record not yet removed): it has a report.
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report={launched: {"status": "launched"}}.get),
    )
    runs = {(naming.REQUESTS_DAG_ID, naming.request_dag_run_id(started)): "queued"}
    monkeypatch.setattr(
        wap.TaskSdkApi, "dag_run_state", lambda self, dag, run: runs.get((dag, run))
    )

    # Just queued: the API is most likely still starting them.
    assert wap_schedules.unstarted_requests() == []
    monkeypatch.setattr(wap_schedules, "SWEEP_GRACE_SECONDS", 0.0)
    assert wap_schedules.unstarted_requests() == [
        {
            "trigger_run_id": naming.request_dag_run_id(lost),
            "conf": {"logical_run_id": lost},
        }
    ]


def test_the_sweep_dag_starts_each_lost_request_once():
    from airflow.sdk import DAG

    dag = wap_schedules.sweep_dag(
        DAG(wap_schedules.SWEEP_DAG_ID, schedule=None, auto_register=False)
    )
    start = dag.get_task("start")
    assert start.partial_kwargs["trigger_dag_id"] == naming.REQUESTS_DAG_ID
    assert start.partial_kwargs["skip_when_already_exists"] is True
    assert dag.get_task("find").python_callable is wap_schedules.unstarted_requests


def test_finish_counts_a_run_whose_trigger_succeeded_even_if_its_state_is_unknown(monkeypatch):
    """Airflow could not say the run's state just now; its trigger task proves it started."""
    recorded: list = []
    monkeypatch.setattr(wap.TaskSdkApi, "dag_run_state", lambda self, dag, run: None)
    monkeypatch.setattr(
        wap.TaskSdkApi,
        "task_states",
        lambda self, dag, run: {"start_batch": "success", "run": "success"},
    )
    monkeypatch.setattr(
        wap,
        "record_batch_runs",
        lambda lid, runs, complete: recorded.append((lid, runs, complete)),
    )
    started = {
        "logical_run_id": "request-1",
        "run_ids": {"0": "b__0"},
        "dag_ids": {"0": "phlo_orders"},
    }
    wap_schedules.finish_batch(
        ti=Ti({wap_schedules.START_TASK: started}),
        dag_run=SimpleNamespace(dag_id=naming.REQUESTS_DAG_ID),
        run_id="request__request-1",
    )
    assert recorded == [("request-1", [("phlo_orders", "b__0")], True)]


def test_the_sweep_gives_a_request_whose_run_died_early_an_outcome(monkeypatch, tmp_path):
    """Its run failed before taking the launch over: nothing else would free its assets."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    from phlo.orchestrators.wap import serial
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queue = WapLaunchQueue(tmp_path)
    died = request_launch(queue, assets=["orders"], requested_by="a", request_id="d")
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report=lambda _logical: None),
    )
    monkeypatch.setattr(wap.TaskSdkApi, "dag_run_state", lambda self, dag, run: "failed")
    failed: list = []
    monkeypatch.setattr(
        serial, "record_failed_request", lambda logical, error: failed.append((logical, str(error)))
    )
    monkeypatch.setattr(wap_schedules, "SWEEP_GRACE_SECONDS", 0.0)

    assert wap_schedules.unstarted_requests() == []
    assert failed == [
        (
            died.logical_run_id,
            f"its {naming.REQUESTS_DAG_ID} run "
            f"{naming.request_dag_run_id(died.logical_run_id)} failed before preparing it",
        )
    ]
    assert queue.get(died.logical_run_id) is None


def test_a_far_back_waiter_polls_less_often(monkeypatch, tmp_path):
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    queue = WapLaunchQueue(tmp_path)
    waits: list = []
    answers = iter([[f"r{n}" for n in range(40)], []])
    monkeypatch.setattr(
        queue, "line", lambda: SimpleNamespace(blockers=lambda _place: next(answers))
    )
    monkeypatch.setattr(queue, "start", lambda _place: [])
    place = queue.enqueue("late", ["orders"], held=True)
    wap_schedules._wait_for_earlier_runs(
        queue, place, 10.0, per_blocker=True, sleep=waits.append, clock=lambda: 0.0
    )
    assert waits == [wap_schedules.QUEUE_POLL_SECONDS * 5]


def test_a_request_run_naming_another_kind_of_launch_leaves_it_alone(tmp_path, monkeypatch):
    """Someone triggered phlo_wap_requests by hand with a cron launch's ID."""
    from airflow.sdk.exceptions import AirflowFailException
    from phlo.orchestrators.wap import serial
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report=lambda _logical: None),
    )
    monkeypatch.setattr(
        serial, "record_failed_request", lambda *a: pytest.fail("recorded a failure")
    )
    queue = WapLaunchQueue(tmp_path)
    queue.enqueue("cron-abc", ["orders"], {"kind": "cron"})
    with pytest.raises(AirflowFailException, match="No write-audit-publish request"):
        wap_schedules.start_request(
            [_orders_spec()], {"orders": "phlo_orders"}, **_request_context("cron-abc")
        )
    assert queue.get("cron-abc").held is False


@pytest.mark.parametrize(("start_state", "recorded"), [("failed", True), ("skipped", False)])
def test_finish_gives_a_request_whose_start_died_an_outcome(monkeypatch, start_state, recorded):
    from phlo.orchestrators.wap import serial

    failures: list = []
    monkeypatch.setattr(
        serial, "record_failed_request", lambda logical, error: failures.append(logical)
    )
    monkeypatch.setattr(
        wap.TaskSdkApi,
        "task_states",
        lambda self, dag, run: {wap_schedules.START_TASK: start_state},
    )
    from airflow.sdk.exceptions import AirflowFailException

    dag_run = SimpleNamespace(dag_id=naming.REQUESTS_DAG_ID, conf={"logical_run_id": "request-9"})
    try:
        wap_schedules.finish_batch(ti=Ti(), dag_run=dag_run, run_id="request__request-9")
    except AirflowFailException:
        assert start_state == "failed"
    assert failures == (["request-9"] if recorded else [])


def test_the_sweep_keeps_requests_waiting_for_their_run_and_clears_leftovers(monkeypatch, tmp_path):
    """A long backfill's later requests wait for the DAG's active-run limit."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    from phlo.orchestrators.wap import serial
    from phlo.orchestrators.wap.serial import WapLaunchQueue, request_launch

    queue = WapLaunchQueue(tmp_path)
    waiting, done = (
        request_launch(queue, assets=["orders"], requested_by="a", request_id=name).logical_run_id
        for name in ("waiting", "done")
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report={done: {"status": "launch_rejected"}}.get),
    )
    states = {naming.request_dag_run_id(waiting): "queued"}
    monkeypatch.setattr(wap.TaskSdkApi, "dag_run_state", lambda self, dag, run: states.get(run))
    kept: list = []
    monkeypatch.setattr(WapLaunchQueue, "keep_waiting", lambda self, logical: kept.append(logical))
    monkeypatch.setattr(serial, "record_failed_request", lambda *a: pytest.fail("failed"))
    monkeypatch.setattr(wap_schedules, "SWEEP_GRACE_SECONDS", 0.0)

    assert wap_schedules.unstarted_requests() == []
    assert kept == [waiting]
    assert queue.get(done) is None  # given an outcome already: it waits for nothing


def test_the_sweep_gives_an_expired_request_an_outcome(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    from phlo.orchestrators.wap import serial
    from phlo.orchestrators.wap.serial import WapLaunchQueue

    monkeypatch.setattr(WapLaunchQueue, "drop_stale", lambda self: ["request-old", "cron-old"])
    failed: list = []
    monkeypatch.setattr(
        serial, "record_failed_request", lambda logical, error: failed.append(logical)
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report=lambda _logical: None),
    )
    assert wap_schedules.unstarted_requests() == []
    assert failed == ["request-old"]


def test_finish_settles_a_prepared_request_whose_start_died_before_its_run(monkeypatch):
    """Prepared (report launched), then the start task died: no run ever started."""
    from phlo.orchestrators.wap import serial

    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch._evidence",
        lambda: SimpleNamespace(read_report=lambda _l: {"status": "launched"}),
    )
    monkeypatch.setattr(serial, "record_failed_request", lambda *a: pytest.fail("rewrote"))
    recorded: list = []
    monkeypatch.setattr(
        wap, "record_batch_runs", lambda lid, runs, complete: recorded.append((lid, runs, complete))
    )
    monkeypatch.setattr(
        wap.TaskSdkApi, "task_states", lambda self, dag, run: {wap_schedules.START_TASK: "failed"}
    )
    from airflow.sdk.exceptions import AirflowFailException

    dag_run = SimpleNamespace(dag_id=naming.REQUESTS_DAG_ID, conf={"logical_run_id": "request-7"})
    with pytest.raises(AirflowFailException):
        wap_schedules.finish_batch(ti=Ti(), dag_run=dag_run, run_id="request__request-7")
    assert recorded == [("request-7", [], False)]


@pytest.fixture
def overtaking(monkeypatch, tmp_path):
    """Batches whose container is paused while they prepare, ``times`` times in all."""
    import os

    from phlo.orchestrators.wap import serial
    from phlo.orchestrators.wap.launch import write_wap_report

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    other = serial.WapLaunchQueue(tmp_path)
    remembered: list = []
    monkeypatch.setattr(alerting, "remember_watch_change", lambda *seen: remembered.append(seen))
    state = SimpleNamespace(times=1, prepared=[], remembered=remembered, evidence=other.evidence)

    def start_batch(assets, **kwargs):
        logical = kwargs["logical_run_id"]
        state.prepared.append(logical)
        if len(state.prepared) <= state.times:
            os.utime(other._path(logical), (0, 0))
            manual = f"manual-{len(state.prepared)}"
            assert other.start(other.enqueue(manual, assets, joinable=False, held=True)) == []
            other.dequeue(manual)
        assert write_wap_report(logical, status="launched")
        return wap.WapBatch(
            launch=SimpleNamespace(branch="pipeline-run-x", tags={}),
            batch_id=f"batch-{logical}",
            extra_tags={},
        )

    monkeypatch.setattr(wap, "start_batch", start_batch)
    return state


@pytest.mark.parametrize("kind", ["cron", "watch"])
def test_an_overtaken_batch_goes_back_in_line_and_launches(overtaking, kind):
    """Its container was paused meanwhile, and another launch of its assets started."""
    result = wap_schedules.start_batch(
        kind, "x", RUNS, PARTITIONS, watched_asset="orders", **_context(source_changed="v2")
    )
    overtaken, launched = overtaking.prepared
    assert overtaking.evidence.read_report(overtaken)["status"] == "failed"
    assert result["logical_run_id"] == launched != overtaken
    assert len(overtaking.remembered) == 1


def test_a_watched_change_that_no_launch_covered_is_launched_on_the_next_look(overtaking):
    """Its task died after the launch was overtaken, so only the report says what happened."""
    with pytest.MonkeyPatch.context() as patch:
        # The task ends here: it never gets to another attempt.
        patch.setattr(wap_schedules, "LAUNCH_ATTEMPTS", 1)
        with pytest.raises(RuntimeError, match="Nothing ran"):
            _look()
    assert overtaking.remembered == []

    result = _look()

    assert result["logical_run_id"] == overtaking.prepared[-1] != overtaking.prepared[0]
    assert overtaking.remembered == [("orders", "v2")]


def _look():
    return wap_schedules.start_batch(
        "watch", "x", RUNS, PARTITIONS, watched_asset="orders", **_context(source_changed="v2")
    )


def test_a_change_whose_launch_is_still_prepared_is_not_remembered(overtaking):
    from airflow.sdk.exceptions import AirflowSkipException
    from phlo.orchestrators.wap.launch import write_wap_report

    overtaking.times = 0
    first = wap_schedules.logical_run_id("watch", "x", "v2")
    assert write_wap_report(first, status="branch_created")
    with pytest.raises(AirflowSkipException, match="being prepared"):
        _look()
    assert overtaking.remembered == []
    # Ten minutes later promotion settles it: its task died before its runs.
    assert write_wap_report(first, status="launch_rejected", failure_reason="launch_abandoned")
    assert _look()["logical_run_id"] != first
    assert overtaking.remembered == [("orders", "v2")]


def test_an_overtaken_batch_leaves_the_place_of_another_task_alone(overtaking, monkeypatch):
    """A second run of the same trigger is in line with the next attempt already."""
    from phlo.orchestrators.wap import serial

    queue = serial.project_launch_queue()
    second = wap_schedules.logical_run_id("watch", "x", "v2#2")
    latest = wap_schedules._latest_attempt

    def while_another_task_queues(*trigger):
        found = latest(*trigger)
        if found[0] == second:
            queue.enqueue(second, ["orders", "events"], held=True)
            monkeypatch.setattr(serial.WapLaunchQueue, "enqueue", stop)
        return found

    def stop(*_args, **_kwargs):
        raise InterruptedError("the task stops before it is in line again")

    monkeypatch.setattr(wap_schedules, "_latest_attempt", while_another_task_queues)
    with pytest.raises(InterruptedError):
        _look()
    assert [queued.logical_run_id for queued in queue.queued()] == [second]


def test_a_batch_that_is_overtaken_every_time_fails_in_the_end(overtaking):
    from phlo.orchestrators.wap.serial import StartOvertaken

    overtaking.times = 99
    with pytest.raises(StartOvertaken):
        _look()
    assert len(set(overtaking.prepared)) == wap_schedules.LAUNCH_ATTEMPTS
    assert overtaking.remembered == []
