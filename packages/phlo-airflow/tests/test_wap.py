"""Write-Audit-Publish on Airflow: batches, the run store promotion reads, and wiring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import AssetSpec, RunSpec

from phlo_airflow import platform, runs, wap

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
TAGS = {"phlo/run_id": "airflow-abc", "phlo/wap_branch": "pipeline-run-airflow-abc"}


def _dag_run(dag_id, run_id, state, *, batch="airflow-batch-abc", ended=NOW, tags=TAGS):
    return SimpleNamespace(
        dag_id=dag_id,
        run_id=run_id,
        state=state,
        conf={"tags": {**tags, wap.BATCH_TAG: batch}} if batch else {"tags": {}},
        start_date=ended - timedelta(minutes=5) if ended else None,
        end_date=ended,
    )


@pytest.fixture
def store(monkeypatch):
    rows: list = []
    reports: dict = {}
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, repository_location_name="phlo"),
    )
    monkeypatch.setattr(
        "phlo.wap_evidence.WapEvidence.read_report", lambda self, lid: reports.get(lid)
    )
    run_store = wap.AirflowWapRunStore(now=NOW)
    monkeypatch.setattr(run_store, "_dag_runs", lambda updated_after=None: list(rows))
    return SimpleNamespace(store=run_store, rows=rows, reports=reports)


def test_batch_is_unfinished_until_its_recorded_runs_finish(store):
    store.rows += [
        _dag_run("phlo_a", "r1", "success"),
        _dag_run("phlo_b", "r2", "running", ended=None),
    ]
    store.reports["airflow-abc"] = {"airflow_batch_runs": [["phlo_a", "r1"], ["phlo_b", "r2"]]}
    assert list(store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))) == []

    store.rows[1] = _dag_run("phlo_b", "r2", "success")
    (view,) = store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))
    assert (view.run_id, view.status, view.location) == ("airflow-batch-abc", "success", "phlo")
    assert view.tags["phlo/run_id"] == "airflow-abc"
    assert wap.BATCH_TAG in view.tags


def test_one_failed_run_fails_the_batch(store):
    store.rows += [_dag_run("phlo_a", "r1", "success"), _dag_run("phlo_b", "r2", "failed")]
    store.reports["airflow-abc"] = {"airflow_batch_runs": [["phlo_a", "r1"], ["phlo_b", "r2"]]}
    (view,) = store.store.terminal_runs_by_id(["airflow-batch-abc"])
    assert view.status == "failure"


def test_batch_waits_for_runs_the_launcher_recorded_but_airflow_has_not_shown(store):
    store.rows += [_dag_run("phlo_a", "r1", "success")]
    store.reports["airflow-abc"] = {"airflow_batch_runs": [["phlo_a", "r1"], ["phlo_b", "r2"]]}
    assert list(store.store.terminal_runs_by_id(["airflow-batch-abc"])) == []


def test_abandoned_batch_fails_after_an_hour_and_never_publishes(store):
    store.rows += [_dag_run("phlo_a", "r1", "success", ended=NOW - timedelta(minutes=30))]
    assert list(store.store.terminal_runs_by_id(["airflow-batch-abc"])) == []
    store.rows[0] = _dag_run("phlo_a", "r1", "success", ended=NOW - timedelta(hours=2))
    (view,) = store.store.terminal_runs_by_id(["airflow-batch-abc"])
    assert view.status == "failure"


def test_runs_outside_a_batch_are_ignored(store):
    store.rows += [_dag_run("phlo_a", "r1", "success", batch=None)]
    assert list(store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))) == []
    assert store.store.check_records("airflow-batch-abc") is None


def test_runs_with_logical_id(store):
    store.rows += [
        _dag_run("phlo_a", "r1", "success"),
        _dag_run("phlo_a", "r9", "success", batch="airflow-batch-other", tags={"phlo/run_id": "x"}),
    ]
    views = list(store.store.runs_with_logical_id("airflow-abc"))
    assert [view.run_id for view in views] == ["airflow-batch-abc"]


def test_evidence_source_reports_missing_then_the_outcome(store):
    source = store.store.evidence_source(project_id="demo")
    missing = source.observe_run("demo", "airflow-batch-abc")
    assert missing.lookup_outcome.value == "absent"
    store.rows += [_dag_run("phlo_a", "r1", "success")]
    store.reports["airflow-abc"] = {"airflow_batch_runs": [["phlo_a", "r1"]]}
    seen = source.observe_run("demo", "airflow-batch-abc")
    assert (seen.status, seen.provider, seen.run_id) == ("success", "airflow", "airflow-abc")
    with pytest.raises(ValueError, match="another project"):
        source.observe_run("other", "airflow-batch-abc")


def test_approval_assets_are_the_ones_declared_approve():
    from phlo.wap_approval import approval_tags

    held = AssetSpec(
        key="payouts", group=None, description=None, tags=approval_tags(True), run=None
    )
    free = AssetSpec(key="orders", group=None, description=None, run=None)
    assert wap.approval_assets([held, free]) == frozenset({"payouts"})


def test_start_batch_registers_the_batch_before_anything_runs(monkeypatch):
    recorded: dict = {}
    reports: list = []

    class Launch:
        logical_run_id = ""
        branch = "pipeline-run-x"
        strategy = "branch"
        tags = {"phlo/run_id": "x"}

        def record_launch_result(self, **fields):
            recorded.update(fields)
            return True

    def prepare(*, logical_run_id, environment=None):
        launch = Launch()
        launch.logical_run_id = logical_run_id
        return launch

    monkeypatch.setattr(wap, "prepare_wap_launch", prepare)
    monkeypatch.setattr(wap, "write_wap_report", lambda lid, **fields: reports.append(fields))
    batch = wap.start_batch(["orders"])
    assert recorded == {"status": "launched", "dagster_run_id": batch.batch_id}
    assert batch.batch_id.startswith(wap.BATCH_PREFIX)
    assert batch.tags[wap.BATCH_TAG] == batch.batch_id
    assert reports == [{"orchestrator": "airflow", "airflow_batch_assets": ["orders"]}]

    wap.finish_batch(batch, [("phlo_orders", "r1"), ("phlo_never", None)])
    assert reports[-1] == {"airflow_batch_runs": [["phlo_orders", "r1"]]}


def test_unrecorded_launch_runs_nothing(monkeypatch):
    launch = SimpleNamespace(branch="pipeline-run-x", record_launch_result=lambda **fields: False)
    monkeypatch.setattr(wap, "prepare_wap_launch", lambda **kwargs: launch)
    with pytest.raises(RuntimeError, match="nothing ran"):
        wap.start_batch(["orders"])


def test_materialize_stages_every_run_on_one_batch(monkeypatch):
    asset = AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=lambda c: []))
    monkeypatch.setattr(runs, "_load", lambda: ([asset], {"orders": "phlo_orders"}))
    batch = SimpleNamespace(
        batch_id="airflow-batch-1",
        tags={"phlo/run_id": "airflow-1", wap.BATCH_TAG: "airflow-batch-1"},
        launch=SimpleNamespace(logical_run_id="airflow-1", branch="b", strategy="branch"),
    )
    finished: list = []
    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    monkeypatch.setattr(wap, "start_batch", lambda keys: batch)
    monkeypatch.setattr(wap, "finish_batch", lambda b, ran: finished.append(list(ran)))
    triggered: list = []

    def trigger(run, tags):
        triggered.append(tags)
        run.run_id = "r1"

    def wait(run, timeout, emit):
        run.state = "success"

    monkeypatch.setattr(runs, "_trigger", trigger)
    monkeypatch.setattr(runs, "_wait", wait)
    events: list = []
    code = runs.materialize(
        "orders",
        [None],
        tags={"team": "x"},
        keep_going=False,
        timeout=1,
        emit=events.append,
        refresh_contracts=False,
    )
    assert code == 0
    assert triggered == [{"team": "x", **batch.tags}]
    assert finished == [[("phlo_orders", "r1")]]
    assert [e["event"] for e in events] == [
        "plan",
        "wap_staged",
        "started",
        "finished",
        "wap_batch_finished",
    ]


def test_wap_projects_get_promotion_and_cleanup_dags(monkeypatch):
    monkeypatch.setattr("phlo.alerts.alerts_enabled", lambda: False)
    monkeypatch.setattr("phlo.retention.collect_policies", lambda: [])
    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    dags = {dag.dag_id: dag for dag in platform.platform_dags([])}
    assert set(dags) == {platform.WAP_DAG, platform.WAP_CLEANUP_DAG}
    assert [t.task_id for t in dags[platform.WAP_DAG].tasks] == ["promote"]
    monkeypatch.setattr(wap, "wap_enabled", lambda: False)
    assert platform.platform_dags([]) == []


def test_promotion_tick_keeps_its_cursor(monkeypatch):
    stored: dict = {"phlo_wap_promotion_cursor": "2026-12-17T11:00:00+00:00"}
    calls: list = []

    class Variable:
        @staticmethod
        def get(key, default=None):
            return stored.get(key, default)

        @staticmethod
        def set(key, value):
            stored[key] = value

    monkeypatch.setattr("airflow.sdk.Variable", Variable)
    monkeypatch.setattr(wap, "AirflowWapRunStore", lambda: "store")

    def promote(store, *, cursor, approval_policy):
        calls.append((store, cursor))
        return "2026-12-17T12:00:00+00:00"

    monkeypatch.setattr("phlo.orchestrators.wap.promotion.promote_wap_runs", promote)
    assert platform.promote_wap([]) == "2026-12-17T12:00:00+00:00"
    assert calls == [("store", "2026-12-17T11:00:00+00:00")]
    assert stored["phlo_wap_promotion_cursor"] == "2026-12-17T12:00:00+00:00"
