"""phlo's own jobs start at their times, once, and after phlo was off."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from phlo.hostjobs import helper as helper_module
from phlo.hostjobs import kinds, store, upkeep
from phlo.hostjobs.helper import Helper
from phlo.hostjobs.upkeep import Clock

NOON = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def _settings(root: Path, text: str = "") -> None:
    # The helper goes on through a change, so what it read before is not cleared for it.
    (root / "phlo.yaml").write_text(f"name: shop\n{text}", encoding="utf-8")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".phlo").mkdir()
    _settings(tmp_path)
    return tmp_path


def _due(clock: Clock, start: datetime, end: datetime) -> list[tuple[str, datetime]]:
    """What begins while the helper runs from ``start`` to ``end``, and when."""
    begun, now = [], start
    while now <= end:
        for job, slot in clock.due(now):
            clock.started(job, slot)
            begun.append((job.name, now))
        now += timedelta(seconds=30)
    return begun


def test_the_first_look_for_an_update_does_not_wait_for_its_time(root: Path) -> None:
    begun = _due(Clock(root), NOON, NOON + timedelta(days=1))
    # Some minutes after the start, and then at seven. Old data is deleted in between.
    assert begun == [
        ("updates", NOON + timedelta(minutes=5)),
        ("old-data", datetime(2027, 1, 1, 3, 17, tzinfo=UTC)),
        ("updates", datetime(2027, 1, 1, 7, 0, tzinfo=UTC)),
    ]


def test_a_new_schedule_starts_with_its_next_time(root: Path) -> None:
    _settings(root, "timezone: Europe/Paris\nupkeep: {updates: never, old_data: never}\n")
    clock = Clock(root)
    assert _due(clock, NOON, NOON + timedelta(minutes=10)) == []
    _settings(
        root,
        "timezone: Europe/Paris\nupkeep: {updates: never, old_data: never}\nbackup: {schedule: 0 2 * * *}\n",
    )
    begun = _due(clock, NOON + timedelta(minutes=11), NOON + timedelta(days=1))
    assert begun == [("backups", datetime(2027, 1, 1, 1, 0, tzinfo=UTC))]


def test_what_was_missed_runs_once_some_minutes_after_phlo_is_back(root: Path) -> None:
    _settings(root, "upkeep: {updates: never, old_data: never}\nbackup: {schedule: 0 2 * * *}\n")
    _due(Clock(root), NOON, NOON + timedelta(minutes=1))
    back = NOON + timedelta(days=3)
    begun = _due(Clock(root), back, back + timedelta(hours=1))
    assert begun == [("backups", back + timedelta(minutes=5))]


def test_a_computer_that_slept_gets_the_same_minutes(root: Path) -> None:
    _settings(root, "upkeep: {updates: never, old_data: never}\nbackup: {schedule: 0 2 * * *}\n")
    clock = Clock(root)
    _due(clock, NOON, NOON + timedelta(minutes=10))
    awake = NOON + timedelta(days=1)
    begun = _due(clock, awake, awake + timedelta(hours=1))
    assert begun == [("backups", awake + timedelta(minutes=5))]


def test_what_someone_asked_for_after_its_time_is_not_done_again(root: Path) -> None:
    clock = Clock(root)
    asked = store.Job(
        id="a" * 32,
        kind="upgrades.check",
        details={},
        asked_by="dana",
        asked_at=NOON,
        started_at=NOON,
        state="done",
    )
    clock.finished(asked)
    begun = _due(clock, NOON, NOON + timedelta(days=1))
    assert begun[-1] == ("updates", datetime(2027, 1, 1, 7, 0, tzinfo=UTC))
    assert len(begun) == 2


def test_a_broken_phlo_yaml_waits_for_its_next_version(root: Path) -> None:
    clock = Clock(root)
    (root / "phlo.yaml").write_text("name: [", encoding="utf-8")
    assert _due(clock, NOON, NOON + timedelta(minutes=10)) == []
    _settings(root)
    assert _due(clock, NOON + timedelta(minutes=11), NOON + timedelta(minutes=20))


def test_a_machine_of_phlo_host_makes_the_backups_itself(root: Path) -> None:
    machine = "host: {provider: fly, name: shed, region: cdg, size: shared-cpu-1x}\n"
    _settings(
        root,
        f"{machine}upkeep: {{updates: never, old_data: never}}\nbackup: {{schedule: 0 2 * * *}}\n",
    )
    assert _due(Clock(root), NOON, NOON + timedelta(days=2)) == []
    backups = upkeep.overview(root, NOON)["jobs"][1]
    assert backups["elsewhere"] == "The machine shed does it."
    assert upkeep.is_wanted(root) is False


def test_that_machine_tidies_as_soon_as_it_is_awake(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = "host: {provider: fly, name: shed, region: cdg, size: shared-cpu-1x}\n"
    _settings(root, f"{machine}upkeep: {{updates: never}}\nschedules: {{tidy: 0 4 * * *}}\n")
    assert _due(Clock(root), NOON, NOON + timedelta(days=2)) == []
    monkeypatch.setattr(upkeep, "on_host", lambda _root: True)
    _due(Clock(root), NOON, NOON + timedelta(minutes=2))
    awake = NOON + timedelta(days=1)
    begun = _due(Clock(root), awake, awake + timedelta(minutes=2))
    assert begun == [("tidy", awake), ("old-data", awake)]


@pytest.mark.parametrize(
    ("name", "result", "says"),
    [
        ("tidy", {"tables": []}, "There are no tables yet."),
        (
            "tidy",
            {"tables": [{"files_before": 24, "files_after": 1}]},
            "1 table looked at, 23 files fewer.",
        ),
        ("tidy", {"tables": [{"files_before": 1, "files_after": 1}]}, "1 table looked at."),
        (
            "old-data",
            {"tables": [], "rows": 0},
            "No table says how long it keeps its rows, so nothing is deleted.",
        ),
        (
            "old-data",
            {"tables": [{}, {}], "rows": 1200},
            "1,200 rows deleted, in 2 tables with a limit.",
        ),
    ],
)
def test_it_says_what_the_tables_lost(name: str, result: dict[str, Any], says: str) -> None:
    assert upkeep.find_job(name).outcome(result) == says


def test_an_alert_tells_when_old_data_could_not_be_deleted(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told = threading.Event()
    sent: list[Any] = []

    def deliver(events: list[Any], _root: Path) -> None:
        sent.extend(events)
        told.set()

    monkeypatch.setattr("phlo.alerts.core.alerts_enabled", lambda _root: True)
    monkeypatch.setattr("phlo.alerts.outbox.deliver", deliver)
    done = store.Job(
        id="b" * 32,
        kind="retention.run",
        details={},
        asked_by="dana",
        asked_at=NOON,
        started_at=NOON,
        state="failed",
        said="raw.orders: the disk is full",
    )
    clock = Clock(root)
    # Who asked for it sees that it failed.
    clock.finished(done)
    clock.finished(done.model_copy(update={"asked_by": upkeep.ASKED_BY}))
    assert told.wait(10)
    assert [(event.kind, event.message) for event in sent] == [
        ("upkeep_failed", "raw.orders: the disk is full")
    ]


# -- through the helper


@pytest.fixture
def fake(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A ``phlo`` that found a newer one, and a helper that does not wait to settle."""
    package = root / "fake" / "phlo"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (package / "__main__.py").write_text(
        "import json, pathlib, sys, time\n"
        "while pathlib.Path('hold').exists(): time.sleep(0.02)\n"
        "data = {'newer': True, 'now': '0.20.0', 'newest': '0.21.0'}\n"
        "broken = pathlib.Path('broken').exists()\n"
        "print(json.dumps({'data': data, 'errors': ['No answer.'] if broken else []}))\n"
        "sys.exit(broken)\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(root / "fake"))
    monkeypatch.setattr(upkeep, "_SETTLE", timedelta(0))
    monkeypatch.setattr(upkeep, "_EVERY", timedelta(0))
    return root


def _work(helper: Helper, until: Any) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        helper._finish()
        helper._keep_up()
        helper._take()
        helper._say()
        if until():
            return
        # reason: the job is a real process, and the helper has nothing that tells of its end.
        time.sleep(0.02)
    raise AssertionError("The helper did not get there.")


def test_the_helper_does_it_and_every_page_can_tell(fake: Path) -> None:
    helper = Helper(fake)
    _work(helper, lambda: upkeep.overview(fake)["jobs"][0]["last"])

    found = upkeep.overview(fake)
    job = store.recent(fake, 5)[0]
    assert (job.kind, job.asked_by, job.state) == ("upgrades.check", "phlo", "done")
    assert found["running"] is True
    assert found["update"] == {"now": "0.20.0", "newest": "0.21.0"}
    assert found["jobs"][0]["last"]["said"] == "There is a newer phlo: 0.21.0."
    assert found["jobs"][0]["when"] == "every day at 07:00"

    # One that does not work takes nothing back of what the last one found.
    (fake / "broken").touch()
    asked = store.ask(fake, "upgrades.check", {}, "dana")
    _work(helper, lambda: upkeep.overview(fake)["jobs"][0]["last"]["job_id"] == asked.id)
    found = upkeep.overview(fake)
    assert found["jobs"][0]["last"]["state"] == "failed"
    assert found["jobs"][0]["last"]["said"] == "No answer."
    assert found["update"] == {"now": "0.20.0", "newest": "0.21.0"}

    # Another phlo is here now, so what the one before found is over.
    helper.version += ".post1"
    helper._say(leaving=False)
    helper._said_at = float("-inf")
    helper._say()
    assert upkeep.overview(fake)["update"] is None


def test_it_waits_for_what_must_run_alone_and_can_be_stopped_first(
    fake: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _settings(fake, "upkeep: {updates: never, old_data: never}\nbackup: {schedule: '* * * * *'}\n")
    (fake / "hold").touch()
    helper = Helper(fake)
    store.ask(fake, "services.restart", {"services": ["trino"]}, "dana")
    helper._take()
    kept = helper._clock._kept
    clock_now = datetime.now(UTC)
    helper._clock.due(clock_now)
    kept.times["backups"].since = clock_now - timedelta(minutes=5)
    helper._keep_up()
    waiting = store.recent(fake, 5)[0]
    assert (waiting.kind, waiting.state) == ("backups.run", "waiting")
    helper._say()
    assert upkeep.overview(fake)["jobs"][1]["going"] == waiting.id

    # What someone asks for after it comes after it.
    later = store.ask(fake, "upgrades.check", {}, "dana")
    store.ask_to_stop(fake, waiting.id)
    (fake / "hold").unlink()
    _work(helper, lambda: (store.find(fake, later.id) or later).state == "done")
    stopped = store.find(fake, waiting.id)
    assert stopped is not None and stopped.state == "stopped"
    helper._drop_own()


def test_one_that_still_waited_when_phlo_went_is_due_again(fake: Path) -> None:
    helper = Helper(fake)
    helper._running.append(cast(Any, _Busy()))
    helper._keep_up()
    waiting = store.recent(fake, 5)[0]
    helper._drop_own()
    dropped = store.find(fake, waiting.id)
    assert dropped is not None and dropped.state == "interrupted"
    assert [job.name for job, _ in Clock(fake).due(datetime.now(UTC))] == ["updates"]


class _Busy:
    kind = kinds.KINDS["upgrades.apply"]
    job = store.Job(id="a" * 32, kind="upgrades.apply", details={}, asked_by="dana", asked_at=NOON)


def test_the_helper_has_the_names_that_the_jobs_use() -> None:
    assert all(job.kind in kinds.KINDS for job in upkeep.JOBS)
    assert helper_module.ASKED_BY == "phlo"
