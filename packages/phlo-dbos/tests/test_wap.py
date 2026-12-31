"""write-audit-publish on DBOS, from staging a launch to publishing it.

A small catalogue with real branch rules stands in for Nessie: every write is a commit on one ref,
and a merge only moves the target when nothing else moved it. Everything else is phlo's own code.
"""

from __future__ import annotations

import signal
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from click.testing import CliRunner
from phlo.capabilities.specs import (
    AssetCheckSpec,
    CapabilitySupport,
    CheckResult,
    PartitionSpec,
)
from phlo.capabilities.write_turn import await_write_turn
from phlo.orchestrators.wap.launch import _evidence
from phlo.orchestrators.wap.serial import project_launch_queue, request_launch
from phlo.wap_approval import approval_tags, awaiting_candidate, decide

from phlo_dbos import cli, engine, wap
from phlo_dbos.schedules import Schedules
from phlo_dbos.settings import get_settings


@pytest.fixture
def lake(shop, lake_of):
    """The shop's project with write-audit-publish on; returns its catalogue."""
    return lake_of(shop)


@pytest.fixture
def writes(lake):
    """Makes an asset body that commits to the ref its run was given."""

    def of(what: str, then=None):
        def body(runtime):
            lake.write(runtime.tags["phlo/ref"], what)
            if then is not None:
                then(runtime)

        return body

    return of


@pytest.fixture
def lake_writes_on_its_turn(lake):
    """An asset body that has the third day before the second, and finds nothing live yet."""
    third = threading.Event()

    def body(runtime):
        if runtime.partition_key == "2026-01-02":
            assert third.wait(20), "the third day was not read ahead"
        elif runtime.partition_key == "2026-01-03":
            third.set()
        await_write_turn()
        assert lake.contents("main") == []
        lake.write(runtime.tags["phlo/ref"], runtime.partition_key)

    return body


def _check(asset: str, passed: bool, blocking: bool = True) -> AssetCheckSpec:
    name = "positive" if blocking else "tidy"
    return AssetCheckSpec(
        name=name,
        asset_key=asset,
        blocking=blocking,
        fn=lambda _runtime: CheckResult(
            check_name=name, asset_key=asset, passed=passed, metadata={}
        ),
    )


def _report(name: str) -> dict:
    return _evidence().read_report(name) or {}


def _outcome(shop) -> dict:
    return next(e for e in reversed(shop.events) if e["event"] == "wap_outcome")["outcome"]


def _pass(shop) -> None:
    """A promotion pass, as the worker makes."""
    wap.publish(
        shop.store,
        shop.locks,
        shop.project,
        cursor=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        wait=5,
    )


def test_a_launch_is_staged_whole_and_published_as_one(shop, lake, asset, writes):
    seen = []
    daily = PartitionSpec(kind="daily")
    shop.add(
        asset(
            "daily",
            body=writes("day", lambda _runtime: seen.append(lake.contents("main"))),
            partitions=daily,
            checks=(_check("daily", True), _check("daily", False, blocking=False)),
        )
    )
    launch = shop.plan("daily", partitions=("2026-01-01", "2026-01-02"))
    assert shop.run(launch) == "success"
    assert seen == [[], []]
    assert lake.contents("main") == ["day", "day"]
    outcome = _outcome(shop)
    assert (outcome["published"], outcome["logical_run_id"]) == (True, f"dbos-{launch}")
    assert outcome["commit_hash"] == lake.heads["main"]
    # Data on a staging ref is not loaded yet; published, it is.
    assert {load["asset"] for load in shop.store.loads()} == set(shop.states(launch))


def test_days_read_at_once_are_still_written_in_order_and_published_as_one(
    shop, lake, asset, lake_writes_on_its_turn
):
    days = tuple(f"2026-01-0{number}" for number in range(1, 6))
    body = lake_writes_on_its_turn
    shop.add(asset("daily", body=body, partitions=PartitionSpec(kind="daily"), fetches_first=True))
    launch = shop.plan("daily", partitions=days, keep_going=True, parallel=4)
    assert shop.run(launch) == "success"
    assert lake.contents("main") == list(days)
    assert _outcome(shop)["published"]


@pytest.mark.parametrize("why", ["asset", "check"])
def test_a_launch_that_failed_is_not_published(shop, lake, asset, writes, why):
    def broken(_runtime):
        raise ValueError("no good")

    shop.add(
        asset(
            "a",
            body=writes("bad", broken if why == "asset" else None),
            checks=(_check("a", False),) if why == "check" else (),
        )
    )
    launch = shop.plan("a")
    assert shop.run(launch) == "failed"
    assert lake.contents("main") == []
    assert not (_outcome(shop) or {}).get("published")
    assert shop.store.loads() == []
    assert lake.contents(f"pipeline-run-dbos-{launch}") == ["bad"]


def test_an_asset_that_needs_approval_waits_for_it(shop, lake, asset, writes, tmp_path):
    held = asset("held", body=writes("held"))
    held.tags.update(approval_tags(True))
    shop.add(held)
    launch = shop.plan("held")
    assert shop.run(launch) == "success"
    assert _outcome(shop)["reason_code"] == wap.APPROVAL_REQUIRED
    assert lake.contents("main") == []

    name = f"dbos-{launch}"
    decide(
        tmp_path,
        name,
        decision="approved",
        actor="ana",
        expected_candidate=awaiting_candidate(_report(name)),
        reason=None,
        channel="cli",
    )
    _pass(shop)
    assert lake.contents("main") == ["held"]
    assert _report(name)["status"] == "promoted"


def test_a_launch_waits_for_an_earlier_one_of_the_same_assets(shop, lake, asset, writes):
    """The earlier one's process died after its last asset, before it published."""
    shop.add(asset("a", body=writes("a")), asset("b", body=writes("b")))
    first, second = shop.plan("a"), shop.plan("a")
    tags = wap.stage(
        shop.store, shop.store.launch(first), on_wait=lambda _runs: None, sleep=lambda _s: None
    )
    line = wap.Line([shop.store.launch(first), shop.store.launch(second)])
    assert line.must_wait(shop.store.launch(second))
    assert not line.must_wait(shop.store.launch(first))
    assert not line.must_wait(shop.store.launch(shop.plan("b")))

    lake.write(tags["phlo/wap_branch"], "first")
    shop.store.update_assets(
        shop.store.launch(first)["plan"]["runs"][0]["run_id"], ["a"], state="success"
    )
    shop.store.finish_launch(first, "success", None)
    assert shop.run(second) == "success"
    assert next(e["waiting_for"] for e in shop.events if e["event"] == "wap_waiting") == [
        f"dbos-{first}"
    ]
    assert lake.contents("main") == ["first", "a"]


def test_a_launch_waiting_in_line_can_be_cancelled(shop, lake, asset, writes, leaving, monkeypatch):
    monkeypatch.setattr(engine, "CANCEL_CHECK_SECONDS", 0.05)
    shop.add(asset("a", body=writes("a")))
    first, second = shop.plan("a"), shop.plan("a")
    wap.stage(
        shop.store, shop.store.launch(first), on_wait=lambda _runs: None, sleep=lambda _s: None
    )

    def cancel():
        while not any(e["event"] == "wap_waiting" for e in shop.events):
            time.sleep(0.05)
        shop.store.request_cancel(second, "changed my mind")

    asking = threading.Thread(target=cancel)
    asking.start()
    with pytest.raises(leaving) as left:
        shop.run(second)
    asking.join()
    assert left.value.args == (engine.EXIT_CANCELLED,)
    assert shop.store.launch(second)["state"] == "cancelled"
    assert project_launch_queue().queued() == []


def test_a_resumed_launch_goes_on_with_its_staging_ref(shop, lake, asset, writes):
    shop.add(asset("a", body=writes("a")))
    launch = shop.plan("a")
    before = shop.store.launch(launch)
    tags = wap.stage(shop.store, before, on_wait=lambda _runs: None, sleep=lambda _s: None)
    # Its process died before the tags were kept: the report still tells.
    shop.store.set_tags(launch, before["plan"]["tags"])
    assert shop.run(launch) == "success"
    assert shop.store.launch(launch)["plan"]["tags"]["phlo/wap_branch"] == tags["phlo/wap_branch"]
    assert lake.contents("main") == ["a"]


def test_a_run_that_was_not_staged_may_not_write(shop, lake, asset, writes):
    shop.add(asset("a", body=writes("a")))
    first, other = shop.plan("a"), shop.plan("a")
    tags = wap.stage(
        shop.store, shop.store.launch(first), on_wait=lambda _runs: None, sleep=lambda _s: None
    )
    with pytest.raises(Exception, match="not started by phlo"):
        wap.verify(other, shop.store.launch(other)["plan"], "a", {})
    copied = {**shop.store.launch(other)["plan"], "tags": tags}
    with pytest.raises(Exception, match="does not match trusted launch registration"):
        wap.verify(other, copied, "a", {})
    with pytest.raises(Exception, match="not one of the assets"):
        wap.verify(first, shop.store.launch(first)["plan"], "b", {})


def test_a_catalog_without_refs_stops_the_launch(
    shop, lake, asset, writes, monkeypatch, only_catalog
):
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.resolve_capability",
        only_catalog(lake, CapabilitySupport()),
    )
    shop.add(asset("a", body=writes("a")))
    launch = shop.plan("a")
    assert shop.run(launch) == "failed"
    assert "requires a catalogue with refs" in shop.store.launch(launch)["error"]
    assert lake.contents("main") == []


def _request(assets, **options):
    return request_launch(
        project_launch_queue(),
        assets=assets,
        requested_by="ana",
        request_id=uuid.uuid4().hex,
        **options,
    ).logical_run_id


def test_the_worker_takes_what_the_observatory_asked_for(shop, lake, asset, writes):
    shop.add(asset("a", body=writes("a")))
    name = _request(["a"], partition_key=None, tags={"team": "sales"})
    said = []
    wap.take_requests(shop.store, shop.project, said.append)
    [launch] = shop.store.unfinished()
    assert launch["origin"] == "observatory" and wap.logical_run_id(launch) == name
    assert launch["plan"]["tags"]["team"] == "sales"
    assert said == ["run: starting a"]
    wap.take_requests(shop.store, shop.project, said.append)
    assert len(shop.store.unfinished()) == 1

    assert shop.run(launch["launch_id"]) == "success"
    assert _report(name)["status"] == "promoted" and lake.contents("main") == ["a"]


def test_a_request_that_cannot_start_says_why(shop, lake, asset, writes):
    shop.add(asset("a", body=writes("a")))
    name = _request(["gone"], partition_key=None)
    said = []
    wap.take_requests(shop.store, shop.project, said.append)
    assert "could not start" in said[0] and "gone" in said[0]
    assert _report(name) and shop.store.unfinished() == []


def test_the_worker_publishes_and_cleans_up(shop, lake, asset, writes):
    def broken(_runtime):
        raise ValueError("no good")

    shop.add(asset("a", body=writes("a")), asset("bad", body=writes("bad", broken)))
    failed = shop.plan("bad")
    shop.run(failed)
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    assert any("putting checked data live" in line for line in schedules.describe())
    schedules._publish_staged()
    assert shop.store.cursor("wap_promotion")
    wap.clean(shop.store, shop.locks)
    assert f"pipeline-run-dbos-{failed}" not in lake.heads
    schedules.close()


def test_the_run_store_shows_promotion_how_a_launch_went(shop, lake, asset, writes):
    shop.add(asset("a", body=writes("a"), checks=(_check("a", True), _check("a", False, False))))
    launch = shop.plan("a")
    shop.run(launch)
    runs = wap.DbosWapRunStore(shop.store)
    [run] = runs.terminal_runs(updated_after=datetime.now(UTC) - timedelta(hours=1))
    assert (run.run_id, run.status, run.asset_selection) == (launch, "success", ["a"])
    assert [r.run_id for r in runs.runs_with_logical_id(f"dbos-{launch}")] == [launch]
    assert runs.runs_with_logical_id("dbos-gone") == []
    records = runs.check_records(launch)
    assert [(r["passed"], r["blocking"]) for r in records] == [(True, True), (False, False)]
    assert runs.check_records("gone") is None

    source = runs.evidence_source(project_id="shop")
    observed = source.observe_run("shop", launch)
    assert (observed.run_id, observed.status) == (f"dbos-{launch}", "success")
    assert [(s.asset, s.status) for s in observed.stages] == [("a", "success")]
    assert source.observe_run("shop", "gone").lookup_outcome.value == "absent"
    with pytest.raises(ValueError, match="another project"):
        source.observe_run("other", launch)


@pytest.fixture
def commands(shop, monkeypatch):
    monkeypatch.setenv("PHLO_DBOS_DATABASE_URL", shop.settings.database_url)
    monkeypatch.setattr("phlo_dbos.project.load_project", lambda: shop.project)
    monkeypatch.setattr(cli, "_refresh_contracts", lambda *_args, **_options: None)
    get_settings.cache_clear()
    before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}

    def phlo(*arguments):
        return CliRunner().invoke(cli.run_assets, list(arguments))

    yield phlo
    for number, handler in before.items():
        signal.signal(number, handler)
    get_settings.cache_clear()


def test_materialize_says_whether_it_was_published(shop, lake, asset, writes, commands):
    held = asset("held", body=writes("held"))
    held.tags.update(approval_tags(True))
    shop.add(asset("a", body=writes("a")), held)
    result = commands("a")
    assert result.exit_code == 0, result.output
    assert "Live on main at" in result.output

    result = commands("held")
    assert result.exit_code == 0, result.output
    assert "phlo wap approve dbos-" in result.output
    result = commands("held", "--wait", "--timeout", "2")
    assert result.exit_code == 1, result.output
