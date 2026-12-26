"""Write-Audit-Publish on Airflow: batches, the run store promotion reads, and wiring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import AssetSpec, RunSpec

from phlo_airflow import platform, runs, wap

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
TAGS = {"phlo/run_id": "airflow-abc", "phlo/wap_branch": "pipeline-run-airflow-abc"}


class FakeAirflow:
    """Run states and task results as the Task SDK would return them."""

    def __init__(self):
        self.states: dict = {}
        self.summaries: dict = {}
        self.tasks: dict = {}

    def dag_run_state(self, dag_id, run_id):
        return self.states.get((dag_id, run_id))

    def task_states(self, dag_id, run_id):
        return self.tasks.get((dag_id, run_id), {})

    def task_summaries(self, dag_id, run_id):
        return self.summaries.get((dag_id, run_id), [])


def _report(**fields):
    return {
        "run_id": "airflow-abc",
        "orchestrator": "airflow",
        "dagster_run_id": "airflow-batch-abc",
        "launch_tags": TAGS,
        "created_at": (NOW - timedelta(minutes=10)).isoformat(),
        "airflow_batch_assets": ["a", "b"],
        **fields,
    }


@pytest.fixture
def store(monkeypatch):
    reports: list = []
    written: list = []
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, repository_location_name="phlo"),
    )
    monkeypatch.setattr(wap, "_reports", lambda: list(reports))
    monkeypatch.setattr(wap, "write_wap_report", lambda lid, **f: written.append(f) or True)
    airflow = FakeAirflow()
    return SimpleNamespace(
        store=wap.AirflowWapRunStore(api=airflow, now=NOW),
        reports=reports,
        airflow=airflow,
        written=written,
    )


RUNS = [["phlo_a", "r1"], ["phlo_b", "r2"]]


def test_batch_is_unfinished_until_its_recorded_runs_finish(store):
    store.reports.append(_report(airflow_batch_runs=RUNS))
    store.airflow.states = {("phlo_a", "r1"): "success", ("phlo_b", "r2"): "running"}
    assert list(store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))) == []

    store.airflow.states[("phlo_b", "r2")] = "success"
    (view,) = store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))
    assert (view.run_id, view.status, view.location) == ("airflow-batch-abc", "success", "phlo")
    assert view.tags["phlo/run_id"] == "airflow-abc"
    assert view.tags[wap.BATCH_TAG] == "airflow-batch-abc"
    assert view.asset_selection == ["a", "b"]
    # The first sighting of the finished batch is recorded once.
    assert store.written == [{"airflow_batch_terminal_at": NOW.isoformat()}]


def test_batches_seen_finished_before_the_cursor_are_not_rescanned(store):
    store.reports.append(
        _report(
            airflow_batch_runs=RUNS,
            airflow_batch_terminal_at=(NOW - timedelta(hours=2)).isoformat(),
        )
    )
    store.airflow.states = {("phlo_a", "r1"): "success", ("phlo_b", "r2"): "success"}
    assert list(store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))) == []
    assert [v.status for v in store.store.terminal_runs_by_id(["airflow-batch-abc"])] == ["success"]


def test_one_failed_run_fails_the_batch(store):
    store.reports.append(_report(airflow_batch_runs=RUNS))
    store.airflow.states = {("phlo_a", "r1"): "success", ("phlo_b", "r2"): "failed"}
    (view,) = store.store.terminal_runs_by_id(["airflow-batch-abc"])
    assert view.status == "failure"


def test_unknown_run_state_keeps_the_batch_open(store):
    store.reports.append(_report(airflow_batch_runs=RUNS))
    store.airflow.states = {("phlo_a", "r1"): "success"}
    assert list(store.store.terminal_runs_by_id(["airflow-batch-abc"])) == []


@pytest.mark.parametrize("trigger", ["cron", "watch"])
def test_a_batch_whose_schedule_was_removed_fails_at_once(store, trigger):
    """Airflow never ends it, and later runs of its tables would wait for hours."""
    tag = {"cron": "phlo/schedule_name", "watch": "phlo/sensor_name"}[trigger]
    store.reports.append(
        _report(
            airflow_batch_tags={"phlo/trigger": trigger, tag: "phlo_wap_cron_old"},
            airflow_batch_deadline=(NOW + timedelta(hours=18)).isoformat(),
        )
    )

    def views(*dag_ids):
        batches = wap.AirflowWapRunStore(api=store.airflow, now=NOW, dag_ids=dag_ids)
        return [view.status for view in batches.terminal_runs(updated_after=NOW)]

    assert views("phlo_wap_cron_old") == []
    assert views("phlo_wap_cron_new") == ["failure"]


def test_a_batch_whose_asset_was_removed_while_it_ran_fails(store):
    store.reports.append(_report(airflow_batch_runs=RUNS))
    store.airflow.states = {("phlo_a", "r1"): "success", ("phlo_b", "r2"): "running"}
    left = wap.AirflowWapRunStore(api=store.airflow, now=NOW, dag_ids={"phlo_a"})
    assert [view.status for view in left.terminal_runs(updated_after=NOW)] == ["failure"]
    # A run that ended before its asset went counts as it ended.
    store.airflow.states[("phlo_b", "r2")] = "success"
    assert [view.status for view in left.terminal_runs(updated_after=NOW)] == ["success"]


def test_abandoned_batch_fails_after_its_deadline_and_never_publishes(store):
    store.reports.append(_report(airflow_batch_deadline=(NOW + timedelta(minutes=5)).isoformat()))
    assert list(store.store.terminal_runs_by_id(["airflow-batch-abc"])) == []
    store.reports[0] = _report(airflow_batch_deadline=(NOW - timedelta(minutes=5)).isoformat())
    (view,) = store.store.terminal_runs_by_id(["airflow-batch-abc"])
    assert view.status == "failure"


def test_check_records_come_from_task_summaries(store):
    store.reports.append(_report(airflow_batch_runs=[["phlo_a", "r1"]]))
    store.airflow.summaries[("phlo_a", "r1")] = [
        ("materialize", {"checks": [{"passed": True, "severity": "info"}]}),
        ("check_fresh", '{"checks": [{"passed": false, "severity": "warn"}]}'),
        ("check_nn", {"checks": [{"passed": False, "candidate": {"hash": "h"}}]}),
    ]
    records = store.store.check_records("airflow-batch-abc")
    assert [(r["passed"], r["severity"], r["blocking"]) for r in records] == [
        (True, "error", True),
        (False, "warn", False),
        (False, "error", True),
    ]
    assert records[2]["candidate"] == {"hash": "h"}
    assert store.store.check_records("airflow-batch-other") is None


def test_runs_with_logical_id(store):
    store.reports.append(_report(airflow_batch_runs=RUNS))
    store.reports.append(_report(run_id="other", dagster_run_id="airflow-batch-other"))
    views = list(store.store.runs_with_logical_id("airflow-abc"))
    assert [view.run_id for view in views] == ["airflow-batch-abc"]


def test_evidence_source_reports_missing_then_the_outcome(store):
    source = store.store.evidence_source(project_id="demo")
    missing = source.observe_run("demo", "airflow-batch-abc")
    assert missing.lookup_outcome.value == "absent"
    store.reports.append(_report(airflow_batch_runs=[["phlo_a", "r1"]]))
    store.airflow.states = {("phlo_a", "r1"): "success"}
    store.airflow.tasks = {("phlo_a", "r1"): {"materialize": "success", "check_x": "failed"}}
    seen = source.observe_run("demo", "airflow-batch-abc")
    assert (seen.status, seen.provider, seen.run_id) == ("success", "airflow", "airflow-abc")
    assert [event.event_type for event in seen.events] == ["run.terminal"]
    assert seen.events[0].payload["status"] == "success"
    assert sorted((s.asset, s.metrics["task_id"], str(s.status)) for s in seen.stages) == [
        ("a", "check_x", "failed"),
        ("a", "materialize", "success"),
    ]
    assert {s.stage_type for s in seen.stages} == {"airflow_task"}
    with pytest.raises(ValueError, match="another project"):
        source.observe_run("other", "airflow-batch-abc")


def test_reports_are_the_airflow_batches(monkeypatch, tmp_path):
    from phlo.orchestrators.wap import launch

    reports = {
        "airflow-1": {"orchestrator": "airflow", "dagster_run_id": "airflow-batch-1"},
        "dagster-1": {"dagster_run_id": "d-1"},
    }
    evidence = SimpleNamespace(directory=tmp_path, read_report=lambda lid: reports.get(lid))
    for name in reports:
        (tmp_path / f"{name}.json").write_text("{}")
    monkeypatch.setattr(launch, "_evidence", lambda: evidence)
    assert wap._reports() == [reports["airflow-1"]]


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

    sealed = []

    def prepare(*, logical_run_id, environment=None, asset_selection=None):
        sealed.append(asset_selection)
        launch = Launch()
        launch.logical_run_id = logical_run_id
        return launch

    monkeypatch.setattr(wap, "prepare_wap_launch", prepare)
    monkeypatch.setattr(
        wap, "write_wap_report", lambda lid, **fields: reports.append(fields) or True
    )
    batch = wap.start_batch(["orders"])
    assert recorded == {"status": "launched", "dagster_run_id": batch.batch_id}
    assert batch.batch_id.startswith(wap.BATCH_PREFIX)
    assert batch.tags[wap.BATCH_TAG] == batch.batch_id
    (first,) = reports
    assert first["orchestrator"] == "airflow"
    assert first["airflow_batch_assets"] == ["orders"]
    assert sealed == [["orders"]]
    assert "airflow_batch_deadline" in first

    wap.finish_batch(batch, [("phlo_orders", "r1"), ("phlo_never", None)])
    assert reports[-1] == {
        "airflow_batch_runs": [["phlo_orders", "r1"]],
        "airflow_batch_incomplete": False,
    }


def test_unrecorded_launch_runs_nothing(monkeypatch):
    launch = SimpleNamespace(branch="pipeline-run-x", record_launch_result=lambda **fields: False)
    monkeypatch.setattr(wap, "prepare_wap_launch", lambda **kwargs: launch)
    monkeypatch.setattr(wap, "write_wap_report", lambda lid, **fields: True)
    with pytest.raises(RuntimeError, match="nothing ran"):
        wap.start_batch(["orders"])


def test_materialize_stages_every_run_on_one_batch(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    asset = AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=lambda c: []))
    monkeypatch.setattr(runs, "_load", lambda: ([asset], {"orders": "phlo_orders"}))
    batch = SimpleNamespace(
        batch_id="airflow-batch-1",
        tags={"phlo/run_id": "airflow-1", wap.BATCH_TAG: "airflow-batch-1"},
        launch=SimpleNamespace(logical_run_id="airflow-1", branch="b", strategy="branch"),
    )
    finished: list = []
    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    monkeypatch.setattr(wap, "start_batch", lambda keys, **kwargs: batch)
    monkeypatch.setattr(wap, "finish_batch", lambda b, ran, **_: finished.append(list(ran)))
    monkeypatch.setattr(wap, "extend_deadline", lambda b, timeout: None)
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


@pytest.mark.parametrize(
    ("state", "report", "code", "reason"),
    [
        ("success", {"status": "promoted", "target_hash_after": "abc"}, 0, "published"),
        (
            "success",
            {"status": "promotion_blocked", "failure_reason": "asset_checks_failed"},
            1,
            "asset_checks_failed",
        ),
        ("failed", {"status": "launched"}, 1, "airflow_run_failed"),
    ],
)
def test_materialize_wait_follows_the_batch_until_it_settles(
    monkeypatch, tmp_path, state, report, code, reason
):
    from phlo.wap_evidence import WapEvidence

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    asset = AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=lambda c: []))
    monkeypatch.setattr(runs, "_load", lambda: ([asset], {"orders": "phlo_orders"}))
    batch = SimpleNamespace(
        batch_id="airflow-batch-1",
        tags={"phlo/run_id": "airflow-1"},
        launch=SimpleNamespace(logical_run_id="airflow-1", branch="b", strategy="branch"),
    )
    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    monkeypatch.setattr(wap, "start_batch", lambda keys, **kwargs: batch)
    monkeypatch.setattr(wap, "finish_batch", lambda b, ran, **_: None)
    monkeypatch.setattr(wap, "extend_deadline", lambda b, timeout: None)
    monkeypatch.setattr(runs, "_trigger", lambda run, tags: setattr(run, "run_id", "r1"))
    monkeypatch.setattr(runs, "_wait", lambda run, timeout, emit: setattr(run, "state", state))
    monkeypatch.setattr(WapEvidence, "read_report", lambda self, logical: report)
    events: list = []
    result = runs.materialize(
        "orders",
        [None],
        tags={},
        keep_going=False,
        timeout=5,
        emit=events.append,
        refresh_contracts=False,
        wait=True,
    )
    assert result == code
    (outcome,) = [e for e in events if e["event"] == "wap_outcome"]
    assert outcome["reason_code"] == reason
    assert outcome["published"] is (code == 0)


def test_wap_projects_get_promotion_and_cleanup_dags(monkeypatch):
    monkeypatch.setattr("phlo.alerts.alerts_enabled", lambda: False)
    monkeypatch.setattr("phlo.retention.collect_policies", list)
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
    monkeypatch.setattr(wap, "AirflowWapRunStore", lambda **_kwargs: "store")

    def promote(store, *, cursor, approval_policy, asset_tags):
        calls.append((store, cursor, asset_tags))
        return "2026-12-17T12:00:00+00:00"

    monkeypatch.setattr("phlo.orchestrators.wap.promotion.promote_wap_runs", promote)
    assert platform.promote_wap([]) == "2026-12-17T12:00:00+00:00"
    assert calls == [("store", "2026-12-17T11:00:00+00:00", {})]
    assert stored["phlo_wap_promotion_cursor"] == "2026-12-17T12:00:00+00:00"


def test_adapter_contributes_the_airflow_terminal_evidence():
    from phlo_airflow.adapter import AirflowOrchestratorAdapter

    (spec,) = AirflowOrchestratorAdapter().get_evidence_profile_contributions()
    contribution = spec.provider
    assert (spec.name, contribution.provider) == ("airflow.terminal", "airflow")
    assert contribution.requires_terminal_event
    assert [record.family for record in contribution.required_records] == ["resource"]


def test_batch_that_started_no_run_fails_and_never_publishes(store):
    store.reports.append(_report(airflow_batch_runs=[]))
    (view,) = store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))
    assert view.status == "failure"


def test_batch_tags_name_the_schedule_and_never_override_launch_tags(store):
    store.reports.append(
        _report(
            airflow_batch_runs=RUNS,
            airflow_batch_tags={"phlo/schedule_name": "phlo_wap_cron_x", "phlo/run_id": "forged"},
        )
    )
    store.airflow.states = {("phlo_a", "r1"): "success", ("phlo_b", "r2"): "success"}
    (view,) = store.store.terminal_runs(updated_after=NOW - timedelta(hours=1))
    assert view.tags["phlo/schedule_name"] == "phlo_wap_cron_x"
    assert view.tags["phlo/run_id"] == "airflow-abc"


def test_a_manual_batch_waits_in_line_behind_an_open_run_of_its_assets(monkeypatch, tmp_path):
    import json
    from datetime import UTC, datetime

    from phlo.orchestrators.wap import serial
    from phlo.wap_evidence import WapEvidence

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    evidence = WapEvidence(tmp_path)
    evidence.directory.mkdir(parents=True)
    report = evidence.report_path("airflow-scheduled")
    report.write_text(
        json.dumps(
            {
                "status": "launched",
                "created_at": datetime.now(UTC).isoformat(),
                "airflow_batch_assets": ["orders"],
            }
        )
    )
    started: list = []

    def start(keys, **kwargs):
        started.append(kwargs["logical_run_id"])
        return SimpleNamespace(
            batch_id="airflow-batch-1",
            launch=SimpleNamespace(
                logical_run_id=kwargs["logical_run_id"], branch="b", strategy="branch"
            ),
        )

    def settle(seconds):
        assert started == []  # nothing is staged while the scheduled run is open
        report.write_text(report.read_text().replace('"launched"', '"promoted"'))

    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    monkeypatch.setattr(wap, "start_batch", start)
    monkeypatch.setattr(serial, "_sleep", settle)
    events: list = []

    batch = runs._start_wap_batch(["orders"], events.append, timeout=60)

    assert [e["event"] for e in events] == ["wap_waiting", "wap_staged"]
    assert events[0]["waiting_for"] == ["airflow-scheduled"]
    assert started == [batch.launch.logical_run_id]
    assert serial.WapLaunchQueue(tmp_path).queued() == []


def test_a_batch_its_launcher_left_incomplete_never_publishes(store):
    """Ctrl-C before every planned run started: the runs that did start do not publish."""
    store.reports.append(_report(airflow_batch_runs=RUNS[:1], airflow_batch_incomplete=True))
    store.airflow.states = {("phlo_a", "r1"): "running"}
    assert list(store.store.terminal_runs(updated_after=NOW - timedelta(days=1))) == []
    store.airflow.states = {("phlo_a", "r1"): "success"}
    [run] = store.store.terminal_runs(updated_after=NOW - timedelta(days=1))
    assert run.status == "failure"


def test_an_interrupted_materialize_records_its_batch_as_incomplete(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assets = [
        AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=lambda c: [])),
        AssetSpec(
            key="summary",
            group=None,
            description=None,
            deps={"orders"},
            run=RunSpec(fn=lambda c: []),
        ),
    ]
    monkeypatch.setattr(
        runs, "_load", lambda: (assets, {"orders": "phlo_orders", "summary": "phlo_summary"})
    )
    batch = SimpleNamespace(
        batch_id="airflow-batch-1",
        tags={"phlo/run_id": "airflow-1", wap.BATCH_TAG: "airflow-batch-1"},
        launch=SimpleNamespace(logical_run_id="airflow-1", branch="b", strategy="branch"),
    )
    finished: list = []
    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    monkeypatch.setattr(wap, "start_batch", lambda keys, **kwargs: batch)
    monkeypatch.setattr(
        wap, "finish_batch", lambda b, ran, **kw: finished.append((list(ran), kw["complete"]))
    )
    monkeypatch.setattr(wap, "extend_deadline", lambda b, timeout: None)

    def trigger(run, tags):
        run.run_id = f"r-{run.dag_id}"

    def wait(run, timeout, emit):
        raise KeyboardInterrupt  # Ctrl-C while the first run is going

    monkeypatch.setattr(runs, "_trigger", trigger)
    monkeypatch.setattr(runs, "_wait", wait)
    with pytest.raises(KeyboardInterrupt):
        runs.materialize(
            "orders+",
            [None],
            tags={},
            keep_going=False,
            timeout=1,
            emit=lambda _e: None,
            refresh_contracts=False,
        )
    assert finished == [([("phlo_orders", "r-phlo_orders"), ("phlo_summary", None)], False)]


def test_a_timed_out_run_without_keep_going_records_its_batch_as_incomplete(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assets = [
        AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=lambda c: [])),
        AssetSpec(
            key="summary",
            group=None,
            description=None,
            deps={"orders"},
            run=RunSpec(fn=lambda c: []),
        ),
    ]
    monkeypatch.setattr(
        runs, "_load", lambda: (assets, {"orders": "phlo_orders", "summary": "phlo_summary"})
    )
    batch = SimpleNamespace(
        batch_id="airflow-batch-1",
        tags={"phlo/run_id": "airflow-1", wap.BATCH_TAG: "airflow-batch-1"},
        launch=SimpleNamespace(logical_run_id="airflow-1", branch="b", strategy="branch"),
    )
    finished: list = []
    monkeypatch.setattr(wap, "wap_enabled", lambda: True)
    monkeypatch.setattr(wap, "start_batch", lambda keys, **kwargs: batch)
    monkeypatch.setattr(
        wap, "finish_batch", lambda b, ran, **kw: finished.append((list(ran), kw["complete"]))
    )
    monkeypatch.setattr(wap, "extend_deadline", lambda b, timeout: None)

    def trigger(run, tags):
        run.run_id = f"r-{run.dag_id}"

    def wait(run, timeout, emit):
        run.state = "timeout"  # still running in Airflow, so it may yet succeed

    monkeypatch.setattr(runs, "_trigger", trigger)
    monkeypatch.setattr(runs, "_wait", wait)
    code = runs.materialize(
        "orders+",
        [None],
        tags={},
        keep_going=False,
        timeout=1,
        emit=lambda _e: None,
        refresh_contracts=False,
    )
    assert code == 1
    assert finished == [([("phlo_orders", "r-phlo_orders"), ("phlo_summary", None)], False)]
