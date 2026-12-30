"""``phlo worker``: the one long-running process a project on DBOS needs, for its schedules.

``supervise`` is what the command runs. It keeps one child process, which holds
the project's imported pipelines, starts what is due and gives every launch a
process of its own (:mod:`phlo_dbos.runner`). When a pipeline file changes the
child ends and a new one imports the project again; launches that are running
are separate processes and carry on.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Any

import click
from phlo.config.source_files import project_files
from phlo.deploy.hold import Hold, current_hold
from phlo.logging import get_logger
from phlo.orchestrators.pipelines import domains_folder
from sqlalchemy.exc import OperationalError

from phlo_dbos import wap

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

# The hold the worker last saw and stopped starting runs for.
HELD_CURSOR = "held_for"

WORKER_LOCK = "worker"
TICK_SECONDS = 1.0
EXIT_RELOAD = 75
# A terminal's launch, interrupted longer ago than this, waits for `phlo run --resume`.
RESUME_WITHIN_SECONDS = 24 * 3600.0
# A launch whose process died this often is broken, not unlucky.
MAX_STARTS = 5
_STOP_WAIT_SECONDS = 20.0
_AGAIN_SECONDS = 5.0


def _say(line: str) -> None:
    click.echo(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}")


def _warn(line: str) -> None:
    """Say it as a warning, which the project's log pages list as a problem."""
    _say(f"WARNING {line}")


def supervise() -> int:
    """Run the worker, starting it again whenever it asks to be reloaded."""
    stopping = threading.Event()
    child: subprocess.Popen[bytes] | None = None

    def stop(_number: int, _frame: Any) -> None:
        stopping.set()
        if child is not None and child.poll() is None:
            child.terminate()

    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    while True:
        child = subprocess.Popen(
            [sys.executable, "-m", "phlo_dbos.worker", str(os.getpid())],
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
            # Ctrl-C reaches this process only, which then stops the child.
            start_new_session=True,
        )
        if stopping.is_set():
            child.terminate()
        code = child.wait()
        if stopping.is_set():
            return 0
        if code == EXIT_RELOAD:
            continue
        if code >= 0:
            return code
        _warn(f"The worker was killed (signal {-code}), starting it again")
        stopping.wait(_AGAIN_SECONDS)
        if stopping.is_set():
            return 0


class Launcher:
    """Gives unfinished launches a process, a few at a time."""

    def __init__(self, store: Any, locks: Any, limit: int) -> None:
        self._store = store
        self._locks = locks
        self._limit = limit
        self._children: dict[str, subprocess.Popen[bytes]] = {}

    def tick(self) -> None:
        """Start waiting launches, and carry on with those whose process is gone."""
        from phlo_dbos.engine import launch_lock
        from phlo_dbos.locks import is_free

        for launch_id, child in list(self._children.items()):
            if child.poll() is not None:
                del self._children[launch_id]
        unfinished = self._store.unfinished()
        idle = [
            launch
            for launch in unfinished
            if launch["launch_id"] not in self._children
            and is_free(self._locks, launch_lock(launch["launch_id"]))
        ]
        idle_ids = {launch["launch_id"] for launch in idle}
        # Launches run from a terminal are their person's, and do not count.
        busy = sum(
            1
            for launch in unfinished
            if launch["launch_id"] in self._children
            or (launch["launch_id"] not in idle_ids and launch["origin"] != "cli")
        )
        line = wap.Line(unfinished) if idle and wap.enabled() else None
        for launch in idle:
            if launch["cancel_requested"]:
                self._cancel(launch)
            elif launch["starts"] - launch["stops"] >= MAX_STARTS:
                self._give_up(launch)
            elif (
                (
                    # A schedule or watch waits for its last launch however old it
                    # is, so only a forgotten one from a terminal is left alone.
                    launch["origin"] == "cli"
                    and launch["created_at"] < time.time() - RESUME_WITHIN_SECONDS
                )
                or line is not None
                and line.must_wait(launch)
            ):
                continue
            elif busy < self._limit:
                busy += 1
                self._spawn(launch)

    def idle(self) -> bool:
        """Whether every launch this worker started has ended."""
        return all(child.poll() is not None for child in self._children.values())

    def _spawn(self, launch: dict[str, Any]) -> None:
        if launch["starts"]:
            _say(f"{launch['plan']['job']}: carrying on after an interruption")
        self._children[launch["launch_id"]] = subprocess.Popen(
            [sys.executable, "-m", "phlo_dbos.runner", launch["launch_id"]],
            start_new_session=True,
        )

    def _cancel(self, launch: dict[str, Any]) -> None:
        from phlo_dbos import engine

        # A LaunchBusy means a runner has it, which then cancels it itself.
        with (
            suppress(engine.LaunchBusy),
            engine.claimed(self._locks, launch["launch_id"]),
        ):
            engine.end_cancelled(self._store, launch["launch_id"], launch["cancel_requested"])
            _say(f"{launch['plan']['job']}: cancelled before it ran on")

    def _give_up(self, launch: dict[str, Any]) -> None:
        from phlo_dbos import reporting

        deaths = launch["starts"] - launch["stops"]
        message = f"its process died {deaths} times without finishing"
        _warn(f"{launch['plan']['job']}: given up, {message}")
        reporting.launch_given_up(self._store, launch["launch_id"], message)

    def stop(self) -> None:
        """Stop this machine's launches that a worker started; they resume with the next."""
        import socket

        from phlo_dbos.engine import launch_lock
        from phlo_dbos.locks import is_free

        for child in self._children.values():
            if child.poll() is None:
                child.terminate()
        # Those an earlier child of the supervisor started are not our children.
        for launch in self._store.unfinished():
            if (
                launch["launch_id"] not in self._children
                and launch["origin"] != "cli"
                and launch["host"] == socket.gethostname()
                and launch["pid"]
                and not is_free(self._locks, launch_lock(launch["launch_id"]))
            ):
                try:
                    os.kill(launch["pid"], signal.SIGTERM)
                except OSError as exc:
                    logger.warning("dbos_runner_not_stopped", pid=launch["pid"], error=str(exc))
        deadline = time.monotonic() + _STOP_WAIT_SECONDS
        for child in self._children.values():
            try:
                child.wait(max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()


def _database_lost() -> None:
    """Without its lock this worker is no longer the only one: begin again."""
    _warn("Lost the run database, starting again")
    sys.stdout.flush()
    os._exit(EXIT_RELOAD)


def _wait_for_release(root: Path, stopping: threading.Event) -> None:
    """Return once no deploy holds the project's runs, or when told to stop."""
    while current_hold(root) is not None and not stopping.wait(TICK_SECONDS):
        continue


def _wait_for_change(
    root: Path,
    pipelines: Path | None,
    files: dict[str, Any],
    stopping: threading.Event,
    store: Any = None,
) -> int:
    """Wait for another version of the project, a deployed one included."""
    held = False
    while not stopping.wait(TICK_SECONDS):
        hold = current_hold(root)
        if hold is not None:
            if store is not None and not held:
                store.set_cursor(HELD_CURSOR, hold.id)
            held = True
        elif held or project_files(root, pipelines) != files:
            _say("Pipelines changed, loading them again")
            return EXIT_RELOAD
    return 0


def _open_store(settings: Any, stopping: threading.Event) -> Any:
    """The run database, waited for while it does not answer; None when told to stop."""
    from phlo.exceptions import PhloInfrastructureError

    from phlo_dbos import engine

    told = False
    while True:
        try:
            store = engine.open_store(settings)
        except PhloInfrastructureError as exc:
            if not told:
                told = True
                _say(f"Trying again every {_AGAIN_SECONDS:g} seconds:\n{exc}")
            if stopping.wait(_AGAIN_SECONDS):
                return None
            continue
        if told:
            _say("The run database is back")
        return store


def _stop_without(supervisor: int, stopping: threading.Event) -> None:
    """Stop once the command that started this worker is gone, whatever it waits for by then.

    Killed outright, the command stops nothing. Left behind, this process would
    keep the next worker out, and nothing would show that it runs.
    """

    def watch() -> None:
        while os.getppid() == supervisor:
            if stopping.wait(TICK_SECONDS):
                return
        _say("The command that started this worker is gone")
        stopping.set()

    threading.Thread(target=watch, name="phlo-worker-supervisor", daemon=True).start()


def main(supervisor: int | None = None) -> int:
    """One version of the project: load it, then tick until it changes or we are stopped."""
    from phlo.config.env import resolve_project_root

    from phlo_dbos import engine
    from phlo_dbos.description import publish
    from phlo_dbos.locks import acquire_within
    from phlo_dbos.project import load_environment, load_project
    from phlo_dbos.schedules import Schedules
    from phlo_dbos.settings import get_settings

    stopping = threading.Event()
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda _number, _frame: stopping.set())
    if supervisor is not None:
        _stop_without(supervisor, stopping)
    root = resolve_project_root(None)
    if current_hold(root) is not None:
        # The code in the folder is changing: a version loaded now could be half of each.
        _say("No job may start now; waiting until they may")
        _wait_for_release(root, stopping)
        if stopping.is_set():
            return 0
    pipelines: Path | None = None
    read_at = time.time()
    files = project_files(root)
    try:
        load_environment()  # It can say where the run database is, and the pipelines.
        pipelines = domains_folder(root)
        read_at = time.time()
        files = project_files(root, pipelines)
        settings = get_settings()
    except Exception as exc:  # noqa: BLE001  # reason: shown, and tried again once a file changes
        _warn(f"The project's settings could not be read; nothing runs until they change:\n{exc}")
        return _wait_for_change(root, pipelines, files, stopping)
    store = _open_store(settings, stopping)
    if store is None:
        return 0
    locks = engine.open_locks(store, on_lost=_database_lost)
    if not acquire_within(locks, WORKER_LOCK, 5.0):
        click.echo("A worker is already running for this project.", err=True)
        return 1
    launcher = Launcher(store, locks, settings.phlo_dbos_max_launches)
    try:
        try:
            project = load_project()
            schedules = Schedules(project, store, locks, _say)
            publish(project, schedules, store, read_at=read_at)
        except Exception as exc:  # noqa: BLE001  # reason: shown, and tried again once a file changes
            _warn(f"The pipelines could not be loaded; nothing runs until they change:\n{exc}")
            code = _wait_for_change(root, pipelines, files, stopping, store)
            if code == 0:
                launcher.stop()
            return code
        lines = schedules.describe()
        _say("Worker ready" + ("" if lines else "; this project has no schedules or watches"))
        for line in lines:
            click.echo(f"         {line}")
        code = _tick_until_changed(root, pipelines, files, stopping, schedules, launcher)
        schedules.close()
        if code == 0:
            _say("Stopping")
            launcher.stop()
        return code
    finally:
        locks.close()
        store.close()


def _hold(
    root: Path, hold: Hold, stopping: threading.Event, schedules: Any, launcher: Launcher
) -> int:
    """Start nothing while a hold lasts; then load the code that is there by then."""
    _say(f"{hold.why}: running jobs finish, new ones wait")
    told = False
    while not stopping.is_set() and current_hold(root) is not None:
        # Told only once what this worker started has ended: a launch it has
        # just started may not hold its lock yet, and would look like none.
        if not told and launcher.idle() and schedules.idle():
            with suppress(OperationalError):
                schedules.store.set_cursor(HELD_CURSOR, hold.id)
                told = True
        stopping.wait(TICK_SECONDS)
    if stopping.is_set():
        return 0
    _say("Jobs may start again, loading the pipelines")
    return EXIT_RELOAD


def _tick_until_changed(
    root: Path,
    pipelines: Path,
    files: dict[str, Any],
    stopping: threading.Event,
    schedules: Any,
    launcher: Launcher,
) -> int:
    from phlo_dbos.schedules import LOOKED_CURSOR

    told = False
    while not stopping.wait(TICK_SECONDS):
        hold = current_hold(root)
        if hold is not None:
            return _hold(root, hold, stopping, schedules, launcher)
        if project_files(root, pipelines) != files:
            _say("Pipelines changed, loading them again")
            return EXIT_RELOAD
        try:
            schedules.tick()
            launcher.tick()
            if not told and schedules.looked():
                schedules.store.set_cursor(LOOKED_CURSOR, time.time())
                told = True
        except OperationalError as exc:
            # The database is away or busy; what is due is still due next time.
            logger.warning("dbos_worker_tick_failed", error=str(exc))
            _say(f"The run database did not answer, trying again: {exc.orig}")
    return 0


if __name__ == "__main__":
    code = main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
    sys.stdout.flush()
    # A watch poll that hangs must not keep the worker from ending.
    os._exit(code)
