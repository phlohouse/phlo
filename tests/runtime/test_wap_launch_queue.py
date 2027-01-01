"""Unattended WAP launches of the same assets wait for the run before them."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from phlo.orchestrators.wap.launch import write_wap_report
from phlo.orchestrators.wap.serial import (
    CLAIM_STALE_AFTER,
    STALE_AFTER,
    StartOvertaken,
    WapLaunchQueue,
    waiting_in_line,
)

NOW = datetime(2026, 12, 17, 13, 0, tzinfo=UTC)


@pytest.fixture
def queue(tmp_path):
    return WapLaunchQueue(tmp_path)


def _report(queue, logical, status, *, created=NOW, **fields):
    queue.evidence.directory.mkdir(parents=True, exist_ok=True)
    queue.evidence.report_path(logical).write_text(
        json.dumps({"status": status, "created_at": created.isoformat(), **fields})
    )


@pytest.mark.parametrize("status", ["launched", "branch_created", "promotion_pending"])
def test_an_unsettled_run_of_the_same_asset_holds_the_launch(queue, status):
    _report(queue, "run-1", status, asset_selection=["events"])
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == ["run-1"]


@pytest.mark.parametrize(
    "status", ["promoted", "promotion_blocked", "failed", "cancelled", "launch_rejected"]
)
def test_a_settled_run_holds_nothing(queue, status):
    _report(queue, "run-1", status, asset_selection=["events"])
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == []


def test_runs_of_other_assets_never_wait(queue):
    _report(queue, "run-1", "launched", asset_selection=["orders"])
    _report(queue, "airflow-1", "launched", airflow_batch_assets=["customers"])
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == []


def test_an_airflow_batch_holds_its_assets_until_its_deadline(queue):
    deadline = NOW + timedelta(minutes=5)
    _report(
        queue,
        "airflow-1",
        "launched",
        airflow_batch_assets=["events"],
        airflow_batch_deadline=deadline.isoformat(),
    )
    queue.enqueue("cron-2", ["events", "orders"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == ["airflow-1"]
    assert queue.blockers("cron-2", now=deadline) == []


def test_a_run_without_a_selection_holds_every_asset(queue):
    _report(queue, "run-1", "launched")
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == ["run-1"]


def test_a_run_left_unsettled_stops_holding_after_a_while(queue):
    _report(queue, "run-1", "launched", created=NOW - STALE_AFTER, asset_selection=["events"])
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == []


def test_queued_launches_start_in_the_order_they_queued(queue):
    queue.enqueue("cron-1", ["events"], now=NOW)
    queue.enqueue("watch-2", ["events", "orders"], now=NOW + timedelta(seconds=1))
    queue.enqueue("cron-3", ["orders"], now=NOW + timedelta(seconds=2))
    assert queue.blockers("cron-1", now=NOW) == []
    assert queue.blockers("watch-2", now=NOW) == ["cron-1"]
    assert queue.blockers("cron-3", now=NOW) == ["watch-2"]
    assert [launch.logical_run_id for launch in queue.queued()] == ["cron-1", "watch-2", "cron-3"]


def test_a_launch_queued_twice_keeps_its_place(queue):
    first = queue.enqueue("cron-1", ["events"], {"kind": "cron"}, now=NOW)
    again = queue.enqueue("cron-1", ["events"], {"kind": "other"}, now=NOW + timedelta(hours=1))
    assert again == first


def test_a_launch_that_is_not_queued_waits_for_nothing(queue):
    _report(queue, "run-1", "launched", asset_selection=["events"])
    assert queue.blockers("cron-2", now=NOW) == []


def test_stale_queued_launches_are_dropped(queue):
    queue.enqueue("cron-1", ["events"], now=NOW - STALE_AFTER)
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.drop_stale(now=NOW) == ["cron-1"]
    assert [launch.logical_run_id for launch in queue.queued()] == ["cron-2"]
    queue.dequeue("cron-2")
    assert queue.queued() == []


def test_queue_file_names_come_only_from_safe_run_ids(queue):
    with pytest.raises(ValueError):
        queue.enqueue("../escape", ["events"])


def test_a_launch_waiting_to_build_the_same_thing_absorbs_later_triggers(queue):
    first = queue.enqueue("cron-1", ["events"], build="2026-12-17", now=NOW)
    later = queue.enqueue("cron-2", ["events"], build="2026-12-17", now=NOW)
    assert later == first
    other_partition = queue.enqueue("cron-3", ["events"], build="2026-12-18", now=NOW)
    other_assets = queue.enqueue("cron-4", ["events", "orders"], build="2026-12-17", now=NOW)
    assert other_partition.logical_run_id == "cron-3"
    assert other_assets.logical_run_id == "cron-4"


def test_a_launch_that_already_started_absorbs_nothing(queue):
    queue.enqueue("cron-1", ["events"], now=NOW)
    _report(queue, "cron-1", "launched", asset_selection=["events"])
    assert queue.enqueue("cron-2", ["events"], now=NOW).logical_run_id == "cron-2"


def test_a_manual_launch_waits_in_line_and_keeps_its_place(queue):
    from phlo.orchestrators.wap.serial import waiting_in_line

    _report(queue, "cron-1", "launched", created=datetime.now(UTC), asset_selection=["events"])
    heard: list = []
    prepared: list = []

    def settle(seconds):
        # While the manual launch waits, a later tick queues behind it, not beside it.
        later = queue.enqueue("cron-2", ["events"])
        assert later.logical_run_id == "cron-2"
        assert queue.blockers("cron-2") == ["cron-1", "manual-1"]
        _report(queue, "cron-1", "promoted", asset_selection=["events"])

    with waiting_in_line(
        "manual-1", ["events"], timeout_seconds=60, on_wait=heard.append, queue=queue, sleep=settle
    ):
        prepared.append("manual-1")

    assert heard == [["cron-1"]]
    assert prepared == ["manual-1"]
    assert [launch.logical_run_id for launch in queue.queued()] == ["cron-2"]


def test_a_manual_launch_never_joins_a_waiting_trigger(queue):
    queue.enqueue("watch-1", ["events"], now=NOW)
    manual = queue.enqueue("manual-1", ["events"], joinable=False, now=NOW)
    assert manual.logical_run_id == "manual-1"
    assert queue.enqueue("watch-2", ["events"], now=NOW).logical_run_id == "watch-1"


def test_a_manual_launch_gives_up_after_its_timeout_and_leaves_the_queue(queue):
    from phlo.orchestrators.wap.serial import WaitInLineTimeout, waiting_in_line

    _report(queue, "cron-1", "launched", created=datetime.now(UTC), asset_selection=["events"])
    clock = iter([0.0, 30.0, 61.0])
    with (
        pytest.raises(WaitInLineTimeout, match="cron-1"),
        waiting_in_line(
            "manual-1",
            ["events"],
            timeout_seconds=60,
            queue=queue,
            sleep=lambda s: None,
            clock=lambda: next(clock),
        ),
    ):
        pytest.fail("prepared despite the open run")
    assert queue.queued() == []


def test_only_one_process_holds_a_launch_claim(queue):
    queue.enqueue("cron-1", ["events"], now=NOW)
    with queue.claim("cron-1", now=NOW) as first, queue.claim("cron-1", now=NOW) as second:
        assert (first, second) == (True, False)
    with queue.claim("cron-1", now=NOW) as again:
        assert again is True


def test_a_claim_left_by_a_dead_launcher_is_taken_over(queue):
    from phlo.orchestrators.wap.serial import CLAIM_STALE_AFTER

    queue.enqueue("cron-1", ["events"], now=NOW)
    with queue.claim("cron-1", now=NOW) as held:
        assert held
        later = NOW + CLAIM_STALE_AFTER + timedelta(seconds=1)
        with queue.claim("cron-1", now=later) as taken:
            assert taken is True


def test_a_claim_file_is_not_read_as_a_queued_launch(queue):
    queue.enqueue("cron-1", ["events"], now=NOW)
    with queue.claim("cron-1", now=NOW):
        assert [launch.logical_run_id for launch in queue.queued()] == ["cron-1"]


def _age(queue, logical, seconds):
    import os

    path = queue.directory / f"{logical}.json"
    moment = path.stat().st_mtime - seconds
    os.utime(path, (moment, moment))


def test_a_held_launch_whose_process_died_leaves_the_line(queue):
    """A launcher killed while waiting in line must not hold its assets for hours."""
    queue.enqueue("manual-1", ["events"], joinable=False, held=True)
    queue.enqueue("cron-2", ["events"])
    assert queue.blockers("cron-2") == ["manual-1"]
    _age(queue, "manual-1", 120)
    assert queue.blockers("cron-2") == []
    assert queue.get("manual-1") is None


def test_a_held_request_whose_process_died_is_released_not_dropped(queue):
    """Nobody asks again for an API request: its consumer must still see it."""
    from phlo.orchestrators.wap.serial import REQUESTED_LAUNCH_KIND

    queue.enqueue("request-1", ["events"], {"kind": REQUESTED_LAUNCH_KIND}, held=True)
    _age(queue, "request-1", 120)
    released = queue.get("request-1")
    assert released is not None and released.held is False
    assert queue.get("request-1").held is False


def test_a_held_launch_kept_fresh_keeps_its_place(queue):
    from phlo.orchestrators.wap import serial

    queue.enqueue("manual-1", ["events"], joinable=False, held=True)
    _age(queue, "manual-1", 120)
    queue.heartbeat("manual-1")
    assert queue.get("manual-1") is not None
    # Only held launches go stale this way; a queued trigger waits for its sensor.
    queue.enqueue("cron-2", ["orders"])
    _age(queue, "cron-2", 3600)
    assert queue.get("cron-2") is not None
    assert serial.WAITER_STALE_AFTER.total_seconds() > serial.WAITER_HEARTBEAT_SECONDS * 4


def test_a_held_launch_outlives_the_queue_cap_while_its_holder_lives(queue):
    """A waiter with a long --timeout keeps its place past ``STALE_AFTER``."""
    queue.enqueue("manual-1", ["events"], joinable=False, held=True, now=NOW - STALE_AFTER * 2)
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.drop_stale(now=NOW) == []
    assert queue.blockers("cron-2", now=NOW) == ["manual-1"]


def test_a_live_held_launch_is_still_joined_past_the_queue_cap(queue):
    first = queue.enqueue("cron-1", ["events"], held=True, now=NOW - STALE_AFTER * 2)
    assert queue.enqueue("cron-2", ["events"], now=NOW) == first


def test_a_retried_request_that_already_launched_is_not_queued_again(queue):
    from phlo.orchestrators.wap.serial import request_launch

    first = request_launch(queue, assets=["events"], requested_by="a", request_id="k")
    _report(queue, first.logical_run_id, "promoted", asset_selection=["events"])
    queue.dequeue(first.logical_run_id)
    again = request_launch(queue, assets=["events"], requested_by="a", request_id="k")
    assert again.logical_run_id == first.logical_run_id
    assert queue.get(first.logical_run_id) is None
    queue.enqueue("cron-2", ["events"])
    assert queue.blockers("cron-2") == []


def test_a_queued_launch_that_started_blocks_through_its_report(queue):
    queue.enqueue("cron-1", ["events"], now=NOW)
    _report(queue, "cron-1", "promoted", asset_selection=["events"])
    queue.enqueue("cron-2", ["events"], joinable=False, now=NOW)
    assert queue.blockers("cron-2", now=NOW) == []


def test_a_launch_still_waiting_its_turn_is_kept_past_the_queue_cap(queue):
    """A long backfill's last partitions wait hours behind live runs of the earlier ones."""
    queue.enqueue("request-1", ["events"], joinable=False, now=NOW - STALE_AFTER * 2)
    queue.keep_waiting("request-1", now=NOW - timedelta(minutes=1))
    # Refreshed recently: a later pass does not rewrite it.
    before = (queue.directory / "request-1.json").read_text()
    queue.keep_waiting("request-1", now=NOW)
    assert (queue.directory / "request-1.json").read_text() == before
    assert queue.drop_stale(now=NOW) == []
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == ["request-1"]
    assert [launch.logical_run_id for launch in queue.queued()] == ["request-1", "cron-2"]
    assert queue.drop_stale(now=NOW + STALE_AFTER) == ["request-1", "cron-2"]


def test_waiting_in_line_holds_its_place_while_it_waits(queue, monkeypatch):
    from phlo.orchestrators.wap import serial

    monkeypatch.setattr(serial, "WAITER_HEARTBEAT_SECONDS", 0.01)
    beats = []
    real = queue.heartbeat
    monkeypatch.setattr(queue, "heartbeat", lambda logical: beats.append(logical) or real(logical))
    with serial.waiting_in_line("manual-1", ["events"], timeout_seconds=5, queue=queue):
        assert queue.get("manual-1").held is True
        import time

        deadline = time.monotonic() + 2
        while not beats and time.monotonic() < deadline:
            time.sleep(0.01)
    assert beats and beats[0] == "manual-1"
    assert queue.get("manual-1") is None


def test_a_requested_launch_is_queued_once_per_request(queue):
    from phlo.orchestrators.wap.serial import queued_launch_id, request_launch

    first = request_launch(
        queue,
        assets=["orders", "events"],
        requested_by="user:ana",
        request_id="key-1",
        partition_key="2026-12-15",
        partitioned_keys=["orders", "events"],
        tags={"phlo/actor": "user:ana"},
    )
    again = request_launch(
        queue, assets=["orders", "events"], requested_by="user:ana", request_id="key-1"
    )
    assert again.logical_run_id == first.logical_run_id
    assert first.logical_run_id == queued_launch_id("request", "user:ana", "key-1")
    assert first.logical_run_id.startswith("request-")
    assert first.assets == ("events", "orders")
    assert first.joinable is False and first.held is False
    assert first.launch == {
        "kind": "request",
        "name": "user:ana",
        "occurrence": "key-1",
        "partition_key": "2026-12-15",
        "partitioned_keys": ["events", "orders"],
        "tags": {"phlo/actor": "user:ana"},
        "environment": None,
    }
    # No trigger joins a person's request.
    assert queue.enqueue("cron-9", ["events", "orders"]).logical_run_id == "cron-9"


def test_the_process_that_starts_a_request_takes_it_over(queue):
    from phlo.orchestrators.wap.serial import request_launch

    queued = request_launch(queue, assets=["events"], requested_by="a", request_id="k")
    held = queue.hold(queued.logical_run_id)
    assert held is not None and held.held is True and held.launch == queued.launch
    assert queue.hold("missing") is None


def test_a_discarded_run_holds_nothing_even_if_its_report_says_pending(queue):
    _report(
        queue,
        "run-1",
        "promotion_pending",
        asset_selection=["events"],
        cleanup_state="cleanup_complete",
    )
    queue.enqueue("cron-2", ["events"], now=NOW)
    assert queue.blockers("cron-2", now=NOW) == []


def test_dropping_an_expired_request_gives_it_an_outcome(queue, monkeypatch):
    """Nothing asks again for an API request; a cron tick fires again."""
    from datetime import UTC, datetime

    from phlo.orchestrators.wap import serial

    long_ago = datetime.now(UTC) - STALE_AFTER * 2
    queue.enqueue("request-1", ["events"], {"kind": serial.REQUESTED_LAUNCH_KIND}, now=long_ago)
    queue.enqueue("cron-1", ["orders"], {"kind": "cron"}, now=long_ago)
    failed: list = []
    monkeypatch.setattr(
        serial, "record_failed_request", lambda logical, error: failed.append(logical)
    )
    assert sorted(serial.drop_stale_launches(queue)) == ["cron-1", "request-1"]
    assert failed == ["request-1"]


def test_a_waiting_command_whose_computer_slept_does_not_jump_the_queue(queue):
    """Its record went stale meanwhile, so it was dropped from the line."""
    _report(queue, "running", "launched", created=datetime.now(UTC))
    naps: list[float] = []

    def sleep(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) == 1:
            long_ago = datetime.now(UTC).timestamp() - 120
            os.utime(queue._path("mine"), (long_ago, long_ago))
            assert queue.get("mine") is None
        elif len(naps) == 3:
            _report(queue, "running", "promoted")

    with waiting_in_line("mine", ["orders"], timeout_seconds=600, queue=queue, sleep=sleep):
        assert len(naps) == 3


def test_a_claim_taken_over_is_not_removed_by_its_first_holder(queue):
    now = datetime.now(UTC)
    with queue.claim("mine", now=now) as first:
        assert first
        with queue.claim("mine", now=now + CLAIM_STALE_AFTER) as second:
            assert second
            with queue.claim("mine", now=now) as third:
                assert not third
    with queue.claim("mine", now=now) as free:
        assert free


def test_a_claim_is_never_held_twice_at_once(queue):
    holders: list[int] = []
    most: list[int] = []

    def launch(_: int) -> None:
        with queue.claim("mine") as claimed:
            if claimed:
                holders.append(1)
                most.append(len(holders))
                time.sleep(0.001)
                holders.pop()

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(launch, range(200)))
    assert set(most) == {1}


def test_a_launch_that_writes_its_record_late_does_not_start_beside_a_later_one(tmp_path):
    """Queue times alone do not order launches: a record is written after its time is taken."""
    slow, fast = WapLaunchQueue(tmp_path), WapLaunchQueue(tmp_path)
    write, writing, go_on = slow._write, threading.Event(), threading.Event()
    preparing: list[str] = []
    most: list[int] = []

    def slow_write(path, record):
        if not writing.is_set():
            writing.set()
            go_on.wait(0.3)
        write(path, record)

    slow._write = slow_write

    def launch(name: str, queue: WapLaunchQueue) -> None:
        with waiting_in_line(name, ["orders"], timeout_seconds=10, queue=queue, poll_seconds=0.01):
            preparing.append(name)
            most.append(len(preparing))
            go_on.set()
            threading.Event().wait(0.1)
            preparing.remove(name)

    with ThreadPoolExecutor(2) as pool:
        early = pool.submit(launch, "early", slow)
        assert writing.wait(5)
        late = pool.submit(launch, "late", fast)
        early.result()
        late.result()
    assert most == [1, 1]


def test_a_starting_launch_holds_up_one_with_an_earlier_time(queue):
    """A container's clock may be behind the one that started a launch already."""
    started = queue.enqueue("cron-1", ["events", "orders"], now=NOW)
    earlier = queue.enqueue("cron-2", ["events"], now=NOW - timedelta(minutes=1))
    other = queue.enqueue("cron-3", ["customers"], now=NOW)
    queue.dequeue("cron-2")
    assert queue.start(started, now=NOW) == []
    assert queue.start(earlier, now=NOW) == ["cron-1"]
    assert queue.start(other, now=NOW) == []


def test_only_one_process_starts_a_launch(queue, tmp_path):
    place = queue.enqueue("cron-1", ["events"])
    other = WapLaunchQueue(tmp_path)
    assert queue.start(place) == []
    assert other.start(place) == ["cron-1"]
    # Nor does the other one take it out of the line meanwhile.
    other.dequeue("cron-1")
    queue.confirm_start("cron-1")
    queue.dequeue("cron-1")
    assert queue.queued() == []


@pytest.mark.parametrize(
    ("prepared", "ended"), [("branch_created", "launch_rejected"), ("launched", "failed")]
)
def test_a_launch_overtaken_while_it_prepared_never_runs(
    queue, tmp_path, monkeypatch, prepared, ended
):
    """Its computer slept during the preparation, and the next launch went on without it."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    with (
        pytest.raises(StartOvertaken, match="manual-1"),
        waiting_in_line("manual-1", ["events"], timeout_seconds=5, queue=queue),
    ):
        _age(queue, "manual-1", 120)
        other = WapLaunchQueue(tmp_path)
        assert other.start(other.enqueue("cron-2", ["events"])) == []
        assert write_wap_report("manual-1", status=prepared)
    report = queue.evidence.read_report("manual-1")
    assert (report["status"], report["failure_reason"]) == (ended, "launch_rejected")
    assert "Nothing ran" in report["launch_error"]
    assert [launch.logical_run_id for launch in queue.queued()] == ["cron-2"]


def test_a_launch_that_slept_while_it_prepared_goes_on_when_nobody_overtook_it(queue):
    with waiting_in_line("manual-1", ["events"], timeout_seconds=5, queue=queue):
        _age(queue, "manual-1", 120)
        other = queue.enqueue("cron-2", ["orders"])
        assert queue.start(other) == []
    assert [launch.logical_run_id for launch in queue.queued()] == ["cron-2"]


def test_a_trigger_whose_launcher_died_can_be_started_again(queue, tmp_path):
    place = queue.enqueue("cron-1", ["events"], now=NOW)
    later = queue.enqueue("cron-2", ["events"], build="later", now=NOW + timedelta(seconds=1))
    assert queue.start(place, now=NOW) == []
    sensor = WapLaunchQueue(tmp_path)
    assert sensor.start(place, now=NOW) == ["cron-1"]
    after = NOW + CLAIM_STALE_AFTER
    assert sensor.start(later, now=after) == ["cron-1"]
    assert sensor.start(place, now=after) == []
    with pytest.raises(StartOvertaken):
        queue.confirm_start("cron-1")
    sensor.confirm_start("cron-1")


def test_a_process_that_starts_a_queued_request_holds_its_place(queue):
    """DBOS records a request's launch, whose process then waits under the same name."""
    from phlo.orchestrators.wap.serial import request_launch

    name = request_launch(queue, assets=["events"], requested_by="a", request_id="k").logical_run_id
    with waiting_in_line(name, ["events"], timeout_seconds=5, queue=queue):
        assert queue.get(name).held is True
    assert queue.queued() == []


def test_abandoned_places_are_removed_by_the_consumer(queue):
    queue.enqueue("manual-1", ["events"], joinable=False, held=True)
    _age(queue, "manual-1", 120)
    assert queue.drop_stale() == []
    assert not queue._path("manual-1").exists()
