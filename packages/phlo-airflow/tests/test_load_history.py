"""Loads move in and out of Airflow's own tables without starting a run."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from phlo.capabilities.load_history import AssetLoad, LoadHistory, NoLoadHistory
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    RunGroupResult,
    RunGroupSpec,
    RunSpec,
)

from phlo_airflow import descriptor, execution, load_history, naming
from phlo_airflow.adapter import AirflowOrchestratorAdapter
from phlo_airflow.read_model import _materialization

FIRST = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
LATER = datetime(2026, 1, 5, 6, 7, tzinfo=UTC)
LOADS = [
    AssetLoad("orders", "2026-01-01", FIRST, "run-a"),
    AssetLoad("orders", "2026-01-02", LATER, None),
    AssetLoad("revenue", None, FIRST, "run-b"),
]


def _event(airflow_db, asset, at, **fields):
    from airflow.models.asset import AssetEvent, AssetModel
    from sqlalchemy import select

    model = airflow_db.scalar(select(AssetModel).where(AssetModel.name == asset))
    if model is None:
        model = AssetModel(name=asset, uri=naming.asset_uri(asset), group="phlo", extra={})
        airflow_db.add(model)
        airflow_db.flush()
    airflow_db.add(AssetEvent(asset_id=model.id, timestamp=at, **fields))
    airflow_db.commit()


def _own_write(partition):
    return descriptor.write_extra(metadata={"rows": 3}, partition=partition, ref=None)


def test_the_adapter_can_hand_its_history_over():
    assert isinstance(AirflowOrchestratorAdapter(), LoadHistory)


def test_accepted_loads_come_back_unchanged_and_only_once(airflow_db):
    from airflow.models.asset import AssetDagRunQueue
    from sqlalchemy import func, select

    assert load_history.accept_loads(LOADS) == 3
    assert load_history.accept_loads(LOADS) == 0
    assert load_history.list_loads() == LOADS
    assert airflow_db.scalar(select(func.count()).select_from(AssetDagRunQueue)) == 0


def test_airflow_lists_the_newest_of_its_own_writes(airflow_db):
    source = {"source_dag_id": "phlo_orders"}
    _event(
        airflow_db, "orders", LATER, source_run_id="new", extra=_own_write("2026-01-01"), **source
    )
    _event(
        airflow_db, "orders", FIRST, source_run_id="old", extra=_own_write("2026-01-01"), **source
    )
    _event(airflow_db, "orders", LATER, extra={})  # Reported by hand: no data was written.
    assert load_history.list_loads() == [
        AssetLoad("orders", "2026-01-01", LATER, "phlo_orders~new")
    ]
    assert load_history.accept_loads([AssetLoad("orders", "2026-01-01", FIRST, "run-a")]) == 0
    newer = AssetLoad("orders", "2026-01-01", LATER + timedelta(days=1), "their-run")
    assert load_history.accept_loads([newer]) == 1
    assert load_history.list_loads() == [newer]


def test_freshness_counts_from_the_original_write(airflow_db):
    from airflow.models.variable import Variable
    from sqlalchemy import select

    load_history.accept_loads(LOADS)
    row = airflow_db.scalar(select(Variable).where(Variable.key == "phlo_materialized__orders"))
    assert datetime.fromisoformat(row.val) == LATER


def _failed_check(asset):
    return CheckResult(check_name="rows", passed=False, asset_key=asset)


def _runtime(ref, pushed):
    ti = SimpleNamespace(xcom_push=lambda key, value: pushed.update({key: value}))
    return SimpleNamespace(context={"ti": ti}, tags={"phlo/ref": ref})


def test_a_write_whose_check_failed_counts_as_loaded(airflow_db, add_task):
    pushed = {}
    write = {"asset": "orders", "partition": "2026-01-01", "metadata": {}}
    execution._record_failed_writes(_runtime("main", pushed), [write])

    add_task(airflow_db, "phlo_orders", "failed", pushed, at=FIRST)
    assert load_history.list_loads() == [
        AssetLoad("orders", "2026-01-01", FIRST, "phlo_orders~failed")
    ]


def test_a_failed_batch_that_was_never_published_is_not_a_load():
    pushed = {}
    execution._record_failed_writes(
        _runtime("pipeline-run-1", pushed), [{"asset": "orders", "partition": None}]
    )
    assert pushed == {}


def test_a_staged_batch_is_a_load_only_once_published(airflow_db, tmp_path, monkeypatch):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    reports = tmp_path / ".phlo" / "wap-reports"
    reports.mkdir(parents=True)
    (reports / "good.json").write_text('{"status": "promoted", "merge_state": "merged"}')
    (reports / "held.json").write_text('{"status": "promotion_blocked"}')
    for run, at in (("good", FIRST), ("held", LATER)):
        extra = descriptor.write_extra(
            metadata={}, partition="2026-01-01", ref=f"pipeline-run-{run}"
        )
        _event(
            airflow_db, "orders", at, source_dag_id="phlo_orders", source_run_id=run, extra=extra
        )
    assert load_history.list_loads() == [
        AssetLoad("orders", "2026-01-01", FIRST, "phlo_orders~good")
    ]


def test_a_failed_group_keeps_every_members_writes(monkeypatch):
    outcomes = {
        "stored": [MaterializeResult()],
        "checked": [MaterializeResult(), _failed_check("checked")],
        "also_checked": [MaterializeResult(), _failed_check("also_checked")],
    }
    group = RunGroupSpec(name="dbt", fn=lambda *_: RunGroupResult(outcomes=outcomes))
    members = [
        AssetSpec(
            key=key,
            group=None,
            description=None,
            run=RunSpec(fn=None, group=group),
            checks=[AssetCheckSpec(name="rows", asset_key=key, fn=None, blocking=True)],
        )
        for key in outcomes
    ]
    pushed = {}
    runtime = _runtime("main", pushed)
    monkeypatch.setattr(execution, "_gate_run", lambda *_: None)
    context = {
        "ti": SimpleNamespace(xcom_push=runtime.context["ti"].xcom_push, try_number=1),
        "dag_run": SimpleNamespace(run_id="r1", conf={}),
        "run_id": "r1",
    }
    with pytest.raises(execution.AssetRunFailed, match="checked: blocking check rows failed"):
        execution.run_group(group, members, {}, **context)
    written = pushed[naming.FAILED_WRITES_XCOM_KEY]
    assert [write["asset"] for write in written] == ["stored", "checked", "also_checked"]


def test_readers_show_an_accepted_load_at_its_original_time():
    event = {
        "name": "orders",
        "timestamp": FIRST.isoformat(),
        "extra": descriptor.accepted_extra(partition="2026-01-01", run_id="run-a"),
    }
    shown = _materialization(event, {})
    assert shown is not None
    assert (shown.run_id, shown.partition, shown.timestamp) == ("run-a", "2026-01-01", FIRST)


def test_a_machine_without_airflow_has_no_history(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("AIRFLOW_HOME", raising=False)
    monkeypatch.delenv("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN", raising=False)
    with pytest.raises(NoLoadHistory, match="not set up on this machine"):
        load_history.list_loads()
