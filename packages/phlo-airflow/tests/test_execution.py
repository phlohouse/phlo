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
from phlo.orchestrators.partition_windows import partition_interval, scheduled_partition_key

from phlo_airflow import execution
from phlo_airflow.runtime import AirflowRuntime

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
        "ti": SimpleNamespace(try_number=try_number, xcom_push=_XComs()),
    }


class _XComs(dict):
    """Records what a task pushes as XComs."""

    def __call__(self, *, key, value):
        self[key] = value


def test_scheduled_run_takes_the_newest_complete_day():
    moment = datetime(2026, 3, 10, 0, 30, tzinfo=UTC)
    assert scheduled_partition_key(DAILY, moment) == "2026-03-09"


def test_partition_before_the_start_is_none():
    spec = PartitionSpec(kind="daily", start_date=datetime(2026, 3, 10, tzinfo=UTC).date())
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
    assert (runtime.routing.run_id, runtime.dag_run_id) == ("phlo_orders~manual__1", "manual__1")


def test_a_run_that_starts_after_midnight_builds_the_day_its_schedule_was_due_for():
    """A model behind a long load built the next day, which had only just ended."""
    runtime = AirflowRuntime(
        context=_context(
            {"due": "2026-03-10T23:00:00+00:00"}, run_after=datetime(2026, 3, 11, 0, 40, tzinfo=UTC)
        ),
        asset_key="orders",
        partitions=DAILY,
    )
    assert runtime.partition_key == "2026-03-09"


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
    context = _context()
    with pytest.raises(execution.AssetRunFailed, match="blocking check nn"):
        execution.run_asset(spec, {}, **context)
    # Kept before the task fails, so the Observatory sees the failed check.
    assert context["ti"].xcom_push["phlo_checks__orders"] == [
        {"check": "nn", "passed": False, "severity": "error"}
    ]


def test_a_failure_of_a_check_that_does_not_block_is_a_warning():
    """An error would keep a staged run from publishing."""
    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        run=RunSpec(
            fn=lambda ctx: [CheckResult(check_name="nn", asset_key="orders", passed=False)]
        ),
        checks=[AssetCheckSpec(name="nn", asset_key="orders", blocking=False)],
    )
    context = _context()
    execution.run_asset(spec, {}, **context)
    assert context["ti"].xcom_push["phlo_checks__orders"] == [
        {"check": "nn", "passed": False, "severity": "warning"}
    ]


def test_wap_runs_without_a_verified_launch_are_refused_without_retry(monkeypatch):
    """A run started outside ``phlo materialize`` has no sealed launch, so it writes nothing."""
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, repository_location_name="phlo"),
    )
    ran = []
    with pytest.raises(AirflowFailException, match="was not started by phlo"):
        execution.run_asset(_spec(lambda ctx: ran.append(1) or []), {}, **_context())
    assert ran == []


def test_wap_runs_verify_their_batch_launch(monkeypatch):
    """The batch ID is the physical run the launch registered; the location is configured."""
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, repository_location_name="phlo"),
    )
    seen = []
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.verify_wap_execution",
        lambda run, **kwargs: seen.append(run) or {},
    )
    conf = {"tags": {"phlo/airflow_batch": "airflow-batch-1", "phlo/run_id": "airflow-1"}}
    execution.run_asset(_spec(lambda ctx: []), {}, **_context(conf))
    assert [(run.run_id, run.location) for run in seen] == [("airflow-batch-1", "phlo")]
    assert seen[0].tags["phlo/run_id"] == "airflow-1"


def test_staged_check_binds_the_candidate_it_audited(monkeypatch):
    from contextlib import contextmanager

    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, repository_location_name="phlo"),
    )

    @contextmanager
    def bind(run):
        yield {"phlo/wap_candidate": {"hash": "abc"}}

    monkeypatch.setattr("phlo.orchestrators.wap.launch.bind_wap_audit", bind)
    check = AssetCheckSpec(
        name="fresh",
        asset_key="orders",
        blocking=False,
        fn=lambda ctx: CheckResult(check_name="fresh", asset_key="orders", passed=True),
    )
    summary = execution.run_check(check, None, {}, **_context())
    assert summary["checks"] == [
        {
            "asset": "orders",
            "check": "fresh",
            "passed": True,
            "severity": "info",
            "metadata": {},
            "candidate": {"hash": "abc"},
        }
    ]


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
    from phlo.orchestrators.execution import failure_detail

    assert failure_detail({"dbt_metadata": {"error": " boom "}}) == "boom"
    assert failure_detail({"error": "top"}) == "top"
    assert failure_detail({"status": "failure"}) is None
    assert failure_detail(None) is None


def _group_members(seen: list[frozenset[str]]):
    from phlo.capabilities.specs import RunGroupResult, RunGroupSpec

    def build(runtime, selected):
        seen.append(selected)
        return RunGroupResult(outcomes={key: [MaterializeResult()] for key in selected})

    group = RunGroupSpec(name="dbt", fn=build)
    members = [
        AssetSpec(key=key, group=None, description=None, run=RunSpec(fn=None, group=group))
        for key in ("stg_events", "region_names", "events_incremental")
    ]
    return group, members


def test_a_group_dag_run_builds_only_the_assets_it_was_asked_for():
    seen: list[frozenset[str]] = []
    group, members = _group_members(seen)

    execution.run_group(group, members, {}, **_context({"assets": ["stg_events"]}))
    execution.run_group(group, members, {}, **_context())

    assert seen == [
        frozenset({"stg_events"}),
        frozenset({"stg_events", "region_names", "events_incremental"}),
    ]


def test_a_groups_step_says_how_each_asset_ended_and_how_long_it_took(monkeypatch):
    from contextlib import contextmanager

    from phlo.capabilities.specs import RunGroupResult, RunGroupSpec

    noted: dict[str, object] = {}

    @contextmanager
    def step(_producer, **_attributes):
        yield SimpleNamespace(set=lambda **attributes: noted.update(attributes))

    monkeypatch.setattr(execution.phlo_observe, "orchestrator_step", step)
    outcomes = {
        "stg_events": [MaterializeResult(metadata={"transform_duration_ms": 40})],
        "orders": [MaterializeResult(status="failure", metadata={"transform_duration_ms": 7})],
    }
    group = RunGroupSpec(name="dbt", fn=lambda *_: RunGroupResult(outcomes=outcomes))
    members = [
        AssetSpec(key=key, group=None, description=None, run=RunSpec(fn=None, group=group))
        for key in outcomes
    ]

    with pytest.raises(execution.AssetRunFailed):
        execution.run_group(group, members, {}, **_context())

    assert noted["assets"] == ["orders", "stg_events"]
    assert list(noted["asset_errors"]) == ["orders"]
    assert noted["asset_work_ms"] == {"stg_events": 40, "orders": 7}


def test_a_group_dag_run_refuses_assets_of_another_dag():
    seen: list[frozenset[str]] = []
    group, members = _group_members(seen)
    with pytest.raises(AirflowFailException, match="does not build orders"):
        execution.run_group(group, members, {}, **_context({"assets": ["orders"]}))
    assert seen == []


def test_a_check_of_an_asset_not_built_in_the_run_is_skipped():
    from airflow.sdk.exceptions import AirflowSkipException

    ran = []
    check = AssetCheckSpec(
        name="fresh",
        asset_key="events_incremental",
        blocking=True,
        fn=lambda ctx: ran.append(1),
    )
    with pytest.raises(AirflowSkipException):
        execution.run_check(check, None, {}, **_context({"assets": ["stg_events"]}))
    assert ran == []


def test_a_wap_run_refuses_an_asset_its_launch_did_not_seal(monkeypatch):
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config",
        lambda: SimpleNamespace(enabled=True, repository_location_name="phlo"),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.verify_wap_execution",
        lambda run, **kwargs: {"asset_selection": ["customers"]},
    )
    ran = []
    conf = {"tags": {"phlo/airflow_batch": "airflow-batch-1", "phlo/run_id": "airflow-1"}}
    with pytest.raises(AirflowFailException, match="not one of the assets its launch sealed"):
        execution.run_asset(_spec(lambda ctx: ran.append(1) or []), {}, **_context(conf))
    assert ran == []


def test_a_contract_that_fails_before_the_error_is_recorded():
    def run(ctx):
        yield CheckResult(check_name="contract", asset_key="orders", passed=False)
        raise RuntimeError("3 rows break the contract")

    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        run=RunSpec(fn=run),
        checks=[AssetCheckSpec(name="contract", asset_key="orders", blocking=True)],
    )
    context = _context()
    with pytest.raises(Exception, match="3 rows break the contract"):
        execution.run_asset(spec, {}, **context)
    assert context["ti"].xcom_push["phlo_checks__orders"] == [
        {"check": "contract", "passed": False, "severity": "error"}
    ]


@pytest.mark.parametrize("swallowed", [False, True])
@pytest.mark.parametrize(("state", "cancelled"), [("failed", True), ("running", False)])
def test_a_load_that_airflow_stops_ends_at_once(monkeypatch, state, cancelled, swallowed):
    """The plain operator carried on, so a cancelled run still wrote its rows."""
    from phlo_airflow import alerting, run_end
    from phlo_airflow.operators import PhloTask

    ends: list = []
    sent: list = []
    monkeypatch.setattr(run_end.telemetry, "emit", lambda name, **kw: ends.append(kw["outcome"]))
    monkeypatch.setattr(alerting, "send", sent.extend)
    wrote: list = []

    def load(_runtime):
        try:
            PhloTask(task_id="materialize", python_callable=load).on_kill()
        except KeyboardInterrupt:
            if swallowed:
                raise RuntimeError("the step failed") from None
            raise
        wrote.append(1)

    context = _context()
    # The first question gets the answer that the interrupted one was waiting for.
    answers = iter([None, state])
    context["ti"].get_dagrun_state = lambda _dag_id, _run_id: next(answers)
    with pytest.raises(KeyboardInterrupt) as stopped:
        execution.run_asset(_spec(load), {}, **context)
    alerting.task_failed({**context, "exception": stopped.value})
    assert wrote == []
    assert ends == (["cancelled"] if cancelled else [])
    assert [event.kind for event in sent] == ([] if cancelled else ["run_failed"])


def test_a_cancelled_run_is_told_with_a_severity_that_events_have():
    """An unknown one raised out of sight, and the run stayed running in phlo logs."""
    from observe_core.models import Outcome, Severity

    from phlo_airflow import run_end

    for outcome, severity in run_end._SEVERITY.items():
        assert Outcome(outcome) and Severity(severity)


def test_what_is_turned_off_is_not_written(turn_off):
    wrote: list[int] = []
    spec = _spec(lambda ctx: wrote.append(1) or [MaterializeResult()])
    seen: list[frozenset[str]] = []
    group, members = _group_members(seen)
    turn_off("orders", "stg_events")

    with pytest.raises(AirflowFailException, match="orders is turned off"):
        execution.run_asset(spec, {}, **_context())
    assert wrote == []
    execution.run_group(group, members, {}, **_context())
    assert seen == [frozenset({"region_names", "events_incremental"})]

    # A private copy may have it, but a tag alone does not make one.
    private = {"tags": {"phlo/ref": "try-orders-1"}}
    with pytest.raises(AirflowFailException, match="only through `phlo try run`"):
        execution.run_asset(spec, {}, **_context(private))
    assert wrote == []
