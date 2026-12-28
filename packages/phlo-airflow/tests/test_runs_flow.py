"""``python -m phlo_airflow.runs``: start runs, follow them and report, with Airflow faked."""

from __future__ import annotations

import contextlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import AssetSpec, PartitionSpec, RunSpec

from phlo_airflow import runs
from phlo_airflow.naming import asset_dag_ids


def _asset(key, deps=()):
    return AssetSpec(
        key=key, group="sales", description=None, deps=list(deps), run=RunSpec(fn=lambda c: [])
    )


ASSETS = [_asset("raw_orders"), _asset("orders", ["raw_orders"])]


class _Query:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *_):
        return self

    def order_by(self, *_):
        return self

    def one_or_none(self):
        return self.rows[0] if self.rows else None

    def first(self):
        return self.rows[0] if self.rows else None

    def __iter__(self):
        return iter(self.rows)


class _Session:
    """Answers DagRun, TaskInstance and XCom reads the way Airflow's database would."""

    def __init__(self, dag_runs, tasks=(), xcom=None):
        self.dag_runs = dag_runs
        self.tasks = list(tasks)
        self.xcom = xcom

    def query(self, model):
        return _Query(self.dag_runs if model.__name__ == "DagRun" else self.tasks)

    def execute(self, _statement):
        return _Query([] if self.xcom is None else [(self.xcom,)])


@pytest.fixture
def airflow_db(monkeypatch):
    import airflow.utils.session

    holder = SimpleNamespace(session=_Session([]))

    @contextlib.contextmanager
    def create_session():
        yield holder.session

    monkeypatch.setattr(airflow.utils.session, "create_session", create_session)
    return holder


@pytest.fixture
def project(monkeypatch):
    monkeypatch.setattr(runs, "_load", lambda: (ASSETS, asset_dag_ids(ASSETS)))


def test_conf_carries_the_cli_trigger_tags_and_partition():
    run = runs.PlannedRun(dag_id="phlo_orders", assets=["orders"], partition="2026-12-01")
    assert runs._conf(run, {"a": "b"}) == {
        "tags": {"phlo/trigger": "cli", "a": "b"},
        "assets": ["orders"],
        "partition": "2026-12-01",
    }
    run.partition = None
    assert "partition" not in runs._conf(run, {})


def test_observe_reads_state_tasks_and_the_summary(airflow_db):
    run = runs.PlannedRun(dag_id="phlo_orders", assets=["orders"], partition=None, run_id="r1")
    runs._observe(run)
    assert run.state is None
    airflow_db.session = _Session(
        [SimpleNamespace(state="success")],
        [SimpleNamespace(task_id="materialize", state="success")],
        xcom=json.dumps({"rows": 3}),
    )
    runs._observe(run)
    assert (run.state, run.tasks, run.summary) == (
        "success",
        {"materialize": "success"},
        {"rows": 3},
    )


def test_wait_reports_task_changes_and_times_out(monkeypatch):
    states = iter([("running", "running"), ("running", "running"), ("success", "success")])

    def observe(run):
        run.state, run.tasks["materialize"] = next(states)

    monkeypatch.setattr(runs, "_observe", observe)
    monkeypatch.setattr(runs, "POLL_SECONDS", 0)
    events: list = []
    run = runs.PlannedRun(dag_id="phlo_orders", assets=["orders"], partition=None, run_id="r1")
    runs._wait(run, 60, events.append)
    assert [event["state"] for event in events] == ["running", "success"]

    monkeypatch.setattr(runs, "_observe", lambda run: None)
    stuck = runs.PlannedRun(dag_id="phlo_orders", assets=["orders"], partition=None, run_id="r2")
    runs._wait(stuck, -1, events.append)
    assert stuck.state == "timeout"


def test_materialize_runs_upstream_first_and_stops_at_a_failure(monkeypatch, project):
    started: list = []

    def trigger(run, tags):
        run.run_id = f"manual__{run.dag_id}"
        started.append((run.dag_id, tags))

    outcome = {"phlo_raw_orders": "failed", "phlo_orders": "success"}
    monkeypatch.setattr(runs, "_trigger", trigger)
    monkeypatch.setattr(runs, "_wait", lambda run, t, e: setattr(run, "state", outcome[run.dag_id]))
    monkeypatch.setattr(runs, "_refresh_contracts", lambda keys, emit: None)
    events: list = []
    code = runs.materialize(
        "raw_orders+", [None], tags={"k": "v"}, keep_going=False, timeout=5, emit=events.append
    )
    assert code == 1
    assert [dag for dag, _ in started] == ["phlo_raw_orders"]
    assert [e["event"] for e in events] == ["plan", "started", "finished"]

    started.clear()
    code = runs.materialize(
        "raw_orders+", [None], tags={}, keep_going=True, timeout=5, emit=events.append
    )
    assert code == 1
    assert [dag for dag, _ in started] == ["phlo_raw_orders", "phlo_orders"]
    assert started[0][1] == {}


def test_the_runs_of_several_days_say_that_they_belong_together(monkeypatch):
    daily = [replace(asset, partitions=PartitionSpec(kind="daily")) for asset in ASSETS[:1]]
    assets = [*daily, _asset("shops")]
    monkeypatch.setattr(runs, "_load", lambda: (assets, asset_dag_ids(assets)))
    given: list = []
    monkeypatch.setattr(runs, "_trigger", lambda run, tags: given.append(tags))
    monkeypatch.setattr(runs, "_wait", lambda run, t, e: setattr(run, "state", "success"))
    monkeypatch.setattr(runs, "_refresh_contracts", lambda keys, emit: None)
    days = ["2026-01-01", "2026-01-02"]
    runs.materialize(
        "raw_orders", days, tags={"k": "v"}, keep_going=False, timeout=5, emit=lambda _event: None
    )
    assert len(given) == 2 and given[0] == given[1]
    assert (given[0]["k"], given[0]["phlo/backfill_size"]) == ("v", "2")

    # A table without days is built once, however many days were named.
    given.clear()
    runs.materialize("shops", days, tags={}, keep_going=False, timeout=5, emit=lambda _event: None)
    assert given == [{}]


def test_contract_refresh_failure_is_a_warning(monkeypatch):
    import phlo.cli.commands.schema_migrate as schema_migrate

    events: list = []
    monkeypatch.setattr(schema_migrate, "refresh_contracts_for_selection", lambda **_: 2)
    runs._refresh_contracts(["orders"], events.append)

    def broken(**_):
        raise OSError("no contracts dir")

    monkeypatch.setattr(schema_migrate, "refresh_contracts_for_selection", broken)
    runs._refresh_contracts(["orders"], events.append)
    assert [e["event"] for e in events] == ["contracts_refreshed", "warning"]


def test_status_reports_the_newest_run_of_each_dag(airflow_db, project):
    finished = datetime(2026, 12, 17, tzinfo=UTC)
    airflow_db.session = _Session(
        [SimpleNamespace(state="success", run_id="manual__1", end_date=finished)]
    )
    events: list = []
    assert runs.status(events.append) == 0
    assert {e["dag_id"]: e["state"] for e in events} == {
        "phlo_orders": "success",
        "phlo_raw_orders": "success",
    }
    assert events[0]["finished_at"] == finished.isoformat()


def test_main_parses_tags_and_reports_selection_errors(monkeypatch, project, capsys):
    seen: dict = {}

    def materialize(selection, partitions, **kwargs):
        seen.update(selection=selection, partitions=partitions, **kwargs)
        return 0

    monkeypatch.setattr(runs, "materialize", materialize)
    assert runs.main(["materialize", "orders", "--tag", "a=b", "--no-contract-refresh"]) == 0
    assert (seen["partitions"], seen["tags"], seen["refresh_contracts"]) == (
        [None],
        {"a": "b"},
        False,
    )

    monkeypatch.undo()
    monkeypatch.setattr(runs, "_load", lambda: (ASSETS, asset_dag_ids(ASSETS)))
    assert runs.main(["materialize", "missing"]) == 2
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["event"] == "error"


def test_a_full_refresh_names_its_assets_and_refuses_those_that_cannot(monkeypatch):
    from dataclasses import replace

    from phlo.orchestrators.asset_selection import SelectionError

    able = [ASSETS[0], replace(ASSETS[1], tags={"phlo/full_refresh": "supported"})]
    monkeypatch.setattr(runs, "_load", lambda: (able, asset_dag_ids(able)))
    monkeypatch.setattr(runs, "_start_wap_batch", lambda *a, **k: None)
    started = []
    monkeypatch.setattr(runs, "_run_all", lambda _runs, tags, **_: started.append(tags) or 0)

    def run(selection):
        return runs.materialize(
            selection,
            [None],
            tags={"team": "a"},
            keep_going=False,
            timeout=1,
            emit=lambda _record: None,
            refresh_contracts=False,
            full_refresh=True,
        )

    assert run("orders") == 0
    assert started == [{"team": "a", "phlo/full_refresh_asset": "orders"}]
    with pytest.raises(SelectionError, match="No full refresh of raw_orders"):
        run("raw_orders,orders")
    assert len(started) == 1


@pytest.mark.parametrize("staged", [False, True])
def test_a_stopped_command_cancels_the_run_it_waits_for(monkeypatch, staged):
    """The run went on while the terminal said it was cancelled; a staged one is meant to."""
    cancelled: list[str | None] = []

    def stopped(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(runs, "_trigger", lambda run, _tags: setattr(run, "run_id", "r1"))
    monkeypatch.setattr(runs, "_wait", stopped)
    monkeypatch.setattr(runs, "_cancel", lambda run: cancelled.append(run.run_id))
    run = runs.PlannedRun(dag_id="phlo_orders", assets=["orders"], partition=None)
    with pytest.raises(KeyboardInterrupt):
        runs._run_all(
            [run],
            {},
            keep_going=False,
            timeout=5,
            emit=lambda _event: None,
            cancel_when_stopped=not staged,
        )
    assert cancelled == ([] if staged else ["r1"])


def test_what_is_turned_off_is_left_out_and_said(monkeypatch, airflow_db, turn_off):
    from phlo.orchestrators.turned_off import bind_turned_off

    turn_off("orders")
    assets = bind_turned_off(ASSETS)
    monkeypatch.setattr(runs, "_load", lambda: (assets, asset_dag_ids(assets)))
    started: list = []
    monkeypatch.setattr(runs, "_trigger", lambda run, tags: started.append(run.dag_id))
    monkeypatch.setattr(runs, "_wait", lambda run, t, e: setattr(run, "state", "success"))
    monkeypatch.setattr(runs, "_refresh_contracts", lambda keys, emit: None)
    events: list = []
    options = {"tags": {}, "keep_going": False, "timeout": 5, "emit": events.append}
    assert runs.materialize("raw_orders+", [None], **options) == 0
    assert started == ["phlo_raw_orders"]
    assert events[0] == {
        "event": "warning",
        "message": "Left out, because turned off: orders",
    }
    with pytest.raises(ValueError, match="orders is turned off"):
        runs.materialize("orders", [None], **options)
    events.clear()
    runs.status(events.append)
    assert {row["dag_id"]: row["turned_off"] for row in events} == {
        "phlo_orders": ["orders"],
        "phlo_raw_orders": [],
    }
