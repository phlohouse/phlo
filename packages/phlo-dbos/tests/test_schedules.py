"""What the worker decides to start, tick by tick."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from phlo.capabilities.specs import PartitionSpec, WatchSpec
from phlo.exceptions import PhloConfigError

from phlo_dbos import schedules as module
from phlo_dbos.schedules import Schedules, stopped_cursor, watch_job


@pytest.fixture(autouse=True)
def _no_platform_jobs(monkeypatch):
    monkeypatch.setattr("phlo.alerts.alerts_enabled", lambda: False)
    monkeypatch.setattr("phlo.retention.collect_policies", list)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 3, 10, hour, minute, tzinfo=UTC)


def _launches(shop):
    return sorted(shop.store.unfinished(), key=lambda launch: launch["created_at"])


def test_a_new_schedule_starts_at_its_next_slot(shop, asset):
    shop.add(
        asset("a", cron="0 * * * *", partitions=PartitionSpec(kind="daily")),
        asset("b", ("a",), cron="0 * * * *"),
    )
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(_at(8, 30))
    assert _launches(shop) == []
    schedules.tick(_at(9, 0))
    [launch] = _launches(shop)
    units = launch["plan"]["runs"][0]["units"]
    assert [(u["assets"], u["partition"]) for u in units] == [
        (["a"], "2026-03-09"),
        (["b"], None),
    ]
    assert launch["plan"]["tags"]["phlo/scheduled_for"] == "2026-03-10T09:00:00+00:00"
    schedules.tick(_at(9, 0))
    assert len(_launches(shop)) == 1


def test_a_schedule_and_its_day_go_by_the_projects_time_zone(shop, asset, tmp_path, monkeypatch):
    (tmp_path / "phlo.yaml").write_text("timezone: America/New_York\n")
    monkeypatch.chdir(tmp_path)
    shop.add(asset("a", cron="0 6 * * *", partitions=PartitionSpec(kind="daily")))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    assert schedules.describe()[0].startswith("schedule 0 6 * * * (America/New_York), next ")
    assert schedules.jobs()[0]["timezone"] == "America/New_York"
    # The clocks go forward on 8 March 2026: 06:00 moves from 11:00 to 10:00 UTC.
    schedules.tick(datetime(2026, 3, 6, 12, tzinfo=UTC))
    for day, before, slot in ((7, (10, 59), 11), (8, (9, 59), 10)):
        schedules.tick(datetime(2026, 3, day, *before, tzinfo=UTC))
        assert _launches(shop) == []
        schedules.tick(datetime(2026, 3, day, slot, tzinfo=UTC))
        [launch] = _launches(shop)
        assert launch["plan"]["runs"][0]["units"][0]["partition"] == f"2026-03-0{day - 1}"
        shop.store.finish_launch(launch["launch_id"], "success")


def test_missed_slots_become_one_run_once_the_last_one_ended(shop, asset):
    shop.add(asset("a", cron="0 * * * *"))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(_at(8))
    schedules.tick(_at(9))
    [first] = _launches(shop)
    schedules.tick(_at(12))
    assert _launches(shop) == [first]
    shop.store.finish_launch(first["launch_id"], "success")
    schedules.tick(_at(12, 5))
    [second] = _launches(shop)
    assert second["plan"]["tags"]["phlo/scheduled_for"] == "2026-03-10T12:00:00+00:00"


def test_a_slot_recorded_before_a_crash_is_not_run_twice(shop, asset):
    shop.add(asset("a", cron="0 * * * *"))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(_at(8))
    before = shop.store.cursor("schedule:0 * * * *")
    schedules.tick(_at(9))
    [launch] = _launches(shop)
    shop.store.finish_launch(launch["launch_id"], "success")
    shop.store.set_cursor("schedule:0 * * * *", before)
    schedules.tick(_at(9, 1))
    assert _launches(shop) == []


def _until(schedules, condition) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline
        schedules.tick(_at(8))
        time.sleep(0.02)


def test_a_watch_runs_once_for_each_change(shop, asset):
    source = {"change": None}
    polls = []

    def poll():
        polls.append(1)
        return source["change"]

    shop.add(
        asset("a", watch=WatchSpec(fn=poll, interval_seconds=1, with_assets=("b",))),
        asset("b", ("a",)),
    )
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules._next_poll = _Never()
    _until(schedules, lambda: len(polls) > 2)
    assert _launches(shop) == []
    source["change"] = "v1"
    _until(schedules, lambda: _launches(shop))
    [launch] = _launches(shop)
    assert [u["assets"] for u in launch["plan"]["runs"][0]["units"]] == [["a"], ["b"]]
    shop.store.finish_launch(launch["launch_id"], "success")
    seen = len(polls)
    _until(schedules, lambda: len(polls) > seen + 2)
    assert _launches(shop) == []


class _Never(dict):
    """Poll times that never hold a poll back."""

    def __setitem__(self, key, value):
        super().__setitem__(key, 0.0)


@pytest.mark.parametrize("key", ["written_elsewhere", "misspelt"])
def test_a_watch_with_an_asset_that_cannot_run_is_refused_on_load(shop, asset, key):
    outside = replace(asset("written_elsewhere"), run=None)
    watch = WatchSpec(fn=lambda: None, interval_seconds=1, with_assets=(key,))
    shop.add(outside, asset("a", watch=watch))
    with pytest.raises(PhloConfigError, match=f"a watches with {key}"):
        Schedules(shop.project, shop.store, shop.locks, lambda _line: None)


def test_a_poll_that_fails_is_reported_and_tried_again(shop, asset):
    polls, said = [], []

    def poll():
        polls.append(1)
        raise ConnectionError("source is down")

    shop.add(asset("a", watch=WatchSpec(fn=poll, interval_seconds=1)))
    schedules = Schedules(shop.project, shop.store, shop.locks, said.append)
    schedules._next_poll = _Never()
    _until(schedules, lambda: len(polls) > 2)
    assert "could not check its source: source is down" in said[0]


def test_a_source_that_does_not_answer_is_left_told_and_asked_again(shop, asset, monkeypatch):
    monkeypatch.setattr(module, "WATCH_LIMIT_SECONDS", 0.2)
    sent, asked, said = [], [], []
    monkeypatch.setattr(module.reporting, "send", sent.extend)

    def look():
        asked.append(1)
        while len(asked) < 3:  # The first two looks never end by themselves.
            time.sleep(0.01)
        return "new file"

    shop.add(asset("a", watch=WatchSpec(fn=look, interval_seconds=120)))
    schedules = Schedules(shop.project, shop.store, shop.locks, said.append)
    schedules._next_poll = _Never()
    _until(schedules, lambda: shop.store.unfinished("watch:a"))
    assert "The source of a did not answer" in said[0]
    assert "The next look is in 2 minutes" in said[1]
    _until(schedules, lambda: sent)
    assert [event.title for event in sent] == ["Source did not answer: a"]


def test_a_worker_has_looked_though_somebody_stopped_a_watch(shop, asset):
    """Otherwise a machine that may sleep then would stay awake for it."""
    polls = []
    shop.add(asset("a", watch=WatchSpec(fn=lambda: polls.append(1), interval_seconds=1)))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    assert not schedules.looked()
    shop.store.set_cursor(stopped_cursor(watch_job("a")), True)
    schedules.tick(_at(9))
    assert schedules.looked() and polls == []


def test_a_stale_asset_is_alerted_once_per_spell(shop, monkeypatch):
    from phlo.capabilities.alerts import AlertEvent

    sent = []
    stale = AlertEvent(kind="stale", key="stale:a", title="a is stale", message="", subject="a")
    monkeypatch.setattr("phlo.alerts.collect_source_events", lambda _state: ([], {}))
    monkeypatch.setattr("phlo.alerts.deliver", sent.extend)
    answers = [[stale], [stale], [], [stale]]
    monkeypatch.setattr(module, "freshness_events", lambda *_args, **_options: answers.pop(0))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    counts = []
    for _ in range(4):
        schedules._send_alerts()
        counts.append(len(sent))
    assert counts == [1, 1, 1, 2]


def test_alerts_turned_on_and_off_count_without_a_restart(shop, monkeypatch):
    looked = []
    monkeypatch.setattr(
        "phlo.alerts.collect_source_events", lambda state: (looked.append(state), ([], {"n": 1}))[1]
    )
    monkeypatch.setattr(module, "ALERTS_SECONDS", 0.0)
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)

    def tick(on):
        monkeypatch.setattr("phlo.alerts.alerts_enabled", on)
        schedules.tick()
        if "alerts" in schedules._jobs:
            schedules._jobs["alerts"].join()

    def edited() -> bool:
        raise ValueError("phlo.yaml cannot be read")

    tick(lambda: False)
    assert looked == []
    tick(lambda: True)
    # Someone is in the middle of an edit: what was seen stays seen.
    tick(edited)
    tick(lambda: True)
    assert looked == [{}, {"n": 1}]
    tick(lambda: False)
    tick(lambda: True)
    assert looked[-1] == {}


def test_retention_runs_once_a_day(shop, monkeypatch):
    ran = []
    monkeypatch.setattr("phlo.retention.collect_policies", lambda: ["policy"])
    monkeypatch.setattr(module, "enforce_retention", lambda: ran.append(1))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    for moment in (_at(1), _at(3, 16), _at(3, 17), _at(3, 18), _at(9)):
        schedules.tick(moment)
        if "retention" in schedules._jobs:
            schedules._jobs["retention"].join()
    assert ran == [1]


def _built(launch) -> list[tuple[str, str | None]]:
    return [
        (key, unit["partition"])
        for run in launch["plan"]["runs"]
        for unit in run["units"]
        for key in unit["assets"]
    ]


def _loaded(shop, asset: str, *days: str) -> None:
    shop.store.accept_loads(
        [{"asset": asset, "partition_key": day, "loaded_at": 1.0, "run_id": None} for day in days]
    )


def _daily_schedules(shop, asset):
    daily = PartitionSpec(kind="daily")
    shop.add(
        asset("a", cron="0 * * * *", partitions=daily),
        asset("b", cron="0 * * * *", partitions=daily),
        asset("model", ("a", "b"), cron="0 * * * *"),
    )
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(_at(8))
    return schedules


def test_a_run_first_loads_the_days_that_were_missed(shop, asset):
    schedules = _daily_schedules(shop, asset)
    _loaded(shop, "a", "2026-03-05", "2026-03-07")
    _loaded(shop, "b", "2026-03-07")
    schedules.tick(_at(9))
    [launch] = _launches(shop)
    assert _built(launch) == [
        ("a", "2026-03-06"),
        ("a", "2026-03-08"),
        ("b", "2026-03-08"),
        ("a", "2026-03-09"),
        ("b", "2026-03-09"),
        ("model", None),
    ]
    assert launch["plan"]["keep_going"]
    # The same day is not looked at again until tomorrow, whatever became of it.
    shop.store.finish_launch(launch["launch_id"], "failed")
    schedules.tick(_at(10))
    [again] = _launches(shop)
    assert _built(again) == [("a", "2026-03-09"), ("b", "2026-03-09"), ("model", None)]


@pytest.mark.parametrize("staged", [False, True])
def test_a_table_on_another_schedule_is_built_again_with_the_day(shop, asset, monkeypatch, staged):
    """``b`` ran at its own time, without the day of ``a`` that had failed."""
    monkeypatch.setattr(module.wap, "enabled", lambda: staged)
    monkeypatch.setattr(Schedules, "_tick_wap", lambda self, now: None)
    daily = PartitionSpec(kind="daily")
    shop.add(
        asset("a", cron="0 * * * *", partitions=daily),
        asset("b", ("a",), cron="0 23 * * *", partitions=daily),
    )
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(_at(8))
    _loaded(shop, "a", "2026-03-06", "2026-03-08")
    _loaded(shop, "b", "2026-03-06", "2026-03-07", "2026-03-08")
    schedules.tick(_at(9))
    built = [one for launch in _launches(shop) for one in _built(launch)]
    assert built == [("a", "2026-03-07"), ("b", "2026-03-07"), ("a", "2026-03-09")]


@pytest.mark.parametrize("staged", [False, True])
def test_what_the_missed_days_read_is_built_before_them(shop, asset, monkeypatch, staged):
    monkeypatch.setattr(module.wap, "enabled", lambda: staged)
    monkeypatch.setattr(Schedules, "_tick_wap", lambda self, now: None)
    daily = PartitionSpec(kind="daily")
    shop.add(
        asset("shops", cron="0 * * * *"),
        asset("orders", ("shops",), cron="0 * * * *", partitions=daily),
        asset("sales", ("orders",), cron="0 * * * *"),
    )
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    schedules.tick(_at(8))
    _loaded(shop, "orders", "2026-03-06")
    schedules.tick(_at(9))
    today = [("orders", "2026-03-09"), ("sales", None)]
    launches = [_built(launch) for launch in _launches(shop)]
    if staged:
        assert launches == [
            [("shops", None), ("orders", "2026-03-07")],
            [("orders", "2026-03-08")],
            [("shops", None), *today],
        ]
    else:
        assert launches == [
            [("shops", None), ("orders", "2026-03-07"), ("orders", "2026-03-08"), *today]
        ]


def test_missed_days_can_be_left_alone(shop, asset, tmp_path, monkeypatch):
    (tmp_path / "phlo.yaml").write_text("schedules: {catch_up_days: 0}\n")
    monkeypatch.chdir(tmp_path)
    schedules = _daily_schedules(shop, asset)
    _loaded(shop, "a", "2026-03-05")
    schedules.tick(_at(9))
    [launch] = _launches(shop)
    assert ("a", "2026-03-08") not in _built(launch)


def test_a_staged_launch_is_made_for_each_missed_day(shop, asset, monkeypatch):
    monkeypatch.setattr(module.wap, "enabled", lambda: True)
    monkeypatch.setattr(Schedules, "_tick_wap", lambda self, now: None)
    schedules = _daily_schedules(shop, asset)
    _loaded(shop, "a", "2026-03-07")
    schedules.tick(_at(9))
    assert [_built(launch) for launch in _launches(shop)] == [
        [("a", "2026-03-08")],
        [("a", "2026-03-09"), ("b", "2026-03-09"), ("model", None)],
    ]


def test_tidying_and_the_heartbeat_run_when_asked_for(shop, asset, tmp_path, monkeypatch):
    (tmp_path / "phlo.yaml").write_text(
        "schedules: {heartbeat: 'https://hc.example/x', tidy: 0 4 * * *}\n"
    )
    monkeypatch.chdir(tmp_path)
    did = []
    monkeypatch.setattr(module, "send_heartbeat", lambda: did.append("heartbeat"))
    monkeypatch.setattr(module, "tidy_tables", lambda: did.append("tidy"))
    shop.add(asset("a"))
    schedules = Schedules(shop.project, shop.store, shop.locks, lambda _line: None)
    assert schedules.describe() == ["tidying tables: 0 4 * * * (UTC)", "heartbeat: every 5 minutes"]
    schedules.tick(_at(3))
    schedules._jobs["heartbeat"].join()
    schedules.tick(_at(5))
    schedules._jobs["tidying"].join()
    assert did == ["heartbeat", "tidy"]


def test_a_schedule_that_never_comes_is_refused_on_load(shop, asset):
    """It ended the worker at its first tick, and the next worker too."""
    shop.add(asset("orders", cron="0 0 30 2 *"))
    with pytest.raises(PhloConfigError, match="orders: .* never runs"):
        Schedules(shop.project, shop.store, shop.locks, print)


def test_a_schedule_that_comes_back_starts_with_its_next_slot(shop, asset):
    shop.store.set_cursor("schedule:0 6 * * *", "2026-01-01T06:00:00")
    shop.store.set_cursor("caught_up:schedule:0 6 * * *", "2025-12-31")
    shop.store.set_cursor("stopped:schedule 0 6 * * *", True)
    Schedules(shop.project, shop.store, shop.locks, print)
    assert shop.store.cursor("schedule:0 6 * * *") is None
    assert shop.store.cursor("caught_up:schedule:0 6 * * *") is None
    assert shop.store.cursor("stopped:schedule 0 6 * * *") is True
