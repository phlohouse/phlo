"""Launches run for real, on DBOS with a SQLite file."""

from __future__ import annotations

import threading
import time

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
from phlo.exceptions import RetryableError

from phlo_dbos import engine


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
        refused.append(1)
        raise ValueError("always the same")

    shop.add(
        asset("flaky", body=flaky, max_retries=3, retry_delay_seconds=1),
        asset("broken", body=broken),
    )
    launch = shop.plan("flaky", "broken")
    assert shop.run(launch) == "failed"
    assert tries == [1, 2, 3] and refused == [1]
    assert shop.states(launch) == {"flaky": "success", "broken": "failed"}
    assert shop.errors(launch) == {"broken": "ValueError: always the same"}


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


def test_a_launch_runs_in_one_process_and_only_once(shop, asset):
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
