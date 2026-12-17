"""Unattended WAP launches of the same assets wait for the run before them."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from phlo.orchestrators.wap.serial import STALE_AFTER, WapLaunchQueue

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
