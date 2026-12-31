"""What the commands, the worker and a launch's runner do, called in this process.

``test_cli.py`` runs them as processes of their own, with real kills and a real project folder.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest
from click.testing import CliRunner
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    RunSpec,
)
from phlo.cli import show
from phlo.deploy.hold import lift_hold, place_hold
from phlo.exceptions import PhloConfigError, PhloInfrastructureError, RetryableError

from phlo_dbos import calls, cli, code_deploy, engine, reporting, runner, sleep, worker
from phlo_dbos.adapter import DbosOrchestratorAdapter
from phlo_dbos.engine import launch_lock
from phlo_dbos.project import Project
from phlo_dbos.schedules import LOOKED_CURSOR
from phlo_dbos.settings import get_settings


@pytest.fixture
def here(shop, monkeypatch, tmp_path):
    """The commands work on the shop: its assets, its database and its locks."""
    monkeypatch.setenv("PHLO_DBOS_DATABASE_URL", shop.settings.database_url)
    monkeypatch.setattr("phlo_dbos.project.load_project", lambda: shop.project)
    monkeypatch.setattr(cli, "_refresh_contracts", lambda *_args, **_options: None)
    # What takes half a second shows its time, as anything does on a busy machine.
    monkeypatch.setattr(show._Row, "took", lambda _row: 0.0)
    monkeypatch.setattr(show.Work, "took", lambda _work: 0.0)
    get_settings.cache_clear()
    yield shop
    get_settings.cache_clear()


@pytest.fixture
def handlers():
    """Puts this process's signal handlers back."""
    numbers = [
        getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)
    ]
    before = {number: signal.getsignal(number) for number in numbers}
    yield
    for number, handler in before.items():
        signal.signal(number, handler)


def _phlo(command, *arguments: str):
    result = CliRunner().invoke(command, list(arguments))
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def _check(asset: str, passed: bool, blocking: bool = True) -> AssetCheckSpec:
    return AssetCheckSpec(
        name="positive",
        asset_key=asset,
        blocking=blocking,
        fn=lambda _runtime: CheckResult(
            check_name="positive", asset_key=asset, passed=passed, metadata={}
        ),
    )


# phlo run


def test_materialize_says_what_it_built(here, asset):
    here.add(
        asset("a", checks=(_check("a", True),)),
        asset("b", ("a",), checks=(_check("b", False, blocking=False),)),
    )
    result = _phlo(cli.run_assets, "a+", "--tag", "team=sales")
    assert result.exit_code == 0, result.output
    assert "  ✓ a              1 row, 1 check\n" in result.output
    assert "  ✓ b              1 row, 1 check, 1 failed, not blocking: positive\n" in result.output
    assert "✓ a+ loaded\n\n  Assets   2\n  Rows     2\n" in result.output
    assert "  Failed   positive of b\n" in result.output
    [launch] = {row["launch_id"] for row in here.store.latest_assets().values()}
    tags = here.store.launch(launch)["plan"]["tags"]
    assert (tags["team"], tags["phlo/trigger"]) == ("sales", "cli")


def test_materialize_shows_a_warning_of_a_check_that_ran_with_its_asset(here):
    def build(_runtime):
        yield CheckResult("odd", "a", passed=False, severity="warn", metadata={"error": "2 rows"})
        yield MaterializeResult(metadata={})

    check = AssetCheckSpec(name="odd", asset_key="a", blocking=False)
    here.add(
        AssetSpec(key="a", group=None, description=None, run=RunSpec(fn=build), checks=[check])
    )
    result = _phlo(cli.run_assets, "a")
    assert result.exit_code == 0, result.output
    assert "  Failed   odd of a: 2 rows\n" in result.output


def test_materialize_shows_a_failed_check_once(here, asset):
    here.add(asset("a", checks=(_check("a", False, blocking=False),)))
    result = _phlo(cli.run_assets, "a")
    assert result.exit_code == 0, result.output
    assert result.output.count("positive of a") == 1


def test_materialize_shows_retries_and_what_a_failure_stopped(here, asset):
    def flaky(runtime):
        if runtime.routing.attempt < 2:
            raise RetryableError("try me again")

    def broken(_runtime):
        raise ValueError("no good")

    here.add(
        asset("flaky", body=flaky, max_retries=1, retry_delay_seconds=0),
        asset("broken", body=broken),
        asset("after", ("broken",)),
    )
    result = _phlo(cli.run_assets, "--select", "flaky,broken+")
    assert result.exit_code == 1
    assert "  ✓ flaky          1 row\n" in result.output
    assert "  · after          skipped, an asset upstream of it failed" in result.output
    assert "✗ flaky,broken+ failed\n\n  Cause   broken: ValueError: no good" in result.output
    assert "  phlo logs --run " in result.output


def test_a_json_answer_holds_only_the_answer(here, asset):
    here.add(asset("a", body=lambda _runtime: print("noise from the asset")))
    result = _phlo(cli.run_assets, "a", "--json")
    [run] = json.loads(result.stdout)["data"]["runs"]
    assert (run["state"], run["assets"][0]["asset"]) == ("success", "a")


def test_a_dry_run_names_each_partition_and_starts_nothing(here, asset):
    here.add(asset("daily", partitions=PartitionSpec(kind="daily")))
    days = "2026-01-01,2026-01-02"
    result = _phlo(cli.run_assets, "daily", "--partition", days, "--dry-run")
    assert "2026-01-01  daily\n2026-01-02  daily\n" in result.output
    result = _phlo(cli.run_assets, "daily", "--partition", days, "--dry-run", "--json")
    assert [run["partition"] for run in json.loads(result.stdout)["data"]["runs"]] == days.split(
        ","
    )
    assert here.store.latest_assets() == {}


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ((), "Provide ASSET_NAME"),
        (("nothing",), "nothing"),
        (("a", "--tag", "team"), "expected KEY=VALUE"),
        (("a", "--resume"), "pass it alone"),
    ],
)
def test_materialize_refuses_what_it_cannot_do(here, asset, arguments, message):
    here.add(asset("a"))
    result = _phlo(cli.run_assets, *arguments)
    assert result.exit_code == 2 and message in result.output
    assert here.store.unfinished() == []


def test_an_interrupted_launch_is_mentioned_and_carried_on_with(here, asset):
    here.add(asset("a"), asset("b"))
    assert "Nothing to go on with" in _phlo(cli.run_assets, "--resume").output
    launch = here.plan("a")
    here.store.start_launch(launch, host="here", pid=1)

    assert "1 earlier launch stopped half way" in _phlo(cli.run_assets, "b").output
    planned = _phlo(cli.run_assets, "--resume", "--dry-run", "--json")
    assert json.loads(planned.stdout)["data"]["launches"] == [launch]
    assert "This would go on with 1 launch" in _phlo(cli.run_assets, "--resume", "--dry-run").output

    result = _phlo(cli.run_assets, "--resume")
    assert result.exit_code == 0 and "1 interrupted launch loaded" in result.output
    assert here.store.launch(launch)["state"] == "success"


def test_a_launch_that_the_worker_has_yet_to_start_is_not_interrupted(here, asset):
    here.add(asset("a"))
    here.plan("a")
    assert here.locks.acquire(worker.WORKER_LOCK)
    assert "Nothing to go on with" in _phlo(cli.run_assets, "--resume").output


def test_a_resumed_launch_that_fails_says_so(here, asset):
    def broken(_runtime):
        raise ValueError("still no good")

    here.add(asset("a", body=broken))
    here.plan("a")
    result = _phlo(cli.run_assets, "--resume", "--json")
    assert result.exit_code == 1
    assert "still no good" in str(json.loads(result.stdout)["errors"])


# phlo status


def test_status_tells_running_from_interrupted(here, asset):
    here.add(asset("done"), asset("running"), asset("gone"), asset("never"))
    here.run(here.plan("done"))
    running, gone = here.plan("running"), here.plan("gone")
    here.store.start_launch(gone, host="here", pid=1)
    [run] = here.store.runs_of(gone)
    here.store.update_assets(run["run_id"], ["gone"], state="running", moment="started_at")
    for lock in (launch_lock(running), worker.WORKER_LOCK):
        assert here.locks.acquire(lock)

    data = json.loads(_phlo(cli.status, "--json").stdout)["data"]
    states = {row["asset"]: row["state"] for row in data["assets"]}
    assert (states["done"], states["gone"], states["never"]) == ("success", "interrupted", None)
    assert (data["running"], data["interrupted"]) == ([running], [gone])
    assert data["worker_running"] is True

    text = _phlo(cli.status).output
    assert "never run" in text and "  Worker        running" in text
    assert "  Running       1 launch" in text and "  Interrupted   1 launch" in text
    here.locks.release(worker.WORKER_LOCK)
    assert "  Worker        not running" in _phlo(cli.status).output


def test_only_the_runs_that_nobody_works_on_are_called_interrupted(here, asset):
    from phlo_dbos.interrupted import interrupted_runs

    here.add(asset("done"), asset("running"), asset("gone"))
    here.run(here.plan("done"))
    running, gone = here.plan("running"), here.plan("gone")
    for launch in (running, gone):
        here.store.start_launch(launch, host="here", pid=1)
    assert here.locks.acquire(launch_lock(running))
    [run] = here.store.runs_of(gone)
    assert interrupted_runs() == {run["run_id"]: "phlo run --resume"}


def test_a_project_without_a_run_database_gets_none(tmp_path, monkeypatch):
    from phlo_dbos.interrupted import interrupted_runs

    database = tmp_path / "runs.sqlite"
    monkeypatch.setenv("PHLO_DBOS_DATABASE_URL", f"sqlite:///{database}")
    get_settings.cache_clear()
    assert interrupted_runs() == {} and not database.exists()
    get_settings.cache_clear()


# A launch the worker starts


def test_the_runner_runs_its_launch_once(here, asset, capsys):
    here.add(asset("a"))
    launch = here.plan("a")
    assert runner.main([launch]) == 0
    assert here.store.launch(launch)["state"] == "success"
    assert here.store.launch(launch)["starts"] == 1
    assert "[materialize]   a: done (1 row)" in capsys.readouterr().out
    # Started a second time, it finds nothing left to do.
    assert runner.main([launch]) == 0
    assert "already ended" in capsys.readouterr().err


def test_the_runner_leaves_a_launch_somebody_else_has(here, asset, monkeypatch):
    monkeypatch.setattr(engine, "CLAIM_WAIT_SECONDS", 0.05)
    here.add(asset("a"))
    launch = here.plan("a")
    assert here.locks.acquire(launch_lock(launch))
    assert runner.main([launch]) == 0
    assert here.store.launch(launch)["starts"] == 0


def test_pipelines_that_do_not_load_end_the_launch(here, asset, monkeypatch):
    here.add(asset("a"))
    launch = here.plan("a")

    def broken():
        raise SyntaxError("half a file")

    monkeypatch.setattr("phlo_dbos.project.load_project", broken)
    reported = []
    monkeypatch.setattr(reporting, "run_ended", lambda run: reported.append(run["state"]))
    assert runner.main([launch]) == 1
    ended = here.store.launch(launch)
    assert ended["state"] == "failed" and "half a file" in ended["error"]
    assert reported == ["failed"]


def test_without_a_database_the_runner_leaves_the_launch_for_later(here, monkeypatch):
    def away(*_args):
        raise PhloInfrastructureError(message="The run database did not answer")

    monkeypatch.setattr(engine, "open_store", away)
    assert runner.main(["any"]) == engine.EXIT_INTERRUPTED


# Stopping a launch


@pytest.fixture
def signalled(shop, asset, handlers, leaving):
    """Runs a launch whose asset receives a signal, up to where the process would end."""
    left, interrupted = threading.Event(), threading.Event()

    def run(number: int) -> tuple[str, int]:
        def body(runtime):
            if runtime.routing.attempt == 1 and not left.is_set():
                os.kill(os.getpid(), number)
                deadline = time.monotonic() + 30
                try:
                    while not left.wait(0.01) and time.monotonic() < deadline:
                        pass
                except calls.Interrupted:
                    interrupted.set()
                    raise

        shop.add(asset("a", body=body))
        launch = shop.plan("a")
        with pytest.raises(leaving) as ended:
            shop.run(launch)
        left.set()
        assert interrupted.is_set(), "the asset ran on, so the launch waited for it"
        return launch, ended.value.args[0]

    return run


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_ctrl_c_cancels_the_launch(shop, signalled):
    launch, code = signalled(signal.SIGINT)
    assert code == engine.EXIT_CANCELLED
    assert shop.store.launch(launch)["state"] == "cancelled"
    assert shop.states(launch) == {"a": "cancelled"}
    assert shop.events[-1]["event"] == "stopped" and shop.events[-1]["cancelled"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_a_stop_leaves_the_launch_to_be_resumed(shop, signalled):
    launch, code = signalled(signal.SIGTERM)
    assert code == engine.EXIT_INTERRUPTED
    stopped = shop.store.launch(launch)
    assert (stopped["finished_at"], stopped["starts"], stopped["stops"]) == (None, 1, 1)
    assert shop.run(launch) == "success"
    assert "resumed" in [event["event"] for event in shop.events]


def test_stopping_a_call_that_cannot_be_interrupted_waits_only_the_grace_period(monkeypatch):
    monkeypatch.setattr(calls, "GRACE_SECONDS", 0.05)
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    group = calls.Calls()
    monkeypatch.setattr(group, "park", lambda: (_ for _ in ()).throw(SystemExit))

    def stuck() -> None:
        entered.set()
        try:
            release.wait(30)
        finally:
            finished.set()

    def run_stuck() -> None:
        with contextlib.suppress(SystemExit):
            group.run(stuck, name="stuck")

    caller = threading.Thread(target=run_stuck, daemon=True)
    caller.start()
    try:
        assert entered.wait(5)
        began = time.monotonic()
        group.stop()
        elapsed = time.monotonic() - began
        assert 0.04 <= elapsed < 2.0
        assert not finished.is_set()
    finally:
        release.set()
        caller.join(5)
    assert finished.is_set()
    assert not caller.is_alive()


@pytest.mark.parametrize("signalled", [True, False])
def test_a_failed_call_waits_until_the_main_thread_has_looked_for_signals(monkeypatch, signalled):
    """The handler runs in the main thread, which may get its turn only after the failure."""
    signals: list[int] = []
    group = calls.Calls(signals)
    monkeypatch.setattr(group, "park", lambda: None)
    previous = signal.signal(signal.SIGINT, lambda number, _frame: signals.append(number))
    ended, failing, failures = threading.Event(), threading.Event(), []
    looks: list[bool] = []

    def tool_dies() -> None:
        if signalled:
            signal.raise_signal(signal.SIGINT)
        failing.set()
        raise ValueError("no answer")

    def call() -> None:
        try:
            group.run(lambda: calls.stoppable(tool_dies), name="tool")
        except Exception as error:
            failures.append(error)
        group.end(ended)

    try:
        # A call can fail before the main thread starts to watch.
        group.will_watch()
        threading.Thread(target=call, daemon=True).start()
        failing.wait(5)
        group.watch(ended, lambda: looks.append(ended.is_set()), every=5)
    finally:
        signal.signal(signal.SIGINT, previous)
    # A launch that is over is not looked at again: a late signal can't cancel it.
    assert True not in looks
    assert [type(error) for error in failures] == [calls.LaunchStopped if signalled else ValueError]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_a_stop_while_the_project_loads_is_counted_as_one(shop, asset, handlers, leaving):
    shop.add(asset("a"))
    launch = shop.plan("a")
    with pytest.raises(leaving), engine.stopping_at_once(shop.store, launch):
        signal.raise_signal(signal.SIGTERM)
    assert shop.store.launch(launch)["stops"] == 1
    with pytest.raises(leaving) as lost:
        engine.database_lost()
    assert lost.value.args == (engine.EXIT_INTERRUPTED,)


def test_ctrl_c_counts_when_a_tool_swallows_it_while_the_project_loads(
    here, asset, handlers, monkeypatch
):
    here.add(asset("a"))

    def load():
        with contextlib.suppress(BaseException):  # As dbt's runner does.
            signal.raise_signal(signal.SIGINT)
        return here.project

    monkeypatch.setattr("phlo_dbos.project.load_project", load)
    result = CliRunner().invoke(cli.run_assets, ["a"])
    assert result.exit_code != 0 and "started" not in result.output
    assert here.store.latest_assets() == {}


# phlo worker


@pytest.fixture
def working(here, handlers, monkeypatch):
    """The worker's main, telling ``on`` each line it says."""
    monkeypatch.setattr(worker, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(worker, "_AGAIN_SECONDS", 0.01)

    def run(on) -> tuple[int, list[str]]:
        lines: list[str] = []

        def say(line: str) -> None:
            lines.append(line)
            on(line)

        monkeypatch.setattr(worker, "_say", say)
        return worker.main(), lines

    return run


def _stop_when(text: str):
    def on(line: str) -> None:
        if text in line:
            signal.raise_signal(signal.SIGTERM)

    return on


def test_the_worker_starts_what_waits_until_it_is_stopped(here, asset, working, monkeypatch):
    here.add(asset("hourly", cron="0 * * * *"))
    launch = here.plan("hourly")
    spawned = []

    def spawn(_launcher, found) -> None:
        spawned.append(found["launch_id"])
        signal.raise_signal(signal.SIGTERM)

    monkeypatch.setattr(worker.Launcher, "_spawn", spawn)
    code, lines = working(lambda _line: None)
    assert (code, spawned) == (0, [launch])
    assert lines[0] == "Worker ready" and lines[-1] == "Stopping"


def test_the_worker_ends_to_be_started_again_when_the_pipelines_change(here, working, tmp_path):
    def on(line: str) -> None:
        if line.startswith("Worker ready"):
            (tmp_path / "domains").mkdir()
            (tmp_path / "domains" / "new.py").write_text("", encoding="utf-8")

    code, lines = working(on)
    assert code == worker.EXIT_RELOAD
    assert lines == [
        "Worker ready; this project has no schedules or watches",
        "Pipelines changed, loading them again",
    ]


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ("phlo_dbos.project.load_project", "The pipelines could not be loaded"),
        ("phlo_dbos.project.load_environment", "The project's settings could not be read"),
    ],
)
def test_a_project_that_does_not_load_is_tried_again_once_it_changes(
    here, working, tmp_path, monkeypatch, target, message
):
    def broken():
        raise PhloConfigError(message="not like this")

    monkeypatch.setattr(target, broken)
    code, [said] = working(_stop_when(message))
    assert code == 0 and "not like this" in said
    code, lines = working(lambda _line: (tmp_path / "phlo.toml").touch())
    assert code == worker.EXIT_RELOAD and len(lines) == 2


def test_the_worker_starts_nothing_during_a_deploy_and_then_loads_again(
    here, asset, working, tmp_path, monkeypatch
):
    here.add(asset("hourly", cron="0 * * * *"))
    asked = []

    def spawn(_launcher, found) -> None:
        raise AssertionError(f"started {found} during a deploy")

    def on(line: str) -> None:
        if line == "Worker ready":
            hold = place_hold(tmp_path, "v2")
            here.plan("hourly")

            def deploy() -> None:
                while here.store.cursor(worker.HELD_CURSOR) != hold.id:
                    time.sleep(0.01)
                asked.append(code_deploy._running(hold.id))
                lift_hold(tmp_path)

            threading.Thread(target=deploy).start()

    monkeypatch.setattr(worker.Launcher, "_spawn", spawn)
    code, lines = working(on)
    assert code == worker.EXIT_RELOAD and asked == [{"running": []}]
    assert lines == [
        "Worker ready",
        "v2 is being put live: running jobs finish, new ones wait",
        "Jobs may start again, loading the pipelines",
    ]


def test_a_worker_that_starts_during_a_deploy_waits_for_it(here, working, tmp_path):
    place_hold(tmp_path, "v2")

    def on(line: str) -> None:
        if "waiting until" in line:
            lift_hold(tmp_path)
        else:
            signal.raise_signal(signal.SIGTERM)

    code, lines = working(on)
    assert code == 0 and lines[0] == "No job may start now; waiting until they may"


def test_a_deploy_waits_for_the_worker_and_for_each_launch_with_a_runner(here, asset, tmp_path):
    here.add(asset("orders"))
    launch = here.plan("orders")
    hold = place_hold(tmp_path, "v2")
    assert code_deploy._running(hold.id) == {"running": []}  # Waiting, and nobody starts it.
    for lock, named in (
        (engine.launch_lock(launch), "orders (materialize)"),
        (worker.WORKER_LOCK, "the worker, which has not stopped starting runs yet"),
    ):
        assert here.locks.acquire(lock)
        assert code_deploy._running(hold.id) == {"running": [named]}
        here.locks.release(lock)


def test_a_machine_may_sleep_once_a_worker_looked_and_no_run_is_left(
    here, asset, working, monkeypatch
):
    """The keeper of a hosted project asks this before it lets the machine sleep."""
    monkeypatch.setattr(worker.Launcher, "_spawn", lambda _launcher, _found: None)
    here.add(asset("hourly", cron="0 * * * *"))
    woke = time.time()
    assert "not started yet" in sleep._activity(woke)["starting"][0]

    def on(line: str) -> None:
        if line == "Worker ready":
            threading.Thread(target=look).start()

    found = []

    def look() -> None:
        while (store := engine.open_store()).cursor(LOOKED_CURSOR) is None:
            store.close()
            time.sleep(0.05)  # reason: the worker beside this thread tells nobody
        store.close()
        found.append(sleep._times())
        signal.raise_signal(signal.SIGTERM)

    code, _lines = working(on)
    assert code == 0
    assert found[0]["times"] == [["0 * * * *", "UTC"]] and found[0]["watches"] == []

    # One that a person stopped waits for that person, and one of a schedule for the worker.
    launch = here.plan("hourly")
    assert here.locks.acquire(worker.WORKER_LOCK)
    assert sleep._activity(woke) == {"runs": [], "starting": []}
    [stopped] = here.store.unfinished()
    runs = [{**run, "run_id": "of-the-schedule"} for run in stopped["plan"]["runs"]]
    here.store.add_launch("due", {**stopped["plan"], "runs": runs}, origin="schedule")
    assert sleep._activity(woke) == {"runs": ["hourly (materialize)"], "starting": []}
    here.store.finish_launch("due", "success")
    assert here.locks.acquire(engine.launch_lock(launch))
    assert sleep._activity(woke)["runs"] == ["hourly (materialize)"]
    # A worker of the next time awake has not looked yet.
    assert "not looked at every schedule" in sleep._activity(time.time() + 60)["starting"][0]


def test_a_project_has_one_worker(here, working, monkeypatch, capsys):
    monkeypatch.setattr("phlo_dbos.locks.acquire_within", lambda *_args: False)
    assert working(lambda _line: None) == (1, [])
    assert "already running" in capsys.readouterr().err


@pytest.mark.parametrize("comes_back", [True, False])
def test_the_worker_waits_for_a_database_that_is_away(here, working, monkeypatch, comes_back):
    answers = iter([False, False, comes_back])
    really_open = engine.open_store

    def open_store(settings=None):
        if next(answers, comes_back):
            return really_open(settings)
        raise PhloInfrastructureError(message="The run database did not answer")

    monkeypatch.setattr(engine, "open_store", open_store)
    code, lines = working(_stop_when("Worker ready" if comes_back else "Trying again"))
    assert code == 0
    assert sum("Trying again" in line for line in lines) == 1
    assert ("The run database is back" in lines) is comes_back


def test_a_tick_the_database_does_not_answer_is_tried_again(here, working, monkeypatch):
    from sqlalchemy.exc import OperationalError

    def tick(_launcher) -> None:
        raise OperationalError("SELECT 1", {}, Exception("gone"))

    monkeypatch.setattr(worker.Launcher, "tick", tick)
    code, lines = working(_stop_when("did not answer, trying again: gone"))
    assert code == 0 and lines[-1] == "Stopping"


class _Child:
    """A worker process that ends with the next of ``codes``."""

    codes: list[int] = []
    started = 0
    terminated = 0
    on_wait = staticmethod(lambda: None)

    def __init__(self, *_args, **_options) -> None:
        type(self).started += 1

    def poll(self) -> None:
        return None

    def terminate(self) -> None:
        type(self).terminated += 1

    def wait(self) -> int:
        self.on_wait()
        return self.codes.pop(0)


@pytest.fixture
def child(monkeypatch, handlers):
    monkeypatch.setattr(worker, "_AGAIN_SECONDS", 0.0)
    monkeypatch.setattr(_Child, "started", 0)
    monkeypatch.setattr(_Child, "terminated", 0)
    monkeypatch.setattr(worker.subprocess, "Popen", _Child)
    return _Child


def test_the_worker_is_started_again_after_a_change_or_a_kill(child, monkeypatch, capsys):
    monkeypatch.setattr(child, "codes", [worker.EXIT_RELOAD, -9, 3])
    assert worker.supervise() == 3
    assert child.started == 3
    assert "The worker was killed (signal 9)" in capsys.readouterr().out


def test_stopping_the_worker_stops_its_process(child, monkeypatch):
    monkeypatch.setattr(child, "codes", [0])
    monkeypatch.setattr(child, "on_wait", lambda _self: signal.raise_signal(signal.SIGTERM))
    result = CliRunner().invoke(cli.worker, [])
    assert result.exit_code == 0
    assert (child.started, child.terminated) == (1, 1)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without asking it")
def test_a_stopping_worker_stops_its_launches_but_not_a_terminals(here, asset, monkeypatch):
    import socket

    here.add(asset("a"))
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    processes = [subprocess.Popen(sleeper) for _ in range(3)]
    own, earlier, terminal = processes
    try:
        launcher = worker.Launcher(here.store, here.locks, limit=2)
        launcher._children["own"] = own
        for process, origin in ((earlier, "schedule"), (terminal, "cli")):
            launch = here.plan("a")
            plan = here.store.launch(launch)["plan"]
            other = f"{launch}-{origin}"
            here.store.fail_launch(launch, "not this one")
            here.store.add_launch(other, {**plan, "runs": []}, origin=origin)
            here.store.start_launch(other, host=socket.gethostname(), pid=process.pid)
            assert here.locks.acquire(launch_lock(other))
        launcher.stop()
        assert own.wait(10) == earlier.wait(10) == -signal.SIGTERM
        assert terminal.poll() is None
    finally:
        for process in processes:
            process.kill()
            process.wait()


def test_a_launch_that_ignores_the_stop_is_killed(here, monkeypatch):
    class Deaf:
        killed = False

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout):
            raise subprocess.TimeoutExpired("runner", timeout)

        def kill(self):
            self.killed = True

    monkeypatch.setattr(worker, "_STOP_WAIT_SECONDS", 0.0)
    launcher = worker.Launcher(here.store, here.locks, limit=1)
    launcher._children["deaf"] = deaf = Deaf()
    launcher.stop()
    assert deaf.killed


def test_a_launch_gets_a_process_of_its_own(here, asset, monkeypatch, capsys):
    commands = []

    class Process:
        def __init__(self, command, **_options) -> None:
            commands.append(command)

        def poll(self):
            return 0

    monkeypatch.setattr(worker.subprocess, "Popen", Process)
    here.add(asset("a"))
    launch = here.plan("a")
    here.store.start_launch(launch, host="here", pid=1)
    launcher = worker.Launcher(here.store, here.locks, limit=1)
    launcher.tick()
    launcher.tick()  # The first one ended at once, so it is carried on with again.
    assert commands == [[sys.executable, "-m", "phlo_dbos.runner", launch]] * 2
    assert "carrying on after an interruption" in capsys.readouterr().out


# The orchestrator


def test_the_adapter_runs_where_phlo_runs(here, asset):
    adapter = DbosOrchestratorAdapter()
    assert adapter.metadata.name == "dbos"
    assert adapter.exec_service_name() is None
    adapter.load_user_pipelines()
    built = adapter.build_definitions(assets=[asset("a")], checks=[], resources=[])
    assert isinstance(built, Project) and list(built.assets) == ["a"]


def test_waiting_for_a_lock_ends(shop):
    from phlo_dbos.locks import FileLocks, acquire_within

    other = FileLocks(shop.locks._folder)
    assert acquire_within(other, "one", 1)
    began = time.monotonic()
    assert not acquire_within(shop.locks, "one", 0.1)
    assert time.monotonic() - began < 5
    other.close()
    assert acquire_within(shop.locks, "one", 1)


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        (["a", "--select", "b"], "Give ASSET_NAME or --select, not both"),
        (["a", "--timeout", "60"], "--timeout applies to --wait"),
    ],
)
def test_materialize_refuses_options_that_do_not_go_together(here, asset, arguments, reason):
    here.add(asset("a"), asset("b"))
    result = _phlo(cli.run_assets, *arguments)
    assert result.exit_code == 2
    assert reason in result.output
    assert here.store.latest_assets() == {}


def _bound(project: Project) -> Project:
    """The project as it is loaded now, with what the files say about its assets."""
    from phlo.orchestrators.turned_off import bind_turned_off

    return Project.from_specs(bind_turned_off(list(project.assets.values())), [], [])


def test_what_is_turned_off_is_left_out_and_refused_by_name(here, asset, turn_off):
    here.add(asset("orders"), asset("sales", ("orders",)), asset("report", ("sales",)))
    turn_off("sales")
    here.project = _bound(here.project)
    said = "Left out, because turned off: sales"
    result = _phlo(cli.run_assets, "--select", "orders+", "--dry-run")
    assert said in result.stderr
    result = _phlo(cli.run_assets, "--select", "orders+", "--dry-run", "--json")
    assert json.loads(result.stdout)["warnings"] == [said]
    result = _phlo(cli.run_assets, "--select", "orders+", "--json")
    assert json.loads(result.stdout)["warnings"] == [said]
    assert set(here.store.latest_assets()) == {"orders", "report"}

    refused = _phlo(cli.run_assets, "sales")
    assert refused.exit_code == 2
    assert "sales is turned off, so nothing runs it" in refused.output
    assert "phlo assets on sales" in refused.output

    rows = json.loads(_phlo(cli.status, "--json").stdout)["data"]["assets"]
    assert {row["asset"]: row["freshness"] for row in rows}["sales"] == "turned_off"
