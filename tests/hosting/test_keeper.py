"""The process that keeps a hosted project's machine awake, and lets it sleep."""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

import pytest

from phlo.capabilities.hosts import HostError, HostPlan
from phlo.capabilities.interfaces import Activity, WakeTime
from phlo.capabilities.private_networks import PrivateNetworkError
from phlo.config.sharing import RECORD, VISIT, Sharing
from phlo.deploy import hold as holds
from phlo.deploy.engine import record_first
from phlo.hosting import keeper as keeping
from phlo.hosting import machine
from phlo.hosting.keeper import Keeper, backup_due, commands_from_outside, next_wake
from phlo.sharing import keep

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

LONDON = ZoneInfo("Europe/London")
PLAN = HostPlan("shop", "lhr", "small", 2048, 5)
CONFIG = """\
format_version: 2
name: shop
host: {provider: test, name: shop-1a2b3c, region: lhr, size: small}
"""


def git(root: Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
        cwd=root,
        check=True,
    )


class Orchestrator:
    """Says what the test wants, and what a real one is asked."""

    def __init__(self) -> None:
        self.runs: list[str] = []
        self.starting: list[str] = []
        self.times: list[WakeTime] = [WakeTime("0 6 * * *", "UTC")]
        self.still_running: list[str] = []

    def activity(self, _project: Any, *, since: float) -> Activity:
        return Activity(tuple(self.runs), tuple(self.starting))

    def wake_times(self, _project: Any) -> Sequence[WakeTime]:
        return self.times

    def hold_runs(self, _project: Any) -> Sequence[str]:
        return self.still_running


class Host:
    title = "Test host"

    def __init__(self) -> None:
        self.told: list[tuple[datetime | None, str | None]] = []
        self.refuses = 0

    def before_sleep(self, _plan: HostPlan, wake_at: datetime | None) -> None:
        if self.refuses:
            self.refuses -= 1
            raise HostError("try later")
        self.told.append((wake_at, os.environ.get("TEST_TOKEN")))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A keeper on a clock that only its own waiting moves."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "phlo.yaml").write_text(CONFIG)
    (root / machine.MARK).parent.mkdir(parents=True)
    (root / machine.MARK).touch()
    (tmp_path / "sessions").mkdir()
    monkeypatch.delenv("TEST_TOKEN", raising=False)
    monkeypatch.setattr(
        "phlo.cli.commands.services.containerless.process_services", lambda _root: ["worker"]
    )
    made = SimpleNamespace(
        root=root,
        now=0.0,
        ran=[],
        at={},
        sessions=tmp_path / "sessions",
        orchestrator=Orchestrator(),
    )

    def pause(seconds: float) -> None:
        made.now += seconds
        for moment in [item for item in made.at if item <= made.now]:
            made.at.pop(moment)()
        assert made.now < 7200, "it never sleeps"

    def run_phlo(_root: Path, *command: str) -> int:
        made.ran.append(command)
        return 0

    made.host = Host()
    made.keeper = Keeper(
        root,
        made.host,  # type: ignore[arg-type]  # reason: only what the keeper calls
        PLAN,
        made.orchestrator,
        {"TEST_TOKEN": "secret"},
        run_phlo=run_phlo,
        clock=lambda: made.now,
        pause=pause,
        awake_mark=tmp_path / "awake",
        sessions=made.sessions,
    )
    return made


def test_it_sleeps_once_nothing_is_left_and_tells_the_host_when_to_wake_it(world) -> None:
    world.keeper.keep()
    assert world.now == pytest.approx(keeping.QUIET_SECONDS, abs=10)
    [(wake_at, token)] = world.host.told
    assert wake_at is not None and (wake_at.hour, wake_at.minute) == (6, 0)
    # Only the host sees its token, and only then.
    assert token == "secret" and "TEST_TOKEN" not in os.environ
    # Nothing may start any more, until the machine is awake again.
    hold = holds.current_hold(world.root)
    assert hold is not None and hold.version == ""
    assert not world.keeper.awake_mark.exists()
    world.keeper.stop()
    assert world.ran[-1] == ("services", "stop")
    assert holds.current_hold(world.root) is None


def test_a_load_keeps_it_awake(world) -> None:
    world.orchestrator.runs = ["orders"]
    world.at[1000.0] = world.orchestrator.runs.clear
    world.keeper.keep()
    assert world.now >= 1000 + keeping.QUIET_SECONDS - 15


def test_a_worker_that_never_gets_ready_does_not_keep_it_awake_for_ever(world) -> None:
    world.orchestrator.starting = ["the worker"]
    world.keeper.keep()
    assert world.now >= keeping.STARTING_SECONDS


def test_a_command_from_outside_keeps_it_awake(world) -> None:
    session = world.sessions / str(os.getpid())
    session.touch()
    world.at[600.0] = session.unlink
    world.keeper.keep()
    assert world.now >= 600 + keeping.QUIET_SECONDS - 15


def test_a_run_that_starts_at_the_last_moment_is_not_cut_short(world) -> None:
    world.orchestrator.still_running = ["orders"]
    world.at[300.0] = world.orchestrator.still_running.clear
    world.keeper.keep()
    assert world.now >= 300 and len(world.host.told) == 1


def test_it_stays_awake_when_the_host_was_not_told(world) -> None:
    world.host.refuses = 2
    world.keeper.keep()
    assert world.now >= 2 * keeping._TRY_AGAIN_SECONDS
    assert len(world.host.told) == 1


def test_it_does_not_sleep_right_before_a_load(world) -> None:
    soon = datetime.now(UTC) + timedelta(minutes=2)
    world.orchestrator.times = [WakeTime(f"{soon.minute} {soon.hour} * * *", "UTC")]
    world.at[700.0] = lambda: setattr(world.orchestrator, "times", [])
    world.keeper.keep()
    assert world.now >= 700
    assert world.host.told == [(None, "secret")]


def test_the_backup_is_made_before_it_sleeps(world, monkeypatch) -> None:
    due = [True]
    monkeypatch.setattr(Keeper, "_backup_due", lambda _self: bool(due and due.pop()))
    world.keeper.keep()
    assert ("backup", "run") in world.ran


def test_settings_that_change_while_it_is_awake_count(world) -> None:
    yaml = world.root / "phlo.yaml"
    world.orchestrator.times = []
    world.at[60.0] = lambda: yaml.write_text(
        CONFIG.replace("small}", "small, wake: ['0 6 * * *']}")
    )
    world.keeper.keep()
    [(wake_at, _token)] = world.host.told
    assert wake_at is not None and wake_at.hour == 6


def test_a_version_put_live_goes_on_with_its_own_phlo(world) -> None:
    git(world.root, "init", "-q")
    git(world.root, "commit", "-q", "--allow-empty", "-m", "one")
    record_first(world.root, by=None)

    def deploy() -> None:
        git(world.root, "commit", "-q", "--allow-empty", "-m", "two")
        record_first(world.root, by=None)

    world.at[60.0] = deploy
    assert not world.keeper.keep()
    # Nothing was stopped, and the host was not told of a sleep.
    assert world.now < 70 and world.host.told == []
    assert world.keeper.awake_mark.exists() and ("services", "stop") not in world.ran
    assert world.keeper.keep()


def test_a_hold_of_a_sleep_that_was_cut_short_is_lifted_when_it_wakes(world) -> None:
    holds.place_hold(world.root, "")
    world.at[1.0] = lambda: world.ran.append(("hold", holds.current_hold(world.root)))
    world.keeper.keep()
    assert ("hold", None) in world.ran


def test_a_deploys_hold_is_left_to_the_deploy(world) -> None:
    holds.place_hold(world.root, "v2")
    world.keeper.stop()
    hold = holds.current_hold(world.root)
    assert hold is not None and hold.version == "v2"


# -- times


def test_the_first_of_all_times_counts_each_on_its_own_clock() -> None:
    now = datetime(2026, 7, 1, 0, 0, tzinfo=UTC)
    times = [WakeTime("0 6 * * *", "UTC"), WakeTime("30 5 * * *", "America/New_York")]
    assert next_wake(times, None, [], LONDON, now) == datetime(2026, 7, 1, 6, tzinfo=UTC)
    # Two o'clock in London is one o'clock UTC in summer.
    assert next_wake(times, "0 2 * * *", [], LONDON, now) == datetime(2026, 7, 1, 1, tzinfo=UTC)
    assert next_wake([], None, ["15 0 * * *"], ZoneInfo("UTC"), now) == now + timedelta(minutes=15)
    assert next_wake([], None, [], LONDON, now) is None


@pytest.mark.parametrize(
    ("tried", "expected"),
    [
        (None, True),
        ("2026-01-30T02:00:05+00:00", True),
        # A failed one counts: it does not try all night.
        ("2026-01-31T02:00:05+00:00", False),
    ],
)
def test_a_backup_missed_while_it_slept_is_made_once(tried, expected) -> None:
    last = {"started_at": tried} if tried else None
    since, now = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 31, 6, tzinfo=UTC)
    assert backup_due("0 2 * * *", last, since, ZoneInfo("UTC"), now) is expected
    assert not backup_due(None, last, since, ZoneInfo("UTC"), now)


def test_a_backup_that_gave_way_to_a_restore_is_made_after_it(world, monkeypatch) -> None:
    now = datetime(2026, 1, 31, 6, tzinfo=UTC)
    last = {"started_at": "2026-01-31T02:00:05+00:00", "status": "skipped"}
    since = datetime(2026, 1, 1, tzinfo=UTC)
    assert backup_due("0 2 * * *", last, since, ZoneInfo("UTC"), now)
    # It waits before it tries again.
    monkeypatch.setattr(Keeper, "_backup_due", lambda _self: world.now < 100)
    world.keeper.keep()
    assert 2 <= world.ran.count(("backup", "run")) <= 4


def test_no_backup_begins_during_a_restore(world, monkeypatch) -> None:
    monkeypatch.setattr(Keeper, "_backup_due", lambda _self: world.now < 100)
    monkeypatch.setattr("phlo.deploy.hold.paused", lambda _root: world.now < 200)
    world.keeper.keep()
    assert ("backup", "run") not in world.ran


def test_a_new_machine_does_not_begin_with_a_backup_of_nothing() -> None:
    now = datetime(2026, 1, 31, 6, tzinfo=UTC)
    assert not backup_due("0 2 * * *", None, now - timedelta(hours=1), ZoneInfo("UTC"), now)


def test_a_command_that_ended_no_longer_counts(tmp_path: Path) -> None:
    (tmp_path / str(os.getpid())).touch()
    (tmp_path / "999999999").touch()
    assert commands_from_outside(tmp_path) == 1
    assert [item.name for item in tmp_path.iterdir()] == [str(os.getpid())]


# -- a project that does not start


@pytest.mark.parametrize("somebody", [True, False])
def test_a_broken_project_is_tried_again_after_somebody_was_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, somebody: bool
) -> None:
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    if somebody:
        (sessions / "999999999").touch()  # A command that is over before anyone looks.
    looks: list[float] = []
    again: list[bool] = []

    def broken(_root: Path) -> None:
        raise RuntimeError("it does not load")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(machine, "AWAKE", str(tmp_path / "run" / "awake"))
    monkeypatch.setattr(keeping, "_run", broken)
    monkeypatch.setattr(keeping.signal, "signal", lambda *_: None)
    monkeypatch.setattr(machine, "SESSIONS", str(sessions))
    monkeypatch.setattr(keeping, "time", SimpleNamespace(sleep=looks.append))
    monkeypatch.setattr(keeping, "_start_again", lambda: again.append(True))
    assert keeping.main() == 0
    assert bool(again) is somebody
    assert len(looks) == (1 if somebody else keeping.QUIET_SECONDS / keeping.LOOK_SECONDS)


class Network:
    """A private network that phlo runs on the machine."""

    title = "Fake"

    def __init__(self) -> None:
        self.did: list[str] = []
        self.fails = False

    def with_options(self, _options: Any) -> Network:
        return self

    here = published = publish = withdraw = visitor = join = lambda *_: None

    def bring(self, folder: Path, _progress: Any) -> None:
        self.did.append(f"bring {folder.name}")
        if self.fails:
            raise PrivateNetworkError("no way out")

    def stop(self, folder: Path) -> None:
        self.did.append(f"stop {folder.name}")


@pytest.fixture
def network(world, monkeypatch: pytest.MonkeyPatch) -> Network:
    network = Network()
    monkeypatch.setattr("phlo.sharing.networks", lambda: {"fake": network})
    keep(world.root, Sharing("fake", "shop.example.net", 443, "k" * 40))
    return network


def test_the_network_of_a_shared_project_runs_while_the_machine_is_awake(
    world, network, capsys
) -> None:
    network.fails = True
    world.at[100.0] = lambda: setattr(network, "fails", False)
    world.keeper.keep()
    world.keeper.stop()
    # One that does not start is tried again now and then, and keeps nothing else waiting.
    assert network.did == ["bring fake", "stop fake"]
    assert capsys.readouterr().out.count("no way out") == 1
    network.did.clear()
    (world.root / RECORD).write_text("{")
    world.keeper._network_after = 0.0
    world.keeper.keep()
    assert network.did == []


def test_somebody_who_looks_at_the_shared_observatory_keeps_it_awake(world, network) -> None:
    (world.root / VISIT).parent.mkdir(parents=True)
    world.at[60.0] = (world.root / VISIT).touch
    world.at[1500.0] = (world.root / VISIT).unlink  # Its time is a real one, which stands still.
    world.keeper.keep()
    assert world.now >= 1500


def test_it_stays_awake_in_its_open_hours_and_wakes_for_them(world) -> None:
    now = datetime.now(UTC)
    yaml = world.root / "phlo.yaml"
    yaml.write_text(CONFIG.replace("small}", "small, awake: ['* * * * *']}"))
    other = (now + timedelta(hours=12)).hour
    world.orchestrator.times = []
    world.at[900.0] = lambda: yaml.write_text(
        CONFIG.replace("small}", f"small, awake: ['* {other} * * *']}}")
    )
    world.keeper.keep()
    assert world.now >= 900
    [(wake_at, _token)] = world.host.told
    assert wake_at is not None and (wake_at.hour, wake_at.minute) == (other, 0)
