"""What the Observatory reads and does on a project that runs on DBOS."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from datetime import UTC, datetime
from typing import Any

import pytest
from phlo.capabilities.orchestrator_reads import (
    OrchestratorActionRefused,
    OrchestratorReadModel,
    OrchestratorUnavailable,
    ProjectReadTimes,
)
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunSpec,
)

from phlo_dbos import engine, worker
from phlo_dbos.description import publish
from phlo_dbos.read_model import DbosReadModel, job_id
from phlo_dbos.schedules import Schedules


def ask(work: Any) -> Any:
    return asyncio.run(work)


@pytest.fixture
def model(shop):
    return DbosReadModel(lambda: shop.store)


@pytest.fixture
def published(shop, asset, model):
    """Orders and what is built from them, daily, on a schedule; a check on revenue."""
    broken: dict[str, Any] = {"now": False, "body": None}

    def revenue(runtime):
        if broken["body"]:
            broken["body"](runtime)
        if broken["now"]:
            raise ValueError("no revenue today")

    daily = PartitionSpec(kind="daily")
    shop.add(
        asset("shop.orders", partitions=daily, cron="*/5 0 * * *"),
        asset(
            "revenue",
            ("shop.orders",),
            body=revenue,
            checks=(
                AssetCheckSpec(
                    name="positive",
                    asset_key="revenue",
                    fn=lambda _runtime: CheckResult(
                        check_name="positive", asset_key="revenue", passed=True
                    ),
                ),
            ),
        ),
        AssetSpec(key="external", group=None, description="Somebody else's", deps=[]),
    )
    publish(shop.project, Schedules(shop.project, shop.store, shop.locks, print), shop.store)
    model.broken = broken
    return model


def test_it_is_a_whole_read_model(model):
    assert isinstance(model, OrchestratorReadModel)


def test_a_project_no_worker_loaded_yet_says_so(model):
    with pytest.raises(OrchestratorUnavailable, match="worker has not loaded it"):
        ask(model.list_assets())


def test_runs_kept_in_a_file_this_process_cannot_write_are_out_of_reach(monkeypatch, tmp_path):
    from phlo_dbos.settings import get_settings

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_DBOS_DATABASE_URL", raising=False)
    # As in an API container, which has the project read-only.
    monkeypatch.setattr("phlo_dbos.read_model.os.access", lambda _path, _mode: False)
    get_settings.cache_clear()
    with pytest.raises(OrchestratorUnavailable, match="PHLO_DBOS_DATABASE_URL"):
        ask(DbosReadModel().locations())


def test_runs_kept_in_a_file_are_read_on_the_same_machine(monkeypatch, tmp_path):
    from phlo_dbos.settings import get_settings

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_DBOS_DATABASE_URL", raising=False)
    get_settings.cache_clear()
    assert ask(DbosReadModel().locations())


def test_it_tells_when_the_worker_read_the_files(shop, published):
    assert isinstance(published, ProjectReadTimes)
    assert ask(published.project_read_at()) is None
    schedules = Schedules(shop.project, shop.store, shop.locks, print)
    publish(shop.project, schedules, shop.store, read_at=60.0)
    assert ask(published.project_read_at()) == datetime(1970, 1, 1, 0, 1, tzinfo=UTC)


def test_assets_and_jobs_come_from_the_description(published):
    assets = {asset.key: asset for asset in ask(published.list_assets())}
    assert set(assets) == {("shop", "orders"), ("revenue",), ("external",)}
    assert assets[("shop", "orders")].partition_kind == "daily"
    assert assets[("shop", "orders")].job_ids == ("materialize", "schedule_*~5_0_*_*_*")
    assert [check.name for check in assets[("revenue",)].checks] == ["positive"]
    assert assets[("external",)].materializable is False
    jobs = {job.job_id: job for job in ask(published.list_jobs())}
    assert {name: job.assets for name, job in jobs.items()} == {
        "materialize": (("revenue",), ("shop", "orders")),
        "schedule_*~5_0_*_*_*": (("shop", "orders"),),
    }
    assert jobs["materialize"].name == "Selected tables"
    every_five = jobs["schedule_*~5_0_*_*_*"]
    assert every_five.name == "orders, */5 0 * * *"
    assert every_five.description == "Builds orders on the schedule */5 0 * * * (UTC)."


def test_a_launch_is_planned_without_the_projects_code(shop, published):
    launched = ask(published.launch("materialize", partition="2026-01-02", tags={"phlo/ref": "x"}))
    assert (launched.status, launched.tags["phlo/ref"]) == ("QUEUED", "x")
    assert launched.assets == (("revenue",), ("shop", "orders"))
    [launch] = shop.store.unfinished()
    assert shop.run(launch["launch_id"]) == "success"

    run = ask(published.get_run(launched.run_id))
    assert (run.status, run.tags["phlo/partition"]) == ("SUCCESS", "2026-01-02")
    writes = ask(published.list_materializations(None, limit_per_asset=5))
    assert {(item.asset_key, item.partition) for item in writes} == {
        (("shop", "orders"), "2026-01-02"),
        (("revenue",), None),
    }
    assert writes[0].metadata == {"rows_inserted": 1} and writes[0].run == run
    [check] = ask(published.list_check_executions(("revenue",), limit=5))
    assert (check.check_name, check.passed, check.run_id) == ("positive", True, run.run_id)
    kinds = [event.event_type for event in ask(published.run_events(run.run_id))]
    assert kinds[:2] == ["RUN_ENQUEUED", "RUN_START"] and kinds[-1] == "RUN_SUCCESS"
    assert kinds.count("ASSET_MATERIALIZATION") == 2


def test_a_launch_without_a_partition_builds_the_newest_day(shop, published):
    ask(published.launch(job_id("schedule */5 0 * * *")))
    [launch] = shop.store.unfinished()
    [run] = launch["plan"]["runs"]
    assert run["partition"] == ask(published.list_partitions(("shop", "orders")))[0]


@pytest.mark.parametrize(
    ("job", "assets", "message"),
    [
        ("nothing", (), "no job"),
        ("schedule_*~5_0_*_*_*", [("revenue",)], "does not run revenue"),
        ("materialize", [("external",)], "does not run external"),
    ],
)
def test_a_launch_that_cannot_be_made_is_refused(shop, published, job, assets, message):
    with pytest.raises(OrchestratorActionRefused, match=message):
        ask(published.launch(job, assets=assets))
    assert shop.store.unfinished() == []


def test_a_retry_builds_what_the_failed_run_did_not(shop, published):
    published.broken["now"] = True
    first = ask(published.launch("materialize", partition="2026-01-02"))
    shop.run(shop.store.unfinished()[0]["launch_id"])
    failed = ask(published.get_run(first.run_id))
    assert failed.status == "FAILURE"
    [error] = [event.error for event in ask(published.run_events(first.run_id)) if event.error]
    assert "no revenue today" in error

    published.broken["now"] = False
    again = ask(published.retry(first.run_id))
    assert again.run_id != first.run_id
    assert again.assets == (("revenue",),) and again.tags["phlo/retry_of"] == first.run_id
    assert shop.run(shop.store.unfinished()[0]["launch_id"]) == "success"
    with pytest.raises(OrchestratorActionRefused, match="Only failed"):
        ask(published.retry(again.run_id))


def test_the_runs_of_one_launch_of_several_days_belong_together(shop, published):
    days = ["2026-01-01", "2026-01-02", "2026-01-03"]
    launch_id = shop.plan("shop.orders", "revenue", partitions=tuple(days))
    alone = ask(published.launch("materialize", partition="2026-01-04"))
    assert "phlo/backfill" not in alone.tags
    published.broken["now"] = True
    assert shop.run(launch_id) == "failed"

    runs = [
        run
        for run in ask(published.list_runs(limit=10)).runs
        if run.tags.get("phlo/backfill") == launch_id
    ]
    assert sorted(run.tags["phlo/partition"] for run in runs if run.status == "SUCCESS") == days
    assert {run.tags["phlo/backfill_size"] for run in runs} == {"3"}
    assert {run.tags["phlo/backfill_first"] for run in runs} == {"2026-01-01"}

    # What is tried again stays part of it.
    [failed] = [run for run in runs if run.status == "FAILURE"]
    again = ask(published.retry(failed.run_id))
    assert again.tags["phlo/backfill"] == launch_id
    assert again.tags["phlo/backfill_size"] == "3"
    # Cancelling one run of a launch cancels the launch, and this is a launch of its own.
    assert failed.tags["phlo/backfill_ends_together"] == "true"
    assert "phlo/backfill_ends_together" not in again.tags


def test_a_waiting_launch_is_cancelled_by_the_worker(shop, published, monkeypatch):
    monkeypatch.setattr(worker.Launcher, "_spawn", lambda *_args: pytest.fail("it was started"))
    launched = ask(published.launch("materialize"))
    assert ask(published.cancel(launched.run_id, reason="wrong day")).status == "CANCELING"
    page = ask(published.list_runs(limit=5, statuses=["CANCELING"]))
    assert [run.run_id for run in page.runs] == [launched.run_id]
    assert ask(published.list_runs(limit=5, statuses=["QUEUED"])).runs == []
    worker.Launcher(shop.store, shop.locks, 4).tick()
    assert ask(published.get_run(launched.run_id)).status == "CANCELED"
    assert "wrong day" in ask(published.run_events(launched.run_id))[-1].message
    assert ask(published.retry(launched.run_id)).tags["phlo/retry_of"] == launched.run_id
    with pytest.raises(OrchestratorActionRefused, match="already ended"):
        ask(published.cancel(launched.run_id))


def test_a_running_launch_notices_the_request(shop, published, monkeypatch):
    launched = ask(published.launch("materialize"))
    [launch] = shop.store.unfinished()
    begun, go_on = threading.Event(), threading.Event()

    def slow(_runtime):
        begun.set()
        go_on.wait(20)

    monkeypatch.setattr(engine, "CANCEL_CHECK_SECONDS", 0.0)
    published.broken["body"] = slow
    asking = threading.Thread(
        target=lambda: begun.wait(20) and ask(published.cancel(launched.run_id)), daemon=True
    )
    asking.start()
    seen: list[Any] = []

    class Left(BaseException):
        pass

    def stop(_session, number, reason=None):
        seen.append((number, reason))
        go_on.set()
        raise Left

    monkeypatch.setattr(engine, "_stop", stop)
    with pytest.raises(Left):
        shop.run(launch["launch_id"])
    # It can still hold a connection, which closing the store at the end leaves open.
    asking.join(20)
    assert not asking.is_alive()
    assert seen == [(engine.signal.SIGINT, "Cancelled from the Observatory")]


def test_a_closed_store_leaves_nothing_open(tmp_path):
    from phlo_dbos.store import Store

    store = Store(f"sqlite:///{tmp_path / 'runs.sqlite'}")
    store.create()
    with store.engine.connect() as used_by_a_thread:
        connection = used_by_a_thread.connection.dbapi_connection
        store.close()
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        connection.execute("select 1")


def test_a_launch_cancelled_before_it_started_runs_nothing(shop, published):
    launched = ask(published.launch("materialize"))
    ask(published.cancel(launched.run_id))
    assert shop.run(shop.store.unfinished()[0]["launch_id"]) == "cancelled"
    assert ask(published.list_materializations(None, limit_per_asset=1)) == []


def test_a_stopped_schedule_starts_nothing_until_it_runs_again(shop, published):
    [schedule] = ask(published.list_schedules())
    assert schedule.running and schedule.cron == "*/5 0 * * *"
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(datetime(2026, 1, 5, 0, 1, tzinfo=UTC))
    assert not ask(published.set_schedule_running(schedule.schedule_id, False)).running
    schedules.tick(datetime(2026, 1, 5, 0, 6, tzinfo=UTC))
    assert not ask(published.list_schedules())[0].running
    ask(published.set_schedule_running(schedule.schedule_id, True))
    schedules.tick(datetime(2026, 1, 5, 0, 7, tzinfo=UTC))
    assert shop.store.unfinished() == []
    schedules.tick(datetime(2026, 1, 5, 0, 10, tzinfo=UTC))
    assert len(shop.store.unfinished()) == 1


def test_runs_are_paged_newest_first(shop, published):
    ids = []
    for _ in range(3):
        ids.insert(0, ask(published.launch("materialize")).run_id)
        time.sleep(0.01)
    first = ask(published.list_runs(limit=2))
    rest = ask(published.list_runs(limit=2, cursor=first.next_cursor))
    assert [run.run_id for run in [*first.runs, *rest.runs]] == ids
    assert rest.next_cursor is None


def test_a_write_counts_although_a_check_failed_after_it(shop, asset, published):
    """The data is there: retrying or listing loads must not pretend otherwise."""

    def build(_runtime):
        yield MaterializeResult(metadata={"rows_inserted": 3})
        yield CheckResult(check_name="contract", asset_key="loaded", passed=False)

    shop.add(
        AssetSpec(
            key="loaded",
            group="shop",
            description=None,
            run=RunSpec(fn=build),
            checks=[AssetCheckSpec(name="contract", asset_key="loaded")],
        )
    )
    launch_id = shop.plan("loaded")
    assert shop.run(launch_id) == "failed"
    [write] = ask(published.list_materializations([("loaded",)], limit_per_asset=5))
    assert write.metadata == {"rows_inserted": 3}
    [check] = ask(published.list_check_executions(("loaded",), limit=5))
    assert (check.check_name, check.passed) == ("contract", False)


def test_the_feed_of_a_long_load_holds_the_days_that_have_begun(shop, published):
    """All its runs are created at once, and the newest are the last days, which only wait."""
    from phlo.orchestrators.read_model_support import ReadModelEventSource

    from phlo_dbos.project import plan_launch

    days = [f"2025-{month:02}-{day:02}" for month in range(1, 13) for day in range(1, 29)]
    plan = plan_launch("long", shop.project, ["shop.orders"], days, job="materialize", tags={})
    shop.store.add_launch("long", plan, origin="cli")
    ids = [run["run_id"] for run in plan["runs"]]
    for run_id in ids[:3]:
        shop.store.start_run(run_id)
    shop.store.finish_run(ids[0], "success")

    rows = ask(ReadModelEventSource(published).list_runs(100))
    assert len(rows) == 100
    assert {row["runId"]: row["status"] for row in rows if row["status"] != "QUEUED"} == {
        ids[0]: "SUCCESS",
        ids[1]: "STARTED",
        ids[2]: "STARTED",
    }
    assert rows[0]["runId"] == ids[-1]
