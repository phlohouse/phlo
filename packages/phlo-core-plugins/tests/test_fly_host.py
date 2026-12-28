"""Fly.io as a project's host, against a stand-in for its API and for flyctl."""

from __future__ import annotations

import ast
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from phlo.capabilities.hosts import HostError, HostPlan, ProjectHost
from phlo.hosting.machine import boot_files
from phlo_testing.fly_stand_in import TOKEN, FlyStandIn

from phlo_core.fly import api, waker
from phlo_core.fly.api import TOKEN_VARIABLE, WAKE_AT, App, FlyError, authorization
from phlo_core.fly.host import FlyHost

PLAN = HostPlan(name="shop-1a2b3c", region="lhr", size="shared-cpu-8x", memory_mb=2048, disk_gb=5)
NOW = datetime(2026, 1, 31, 4, 0, tzinfo=UTC)


@pytest.fixture
def fly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    stand_in = FlyStandIn(tmp_path)
    program = stand_in.flyctl(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(program.parent))
    monkeypatch.setenv("FLY_FLAPS_BASE_URL", stand_in.url)
    for name in ("FLY_API_TOKEN", "FLY_ACCESS_TOKEN", "FLY_ORG", TOKEN_VARIABLE):
        monkeypatch.delenv(name, raising=False)
    yield stand_in
    stand_in.close()


@pytest.fixture
def host(fly: FlyStandIn) -> FlyHost:
    made = FlyHost()
    made.create(PLAN, boot_files(made.private_variables), lambda _step: None)
    fly.calls.clear()
    return made


def sleep(fly: FlyStandIn, name: str = "project", code: int = 0, *, oom: bool = False) -> None:
    fly.ended(fly.apps[PLAN.name], fly.machine(PLAN.name, name), code, oom=oom)


def on_machine(fly: FlyStandIn, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TOKEN_VARIABLE, fly.apps[PLAN.name].secrets[TOKEN_VARIABLE])
    monkeypatch.setenv("FLY_MACHINE_ID", fly.machine(PLAN.name)["id"])


# -- making it


def test_it_makes_a_private_machine_with_a_disk_and_one_that_wakes_it(fly, host) -> None:
    assert isinstance(host, ProjectHost)
    app = fly.apps[PLAN.name]
    assert app.settings["network"] == PLAN.name
    project, small = fly.machine(PLAN.name), fly.machine(PLAN.name, "waker")
    # Nothing on the internet leads to either.
    assert "services" not in project["config"] and "services" not in small["config"]
    assert not any("ip" in path for _, path in fly.calls)
    assert project["config"]["restart"]["policy"] == "on-failure"
    assert "schedule" not in project["config"]  # Such a machine cannot be started by hand.
    assert project["config"]["mounts"] == [{"volume": app.volumes[0]["id"], "path": "/data"}]
    assert small["config"]["schedule"] == "hourly"
    # Fly.io shows a machine's settings to anyone who may see the app.
    assert TOKEN not in str(project) + str(small)
    assert app.secrets == {TOKEN_VARIABLE: f"FlyV1 {TOKEN}"}


def test_making_it_goes_on_where_it_stopped(fly) -> None:
    host = FlyHost()
    boot = boot_files(host.private_variables)
    fly.refusals["POST", "/volumes"] = (422, {"error": "no capacity in lhr"})
    with pytest.raises(HostError, match="no capacity in lhr"):
        host.create(PLAN, boot, lambda _step: None)
    assert host.state(PLAN).state == "missing"
    host.create(PLAN, boot, lambda _step: None)
    assert host.state(PLAN).state == "awake"
    assert [item["name"] for item in fly.apps[PLAN.name].machines] == ["waker", "project"]


def test_a_name_is_taken_by_any_app_of_that_name(fly, host) -> None:
    from dataclasses import replace

    assert host.taken(PLAN) and not host.taken(replace(PLAN, name="free"))
    # An app without a machine is somebody's too, and so is one that this account may not see.
    fly.apps[PLAN.name].machines.clear()
    assert host.taken(PLAN)
    fly.refusals["GET", f"/apps/{PLAN.name}"] = (403, {"error": "unauthorized"})
    assert host.taken(PLAN)


def test_a_missing_card_and_a_lost_sign_in_say_what_to_do(fly) -> None:
    host = FlyHost()
    fly.refusals["POST", "/apps"] = (422, {"error": "add a payment method to your account"})
    with pytest.raises(HostError) as told:
        host.create(PLAN, boot_files(()), lambda _step: None)
    assert "Billing" in (told.value.hint or "")
    host._token = "expired"
    with pytest.raises(HostError) as told:
        host.state(PLAN)
    assert "flyctl auth login" in (told.value.hint or "")


def test_without_flyctl_it_says_how_to_get_it(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("FLYCTL_INSTALL", str(tmp_path))
    with pytest.raises(HostError) as told:
        FlyHost().ready()
    assert "https://fly.io/docs/flyctl/install/" in (told.value.hint or "")


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"name": "../other"}, "cannot call an app ../other"),
        ({"name": "Shop"}, "cannot call an app Shop"),
        ({"region": "mars"}, "no region mars"),
        ({"size": "shared-cpu-9x"}, "no size shared-cpu-9x"),
        ({"memory_mb": 1024}, "cannot have 1024 MB"),
        ({"memory_mb": 2100}, "cannot have 2100 MB"),
        ({"size": "performance-1x", "memory_mb": 16384}, "cannot have 16384 MB"),
    ],
)
def test_it_refuses_what_fly_would_refuse(change, said) -> None:
    from dataclasses import replace

    with pytest.raises(HostError, match=said):
        FlyHost().check(replace(PLAN, **change))


def test_the_defaults_are_fine_and_their_price_is_told() -> None:
    host = FlyHost()
    assert host.regions[0].name == PLAN.region and host.sizes[0].name == PLAN.size
    host.check(PLAN)
    said = " ".join(host.price(PLAN))
    assert "$0.028 for each hour" in said  # $0.0244 in Ashburn, times 1.135 for London.
    assert "Free plan" in said


# -- using it


def test_a_command_goes_through_flyctl_and_keeps_its_quotes(fly, host) -> None:
    argv = host.command(PLAN, "sh /phlo/run.sh abc=", terminal=False)
    assert argv[1:] == [
        *("ssh", "console", "--quiet", "--app", PLAN.name),
        *("--machine", fly.machine(PLAN.name)["id"], "--command", "sh /phlo/run.sh abc="),
    ]
    assert "--pty" in host.command(PLAN, "sh", terminal=True)
    host.command(PLAN, "sh", terminal=False)
    assert len(fly.calls) == 1


def test_it_wakes_a_machine_that_sleeps_and_leaves_one_that_does_not(fly, host) -> None:
    host.wake(PLAN)
    assert not any(path.endswith("/start") for _, path in fly.calls)
    sleep(fly)
    assert host.state(PLAN).state == "asleep"
    host.wake(PLAN)
    assert host.state(PLAN).state == "awake"


def test_the_state_tells_what_went_wrong(fly, host) -> None:
    fly.machine(PLAN.name)["restarts"] = 99
    sleep(fly, code=137, oom=True)
    assert "phlo host resize --memory-mb 4096" in (host.state(PLAN).problem or "")
    host.wake(PLAN)
    fly.machine(PLAN.name)["restarts"] = 99
    sleep(fly, code=1)
    assert f"flyctl logs --app {PLAN.name}" in (host.state(PLAN).problem or "")


def test_a_machine_nobody_can_wake_is_a_problem(fly, host) -> None:
    sleep(fly)
    machine = fly.machine(PLAN.name)
    machine["config"]["metadata"][WAKE_AT] = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    assert "should have been awake since" in (host.state(PLAN).problem or "")
    fly.apps[PLAN.name].machines.remove(fly.machine(PLAN.name, "waker"))
    assert "does not wake by itself" in (host.state(PLAN).problem or "")


def test_resize_grows_the_disk_and_keeps_the_rest(fly, host) -> None:
    from dataclasses import replace

    host.resize(replace(PLAN, memory_mb=4096, disk_gb=10), lambda _step: None)
    config = fly.machine(PLAN.name)["config"]
    assert config["guest"] == {"cpu_kind": "shared", "cpus": 8, "memory_mb": 4096}
    assert config["mounts"] and config["files"]
    assert fly.apps[PLAN.name].volumes[0]["size_gb"] == 10
    with pytest.raises(HostError, match="cannot make a disk smaller"):
        host.resize(PLAN, lambda _step: None)


def test_remove_leaves_nothing(fly, host) -> None:
    host.remove(PLAN, lambda _step: None)
    assert not fly.apps
    host.remove(PLAN, lambda _step: None)
    assert host.state(PLAN).state == "missing"


# -- waking


def test_before_it_sleeps_it_writes_down_when_to_wake_it(fly, host, monkeypatch) -> None:
    on_machine(fly, monkeypatch)
    wake_at = datetime.now(UTC) + timedelta(hours=20)
    host.before_sleep(PLAN, wake_at)
    sleep(fly)
    assert host.state(PLAN).wakes_at == wake_at
    assert len(fly.apps[PLAN.name].machines) == 2
    host.before_sleep(PLAN, None)
    assert host.state(PLAN).wakes_at is None


def test_a_load_that_is_near_gets_a_waker_of_its_own(fly, host, monkeypatch) -> None:
    on_machine(fly, monkeypatch)
    host.before_sleep(PLAN, datetime.now(UTC) + timedelta(minutes=20))
    once = fly.machine(PLAN.name, "waker-once")
    assert once["config"]["auto_destroy"] and "schedule" not in once["config"]
    # It is there still, and reads the new time by itself.
    host.before_sleep(PLAN, datetime.now(UTC) + timedelta(minutes=30))
    assert len(fly.apps[PLAN.name].machines) == 3


def test_when_fly_does_not_listen_the_machine_must_not_sleep(fly, host, monkeypatch) -> None:
    on_machine(fly, monkeypatch)
    fly.refusals["POST", f"/metadata/{WAKE_AT}"] = (500, {"error": "try later"})
    with pytest.raises(HostError, match="try later"):
        host.before_sleep(PLAN, NOW)
    monkeypatch.delenv(TOKEN_VARIABLE)
    with pytest.raises(HostError, match=TOKEN_VARIABLE):
        host.before_sleep(PLAN, NOW)


class Clock:
    """A time that only passes when the waker waits."""

    def __init__(self) -> None:
        self.now = NOW
        self.on_pause = lambda: None

    def __call__(self) -> datetime:
        return self.now

    def pause(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.on_pause()


def run_waker(fly: FlyStandIn, clock: Clock) -> bool:
    app = App(PLAN.name, TOKEN, base=fly.url)
    return waker.wake_when_due(app, now=clock, pause=clock.pause, say=lambda _line: None)


def due(fly: FlyStandIn, at: datetime | None) -> None:
    fly.machine(PLAN.name)["config"]["metadata"] = {WAKE_AT: at.isoformat()} if at else {}


def test_the_waker_starts_the_project_on_time(fly, host) -> None:
    sleep(fly)
    due(fly, NOW + timedelta(minutes=70))
    clock = Clock()
    assert run_waker(fly, clock)
    assert fly.machine(PLAN.name)["state"] == "started"
    assert clock.now == NOW + timedelta(minutes=70)


@pytest.mark.parametrize("at", [None, NOW + timedelta(hours=5)])
def test_the_waker_ends_when_nothing_is_due_soon(fly, host, at) -> None:
    sleep(fly)
    due(fly, at)
    clock = Clock()
    assert run_waker(fly, clock)
    assert fly.machine(PLAN.name)["state"] == "stopped" and clock.now == NOW


def test_the_waker_makes_up_for_a_time_that_passed(fly, host) -> None:
    sleep(fly)
    due(fly, NOW - timedelta(hours=3))
    assert run_waker(fly, Clock())
    assert fly.machine(PLAN.name)["state"] == "started"


def test_the_waker_follows_a_time_that_changes_while_it_waits(fly, host) -> None:
    """Someone woke the project, and it went to sleep again until another time."""
    due(fly, NOW + timedelta(minutes=30))
    clock = Clock()

    def change() -> None:
        if clock.now == NOW + timedelta(minutes=10):
            sleep(fly)
            due(fly, NOW + timedelta(minutes=45))

    clock.on_pause = change
    assert run_waker(fly, clock)
    assert clock.now == NOW + timedelta(minutes=45)


def test_the_waker_tries_again_and_gives_up_in_the_end(fly, host) -> None:
    sleep(fly)
    due(fly, NOW)
    fly.refusals["POST", "/start"] = (412, {"error": "insufficient memory on host"})
    clock = Clock()
    assert run_waker(fly, clock)
    assert clock.now == NOW + timedelta(minutes=1)
    with pytest.raises(FlyError):
        App(PLAN.name, "wrong", base=fly.url).project_machine()
    app = App(PLAN.name, "wrong", base=fly.url)
    assert not waker.wake_when_due(app, now=clock, pause=clock.pause, say=lambda _line: None)


@pytest.mark.parametrize("module", [api, waker])
def test_what_runs_on_the_small_machine_needs_only_python(module) -> None:
    """It has these two files and nothing else, so an import of phlo would break waking."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = {
        name.split(".")[0]
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else []
        )
    }
    assert names <= {*sys.stdlib_module_names, "phlo_core"}


def test_tokens_of_both_kinds() -> None:
    assert authorization("fm2_abc") == "FlyV1 fm2_abc"
    assert authorization("FlyV1 fm2_abc\n") == "FlyV1 fm2_abc"
    assert authorization("old") == "Bearer old"


def test_waiting_goes_on_for_as_many_minutes_as_it_may(fly, host) -> None:
    app = App(PLAN.name, TOKEN, base=fly.url)
    machine = fly.machine(PLAN.name)["id"]
    fly.refusals["GET", "/wait"] = (408, {"error": "deadline_exceeded"})
    app.wait(machine, "started", minutes=2)
    fly.refusals["GET", "/wait"] = (408, {"error": "deadline_exceeded"})
    with pytest.raises(FlyError, match="deadline_exceeded"):
        app.wait(machine, "started")
