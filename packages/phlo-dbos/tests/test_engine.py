"""Launches run for real, on DBOS with a SQLite file."""

from __future__ import annotations

import json
import signal
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunGroupResult,
    RunGroupSpec,
    RunSpec,
)
from phlo.capabilities.write_turn import await_write_turn
from phlo.exceptions import RetryableError

from phlo_dbos import engine, reporting


@pytest.fixture(autouse=True, scope="module")
def _close_telemetry():
    """Finish the telemetry worker started by real asset runs before leaving this file."""
    yield
    from observe_core.runtime import shutdown
    from phlo.telemetry import reset_for_tests

    shutdown()
    reset_for_tests()


def _check(key: str, passed: bool, **options) -> AssetCheckSpec:
    return AssetCheckSpec(
        "sane", key, lambda _runtime: CheckResult(passed=passed, check_name="sane"), **options
    )


def test_independent_assets_run_side_by_side_and_downstream_ones_after(shop, asset):
    together = threading.Barrier(2, timeout=20)
    order = []
    shop.add(
        asset("a", body=lambda _r: (together.wait(), order.append("a"))),
        asset("b", body=lambda _r: (together.wait(), order.append("b"))),
        asset("c", ("a", "b"), body=lambda _r: order.append("c")),
    )
    launch = shop.plan("a", "b", "c")
    assert shop.run(launch) == "success"
    assert order[-1] == "c" and len(order) == 3
    row = shop.store.assets_of(launch)[-1]
    assert row["result"]["materializations"][0]["metadata"]["rows_inserted"] == 1


def test_a_retry_counts_up_and_a_permanent_error_is_not_retried(shop, asset):
    tries: list[int] = []

    def flaky(runtime):
        tries.append(runtime.routing.attempt)
        if len(tries) < 3:
            raise RetryableError("not yet")

    refused: list[int] = []

    def broken(runtime):
        refused.append(runtime.routing.attempt)
        raise ValueError("always the same")

    exhausted: list[int] = []

    def unavailable(runtime):
        exhausted.append(runtime.routing.attempt)
        raise RetryableError("still away")

    built = []
    shop.add(
        asset("flaky", body=flaky, max_retries=3, retry_delay_seconds=0),
        asset("broken", body=broken, max_retries=3, retry_delay_seconds=0),
        asset("unavailable", body=unavailable, max_retries=1, retry_delay_seconds=0),
        asset("after_flaky", ("flaky",), body=lambda _r: built.append("after_flaky")),
        asset("after_broken", ("broken",), body=lambda _r: built.append("after_broken")),
        asset(
            "after_unavailable", ("unavailable",), body=lambda _r: built.append("after_unavailable")
        ),
    )
    launch = shop.plan(
        "flaky", "broken", "unavailable", "after_flaky", "after_broken", "after_unavailable"
    )
    assert shop.run(launch) == "failed"
    assert tries == [1, 2, 3]
    assert refused == [1]
    assert exhausted == [1, 2]
    assert built == ["after_flaky"]
    assert shop.states(launch) == {
        "flaky": "success",
        "broken": "failed",
        "unavailable": "failed",
        "after_flaky": "success",
        "after_broken": "skipped",
        "after_unavailable": "skipped",
    }
    assert shop.errors(launch)["broken"] == (
        "ValueError: always the same "
        "(not retried: the same input fails the same way on every attempt)"
    )
    assert "still away" in shop.errors(launch)["unavailable"]


def test_a_blocking_check_stops_what_is_downstream(shop, asset):
    shop.add(
        asset("a", checks=(_check("a", False),)),
        asset("after_a", ("a",)),
        asset("b", checks=(_check("b", False, blocking=False),)),
        asset("after_b", ("b",)),
    )
    launch = shop.plan("a", "after_a", "b", "after_b")
    assert shop.run(launch) == "failed"
    assert shop.states(launch) == {
        "a": "failed",
        "after_a": "skipped",
        "b": "success",
        "after_b": "success",
    }
    assert "blocking check sane failed" in shop.errors(launch)["a"]


def test_a_failure_is_told_at_once_and_only_once(shop, asset, monkeypatch):
    sent = []
    reported = threading.Event()

    def send(events):
        sent.extend(e.key for e in events)
        reported.set()

    monkeypatch.setattr(reporting, "send", send)
    told_in_time = []

    def slow(_runtime):
        told_in_time.append(reported.wait(timeout=20))

    def broken(_runtime):
        raise ValueError("no")

    shop.add(asset("broken", body=broken), asset("slow", body=slow))
    launch = shop.plan("broken", "slow")
    assert shop.run(launch) == "failed"
    [run] = shop.store.runs_of(launch)
    assert told_in_time == [True], "the rest of the launch was still running"
    assert sent == [f"run:broken:{run['run_id']}"]


def test_giving_up_tells_only_what_that_failed(shop, asset, monkeypatch):
    sent = []
    monkeypatch.setattr(reporting, "send", lambda events: sent.extend(e.subject for e in events))
    shop.add(asset("a"), asset("b"))
    launch = shop.plan("a", "b")
    [run] = shop.store.runs_of(launch)
    shop.store.update_assets(run["run_id"], ["a"], state="failed", error="told when it did")
    reporting.launch_given_up(shop.store, launch, "its process died")
    assert sent == ["b"]


def test_a_check_that_raises_blocks_and_says_why(shop, asset):
    def explode(_runtime):
        raise KeyError("column")

    shop.add(asset("a", checks=(AssetCheckSpec("sane", "a", explode),)))
    launch = shop.plan("a")
    assert shop.run(launch) == "failed"
    [checked] = [event for event in shop.events if event["event"] == "check"]
    assert checked["message"] == "KeyError: 'column'"


def _group(outcomes, error=None):
    """A provider that builds several assets at once and answers with ``outcomes``."""
    built = {
        key: [MaterializeResult(status=status, metadata={"rows_inserted": 1})]
        for key, status in outcomes.items()
    }
    return RunGroupSpec(name="tool", fn=lambda _runtime, _keys: RunGroupResult(built, error))


def test_a_group_records_what_happened_to_each_of_its_assets(shop, asset):
    group = _group({"good": "success", "bad": "failed"}, error="the tool ended with 1")
    shop.add(
        *(asset(key, group=group) for key in ("good", "bad", "untouched")),
        asset("after_good", ("good",)),
        asset("after_bad", ("bad",)),
    )
    launch = shop.plan("good", "bad", "untouched", "after_good", "after_bad")
    assert shop.run(launch) == "failed"
    assert shop.states(launch) == {
        "good": "success",
        "bad": "failed",
        "untouched": "skipped",
        "after_good": "success",
        "after_bad": "skipped",
    }
    assert "reported status 'failed'" in shop.errors(launch)["bad"]
    rows = {row["asset"]: row for row in shop.store.assets_of(launch)}
    assert rows["good"]["materialized_at"] and rows["good"]["result"]["materializations"]
    assert rows["bad"]["materialized_at"] is None and rows["untouched"]["materialized_at"] is None


def test_a_failure_holds_back_only_the_members_of_a_group_that_need_it(shop, asset):
    asked = []

    def build(_runtime, keys):
        asked.append(set(keys))
        return RunGroupResult({key: [MaterializeResult(status="success")] for key in keys}, None)

    def fail(_runtime):
        raise ValueError("no items today")

    group = RunGroupSpec(name="tool", fn=build)
    shop.add(
        asset("items", body=fail),
        asset("customers"),
        asset("clean_items", ("items",), group=group),
        asset("clean_customers", ("customers",), group=group),
        asset("sales", ("clean_items", "clean_customers")),
    )
    launch = shop.plan("items", "customers", "clean_items", "clean_customers", "sales")
    assert shop.run(launch) == "failed"
    assert asked == [{"clean_customers"}]
    assert shop.states(launch) == {
        "items": "failed",
        "customers": "success",
        "clean_items": "skipped",
        "clean_customers": "success",
        "sales": "skipped",
    }


def test_an_asset_its_group_left_out_is_skipped_without_failing_the_run(shop, asset):
    group = _group({"good": "success"})
    shop.add(
        asset("good", group=group),
        asset("left_out", group=group, checks=(_check("left_out", False),)),
        asset("after", ("left_out",)),
    )
    launch = shop.plan("good", "left_out", "after")
    assert shop.run(launch) == "success"
    assert shop.states(launch) == {"good": "success", "left_out": "skipped", "after": "skipped"}


def test_a_groups_error_without_a_failed_asset_fails_all_of_it(shop, asset):
    group = _group({"a": "success"}, error="the tool broke")
    shop.add(asset("a", group=group), asset("b", group=group))
    launch = shop.plan("a", "b")
    assert shop.run(launch) == "failed"
    assert shop.states(launch) == {"a": "failed", "b": "failed"}


def test_an_asset_over_its_time_limit_is_stopped(shop, asset):
    def hang(_runtime):
        while True:
            time.sleep(0.05)

    shop.add(asset("slow", body=hang, max_runtime_seconds=1))
    launch = shop.plan("slow")
    started = time.monotonic()
    assert shop.run(launch) == "failed"
    assert time.monotonic() - started < 15
    assert "longer than its limit of 1 seconds" in shop.errors(launch)["slow"]


@pytest.mark.parametrize(
    ("keep_going", "built"), [(False, ["2026-01-01"]), (True, ["2026-01-01", "2026-01-02"])]
)
def test_a_failed_partition_ends_the_launch_unless_told_to_go_on(shop, keep_going, built, asset):
    seen = []

    def body(runtime):
        seen.append(runtime.partition_key)
        if runtime.partition_key == "2026-01-01":
            raise ValueError("bad day")

    shop.add(asset("daily", body=body, partitions=PartitionSpec(kind="daily")))
    launch = shop.plan("daily", partitions=("2026-01-01", "2026-01-02"), keep_going=keep_going)
    assert shop.run(launch) == "failed"
    assert seen == built


def test_a_launch_runs_in_one_process_and_only_once(shop, asset, monkeypatch):
    monkeypatch.setattr(engine, "CLAIM_WAIT_SECONDS", 0.05)
    shop.add(asset("a"))
    launch = shop.plan("a")
    assert shop.locks.acquire(engine.launch_lock(launch))
    with pytest.raises(engine.LaunchBusy, match="already running"):
        shop.run(launch)
    shop.locks.release(engine.launch_lock(launch))
    assert shop.run(launch) == "success"
    with pytest.raises(engine.LaunchBusy, match="already ended"):
        shop.run(launch)


def test_expired_history_goes_but_the_newest_run_of_each_asset_stays(shop, asset):
    shop.add(asset("a"))
    old, new = shop.plan("a"), shop.plan("a")
    shop.run(old)
    shop.run(new)
    import sqlalchemy as sa

    with shop.store.engine.begin() as db:
        db.execute(sa.text("UPDATE launches SET finished_at = 1"))
    assert engine.forget_expired(shop.store, shop.settings) == 1
    assert shop.store.launch(old) is None
    assert shop.store.launch(new) is not None


def test_a_group_that_answers_for_an_asset_it_was_not_asked_for_fails(shop, asset):
    group = _group({"a": "success", "other": "success"})
    shop.add(asset("a", group=group), asset("b", group=group), asset("other"))
    launch = shop.plan("a")
    assert shop.run(launch) == "failed"
    assert "returned outcomes for unselected assets: ['other']" in shop.errors(launch)["a"]


def test_a_contract_that_fails_before_the_error_is_recorded(shop):
    def run(_runtime):
        yield CheckResult(check_name="contract", asset_key="a", passed=False)
        raise ValueError("3 rows break the contract")

    shop.add(
        AssetSpec(
            key="a",
            group=None,
            description=None,
            run=RunSpec(fn=run),
            checks=[AssetCheckSpec("contract", "a")],
        )
    )
    launch = shop.plan("a")
    assert shop.run(launch) == "failed"
    assert "3 rows break the contract" in shop.errors(launch)["a"]
    # Kept with the failed asset, where the Observatory reads its checks.
    [check] = shop.store.assets_of(launch)[0]["result"]["checks"]
    assert (check["check"], check["passed"]) == ("contract", False)


@pytest.mark.parametrize("ended", ["the terminal closes", "the store refuses the error"])
def test_a_unit_that_cannot_report_does_not_hold_up_the_launch(shop, asset, monkeypatch, ended):
    """The units that waited for it waited for ever."""

    def fail(_runtime):
        raise RuntimeError("bad byte \0 and half a character \ud83d")

    shop.add(asset("orders", body=fail), asset("totals", deps=("orders",)))
    if ended == "the terminal closes":

        def emit(_self, _event, **_values):
            raise BrokenPipeError

        monkeypatch.setattr(shop, "events", SimpleNamespace(append=lambda _event: emit(shop, "")))
    launch = shop.plan("orders", "totals")
    assert shop.run(launch) == "failed"
    assert shop.states(launch) == {"orders": "failed", "totals": "skipped"}
    assert "\0" not in shop.errors(launch)["orders"]


def test_days_are_not_built_on_a_table_that_failed_before_them(shop, asset):
    """They counted as built, so resuming a backfill left them out."""

    def fail(_runtime):
        raise RuntimeError("no such file")

    daily = PartitionSpec(kind="daily")
    shop.add(asset("prices", body=fail), asset("sales", deps=("prices",), partitions=daily))
    launch = shop.plan("prices", "sales", partitions=("2026-12-01", "2026-12-02"), keep_going=True)
    assert shop.run(launch) == "failed"
    runs = [(run["partition_key"], run["state"]) for run in shop.store.runs_of(launch)]
    assert sorted(runs, key=str) == [
        ("2026-12-01", "failed"),
        ("2026-12-02", "failed"),
        (None, "failed"),
    ]
    assert shop.states(launch) == {"prices": "failed", "sales": "skipped"}


def test_a_group_that_lacks_what_failed_before_it_has_not_built_the_day(shop, asset):
    """The rest of the group was built, and the day counted as done."""

    def fail(_runtime):
        raise RuntimeError("no such file")

    daily = PartitionSpec(kind="daily")
    group = _group({"plain": "success"})
    shop.add(
        asset("prices", body=fail),
        asset("priced", ("prices",), group=group, partitions=daily),
        asset("plain", group=group, partitions=daily),
    )
    launch = shop.plan("prices", "priced", "plain", partitions=("2026-12-01",), keep_going=True)
    assert shop.run(launch) == "failed"
    [day] = [run for run in shop.store.runs_of(launch) if run["partition_key"]]
    assert day["state"] == "failed"
    assert shop.states(launch) == {"prices": "failed", "priced": "skipped", "plain": "success"}


def test_a_retry_waits_as_long_as_the_asset_says(shop, asset):
    shop.add(
        asset("at_once", max_retries=1, retry_delay_seconds=0),
        asset("two_hours", max_retries=1, retry_delay_seconds=7200),
        asset("unsaid", max_retries=1),
    )
    session = SimpleNamespace(project=shop.project)
    waits = {
        key: engine._retry_options(session, {"assets": [key]})  # type: ignore[arg-type]  # reason: only the project is read
        for key in ("at_once", "two_hours", "unsaid")
    }
    assert {key: option["interval_seconds"] for key, option in waits.items()} == {
        "at_once": 0,
        "two_hours": 7200,
        "unsaid": 30,
    }
    assert waits["two_hours"]["max_interval_seconds"] == 7200


def test_an_asset_turned_off_after_the_launch_is_not_written(shop, asset, turn_off):
    wrote: list[str] = []
    asked = []

    def build(_runtime, keys):
        asked.append(set(keys))
        return RunGroupResult({key: [MaterializeResult()] for key in keys})

    group = RunGroupSpec(name="tool", fn=build)
    shop.add(
        asset("orders", body=lambda _: wrote.append("orders")),
        asset("sales", ("orders",), body=lambda _: wrote.append("sales")),
        asset("a", group=group),
        asset("b", group=group),
    )
    launch = shop.plan("orders", "sales", "a", "b")
    turn_off("sales", "b")
    assert shop.run(launch) == "failed"
    assert (wrote, asked) == (["orders"], [{"a"}])
    assert shop.states(launch) == {
        "orders": "success",
        "sales": "failed",
        "a": "success",
        "b": "skipped",
    }
    assert "sales is turned off, so nothing runs it" in shop.errors(launch)["sales"]


DAILY = PartitionSpec(kind="daily")
DAYS = tuple(f"2026-01-0{number}" for number in range(1, 8))


class _Loads:
    """Loads of days, and what they did.

    With ``ahead``, that many days after the first are fetched together and end in reverse:
    each waits until the next one has its data.
    """

    def __init__(self, failing: str | None = None, ahead: int = 0) -> None:
        self.failing = failing
        self.waits_for = dict(zip(DAYS[1:ahead], DAYS[2 : ahead + 1], strict=True))
        self.fetched = {day: threading.Event() for day in DAYS}
        self.done: list[tuple[str, str]] = []
        self.fetching = self.most = 0
        self._guard = threading.Lock()

    def load(self, runtime) -> None:
        day = runtime.partition_key
        with self._guard:
            self.fetching += 1
            self.most = max(self.most, self.fetching)
        if day in self.waits_for:
            assert self.fetched[self.waits_for[day]].wait(20), "the next day was not fetched"
        with self._guard:
            self.fetching -= 1
            self.done.append(("fetch", day))
        self.fetched[day].set()
        if day == self.failing:
            raise ValueError("the source has no such day")
        await_write_turn()
        self.done.append(("write", day))

    def model(self, runtime) -> None:
        self.done.append(("model", runtime.partition_key))

    def changes(self) -> list[tuple[str, str]]:
        return [entry for entry in self.done if entry[0] != "fetch"]


def _daily(shop, asset, loads: _Loads, **run) -> None:
    shop.add(
        asset("load", body=loads.load, partitions=DAILY, fetches_first=True, **run),
        asset("model", ("load",), body=loads.model, partitions=DAILY),
    )


def test_days_are_fetched_at_once_and_written_in_their_order(shop, asset):
    loads = _Loads(ahead=3)
    _daily(shop, asset, loads)
    launch = shop.plan("load", "model", partitions=DAYS, keep_going=True, parallel=3)
    assert shop.run(launch) == "success"
    assert loads.changes() == [(what, day) for day in DAYS for what in ("write", "model")]
    fetched = [day for what, day in loads.done if what == "fetch"]
    assert fetched[:4] == [DAYS[0], DAYS[3], DAYS[2], DAYS[1]]
    # A fourth day waits until the first of the three is done with.
    assert loads.done.index(("model", DAYS[1])) < loads.done.index(("fetch", DAYS[4]))
    # The first day is alone, since it makes the table.
    assert loads.done.index(("model", DAYS[0])) < loads.done.index(("fetch", DAYS[1]))


def test_one_day_is_fetched_at_a_time_unless_asked(shop, asset):
    loads = _Loads()
    _daily(shop, asset, loads)
    assert shop.run(shop.plan("load", "model", partitions=DAYS, keep_going=True)) == "success"
    assert loads.done == [(what, day) for day in DAYS for what in ("fetch", "write", "model")]


def test_a_day_that_fails_ahead_of_its_turn_holds_up_no_other(shop, asset):
    loads = _Loads(failing=DAYS[3], ahead=3)
    _daily(shop, asset, loads)
    launch = shop.plan("load", "model", partitions=DAYS, keep_going=True, parallel=4)
    assert shop.run(launch) == "failed"
    built = [day for day in DAYS if day != DAYS[3]]
    assert loads.changes() == [(what, day) for day in built for what in ("write", "model")]
    failed = [r["partition_key"] for r in shop.store.runs_of(launch) if r["state"] == "failed"]
    assert failed == [DAYS[3]]


def test_days_that_wait_leave_the_places_to_the_day_that_writes(shop, asset):
    shop.settings.phlo_dbos_max_concurrency = 1
    loads = _Loads()
    _daily(shop, asset, loads)
    launch = shop.plan("load", "model", partitions=DAYS, keep_going=True, parallel=5)
    assert shop.run(launch) == "success"
    assert loads.changes() == [(what, day) for day in DAYS for what in ("write", "model")]
    assert loads.most == 1


def test_the_wait_for_a_turn_is_not_part_of_the_time_limit(shop, asset):
    def load(runtime):
        await_write_turn()
        time.sleep(0.6)  # reason: the limit under test runs on the real clock

    shop.add(asset("load", body=load, partitions=DAILY, fetches_first=True, max_runtime_seconds=2))
    launch = shop.plan("load", partitions=DAYS, keep_going=True, parallel=6)
    assert shop.run(launch) == "success", shop.errors(launch)


def test_a_load_that_reads_another_table_waits_for_its_day(shop, asset):
    loads = _Loads()
    shop.add(
        asset("other"),
        asset("load", ("other",), body=loads.load, partitions=DAILY, fetches_first=True),
    )
    launch = shop.plan("load", partitions=DAYS, keep_going=True, parallel=4)
    assert shop.run(launch) == "success"
    assert loads.done == [(what, day) for day in DAYS for what in ("fetch", "write")]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_a_launch_stopped_with_days_fetched_ahead_goes_on_without_missing_one(shop, asset, leaving):
    loads = _Loads(ahead=3)
    stop_at = [DAYS[2]]

    def model(runtime):
        if runtime.partition_key in stop_at:
            stop_at.clear()
            signal.raise_signal(signal.SIGTERM)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                time.sleep(0.005)  # reason: the interrupt lands between two bytecodes
        loads.model(runtime)

    shop.add(
        asset("load", body=loads.load, partitions=DAILY, fetches_first=True),
        asset("model", ("load",), body=model, partitions=DAILY),
    )
    launch = shop.plan("load", "model", partitions=DAYS, keep_going=True, parallel=3)
    with pytest.raises(leaving):
        shop.run(launch)
    before = loads.changes()
    assert before[-1] == ("write", DAYS[2])
    loads.done.clear()

    assert shop.run(launch) == "success"
    assert before + loads.changes() == [(what, day) for day in DAYS for what in ("write", "model")]


def test_a_launch_recorded_before_days_could_be_read_at_once_still_runs(shop, asset):
    import sqlalchemy as sa

    loads = _Loads()
    _daily(shop, asset, loads)
    launch = shop.plan("load", "model", partitions=DAYS[:2], keep_going=True)
    plan = shop.store.launch(launch)["plan"]
    del plan["parallel"]
    for run in plan["runs"]:
        for unit in run["units"]:
            del unit["fetches_first"]
    with shop.store.engine.begin() as db:
        db.execute(sa.text("UPDATE launches SET plan = :plan"), {"plan": json.dumps(plan)})
    assert shop.run(launch) == "success"
    assert loads.changes() == [(what, day) for day in DAYS[:2] for what in ("write", "model")]
