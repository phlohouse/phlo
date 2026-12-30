"""The one process that a hosted project's machine runs: it keeps the services, and the time.

It starts the project's services when the machine wakes, makes the backups that are due, and
waits until nothing is left to do. Then it holds the project's runs as a deploy does, tells
the host when the next one is due, stops the services and ends. The machine ends with it and
costs next to nothing until the host starts it again.

It never sleeps while a load, a backup, a deploy or a command from outside is going, nor when
it could not tell the host when to wake: a machine that stays on costs a little, and one that
does not come back loads nothing.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from phlo.backup import cron
from phlo.capabilities.hosts import HostError, HostPlan, ProjectHost
from phlo.capabilities.interfaces import (
    Activity,
    CodeDeployOrchestrator,
    SleepingOrchestrator,
    WakeTime,
)
from phlo.capabilities.private_networks import PrivateNetworkError
from phlo.config.project import clear_config_cache, load_project_model, project_timezone
from phlo.config.sharing import SharingUnreadableError, last_visit, shared
from phlo.deploy import hold as holds
from phlo.deploy.answers import last_json
from phlo.deploy.engine import read_versions
from phlo.hosting import machine
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from phlo.sharing import BroughtNetwork

logger = get_logger(__name__)

LOOK_SECONDS = 5.0
# Asking the orchestrator starts a Python, so that is done less often.
ASK_SECONDS = 15.0
# How long nothing has to happen. Alerts about a run that ended go out within a minute.
QUIET_SECONDS = 120.0
# Sleeping for less than this saves nothing.
SOON = timedelta(minutes=5)
# A worker that is still not ready by now is broken, and waiting does not repair it.
STARTING_SECONDS = 900.0
_HOLD_SECONDS = 30.0
_TRY_AGAIN_SECONDS = 300.0
# How long after somebody used the shared Observatory it stays awake for their next click.
VISIT_SECONDS = 600.0


def say(line: str) -> None:
    """Write a line to the machine's log."""
    print(f"{datetime.now(UTC):%Y-%m-%d %H:%M:%S} {line}", flush=True)


@dataclass(frozen=True, slots=True)
class Project:
    """The project as its orchestrator is asked about it (``HeldProject``)."""

    root: Path
    hold_id: str = ""

    def ask(self, module: str, *arguments: str) -> Mapping[str, Any]:
        """Run a module of the orchestrator's in this environment, where runs execute too."""
        done = subprocess.run(
            [sys.executable, "-m", module, *arguments],
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
        said = last_json(done.stdout)
        if "error" in said:
            raise RuntimeError(said["error"])
        return said


def commands_from_outside(folder: Path = Path(machine.SESSIONS), proc: Path = Path("/proc")) -> int:
    """How many commands that someone sent are still running."""
    running = 0
    for entry in folder.glob("*"):
        if (proc / entry.name).is_dir():
            running += 1
        else:
            entry.unlink(missing_ok=True)
    return running


def next_wake(
    times: Sequence[WakeTime],
    backup: str | None,
    extra: Sequence[str],
    zone: ZoneInfo,
    now: datetime,
) -> datetime | None:
    """The first moment after ``now`` at which something is due."""
    crons = [(item.cron, ZoneInfo(item.timezone)) for item in times]
    crons += [(text, zone) for text in (*([backup] if backup else []), *extra)]
    moments = [cron.parse(text).next_instant(now, clock) for text, clock in crons]
    return min(moments, default=None)


def backup_due(
    schedule: str | None,
    last: Mapping[str, Any] | None,
    hosted_since: datetime,
    zone: ZoneInfo,
    now: datetime,
) -> bool:
    """Whether a backup's time has come, or came while the machine slept, and none was tried."""
    if not schedule:
        return False
    slot = cron.parse(schedule).latest_instant(now, zone)
    tried = None
    # One that gave way to another backup or a restore still has to be made.
    if last and last.get("started_at") and last.get("status") != "skipped":
        tried = datetime.fromisoformat(last["started_at"])
    return slot > max(hosted_since, tried or hosted_since)


def _phlo(root: Path, *command: str) -> int:
    return subprocess.run(
        [sys.executable, "-m", "phlo", *command], cwd=root, stdin=subprocess.DEVNULL, check=False
    ).returncode


@dataclass
class Keeper:
    """One time awake, from the services' start until the machine may sleep."""

    root: Path
    host: ProjectHost
    plan: HostPlan
    orchestrator: Any
    # What the host needs to be told when to wake; no other process gets to see it.
    private: Mapping[str, str] = field(default_factory=dict)
    run_phlo: Callable[..., int] = _phlo
    clock: Callable[[], float] = time.monotonic
    pause: Callable[[float], None] = time.sleep
    awake_mark: Path = Path(machine.AWAKE)
    sessions: Path = Path(machine.SESSIONS)
    woke_at: float = field(default_factory=time.time)
    _busy_at: float = 0.0
    _asked_at: float | None = None
    _said: str | None = None
    _not_before: float = 0.0
    _network_problem: str | None = None
    _network_after: float = 0.0

    def keep(self) -> bool:
        """Run the project until nothing is left to do, and return when the machine may sleep.

        False when another version was put live meanwhile, which this process knows nothing of.
        """
        began = self._busy_at = self.clock()
        version = self._version()
        hold = holds.current_hold(self.root)
        if hold is not None and not hold.version:
            holds.lift_hold(self.root)  # Of the last sleep, cut short.
        self._start_services()
        self._keep_network()
        self.awake_mark.parent.mkdir(parents=True, exist_ok=True)
        self.awake_mark.touch()
        while True:
            self.pause(LOOK_SECONDS)
            if holds.deploy_at_work(self.root):
                self._awake_for("a deploy")
                continue
            if holds.paused(self.root):
                self._awake_for("a backup or restore")
                continue
            clear_config_cache()  # A command may have changed the settings.
            if self._version() != version:
                return False
            self._keep_network()
            if self._backup_due():
                self._awake_for("the backup")
                self.run_phlo(self.root, "backup", "run")
                if self._backup_due():
                    self.pause(_HOLD_SECONDS)
                continue
            if reason := self._reason(starting=self.clock() - began < STARTING_SECONDS):
                self._awake_for(reason)
                continue
            if self.clock() - self._busy_at < QUIET_SECONDS or self.clock() < self._not_before:
                continue
            if self._may_sleep():
                return True

    def stop(self) -> None:
        """Stop the services, whatever they do. A load goes on where it stopped next time."""
        self.awake_mark.unlink(missing_ok=True)
        # First, so that nobody finds an address with nothing behind it.
        self._stop_network()
        self.run_phlo(self.root, "services", "stop")
        hold = holds.current_hold(self.root)
        if hold is not None and not hold.version:
            holds.lift_hold(self.root)

    def _network(self) -> BroughtNetwork | None:
        """The private network that the project is shared through, which runs on this machine."""
        from phlo.sharing import brought, network_of

        try:
            sharing = shared(self.root)
        except SharingUnreadableError:
            return None  # The API answers nobody then, and says why.
        return brought(self.root, sharing.network, network_of(sharing)) if sharing else None

    def _keep_network(self) -> None:
        """Have it running while the project is shared."""
        if self.clock() < self._network_after:
            return
        problem = None
        try:
            if network := self._network():
                network.bring(say)
        except PrivateNetworkError as exc:
            problem = str(exc)
            self._network_after = self.clock() + _TRY_AGAIN_SECONDS
        if problem and problem != self._network_problem:
            say(f"Nobody can open the shared Observatory right now: {problem}")
        self._network_problem = problem

    def _stop_network(self) -> None:
        try:
            if network := self._network():
                network.stop()
        except PrivateNetworkError as exc:
            say(f"The private network was not stopped: {exc}")

    def _somebody_visits(self) -> bool:
        """Whether a person used the shared address lately, while this machine was awake."""
        came = last_visit(self.root)
        return came is not None and time.time() - came.timestamp() < VISIT_SECONDS

    def _open_hours(self) -> bool:
        """Whether this is a minute of ``host.awake``."""
        host = load_project_model(self.root).host
        there = datetime.now(project_timezone(self.root)).replace(tzinfo=None)
        return any(cron.parse(text).matches(there) for text in (host.awake if host else ()))

    def _version(self) -> str | None:
        """The commit that is live."""
        live = read_versions(self.root).live
        return live.commit if live else None

    def _start_services(self) -> None:
        from phlo.cli.commands.services.containerless import process_services

        names = process_services(self.root)
        for again in (True, True, False):
            if self.run_phlo(self.root, "services", "start", "--service", ",".join(names)) == 0:
                return
            say("The services did not start" + (", trying again" if again else ""))
            if again:
                self.pause(LOOK_SECONDS)

    def _awake_for(self, reason: str) -> None:
        self._busy_at = self.clock()
        if reason != self._said:
            say(f"Awake for {reason}")
            self._said = reason

    def _backup_due(self) -> bool:
        from phlo.backup.schedule import read_last_run

        since = datetime.fromtimestamp((self.root / machine.MARK).stat().st_mtime, UTC)
        return backup_due(
            load_project_model(self.root).backup.schedule,
            read_last_run(self.root),
            since,
            project_timezone(self.root),
            datetime.now(UTC),
        )

    def _reason(self, *, starting: bool) -> str | None:
        """What keeps the machine awake now. The questions that cost little come first."""
        if commands_from_outside(self.sessions):
            return "someone who is using it"
        if self._somebody_visits():
            return "someone who has the shared Observatory open"
        if self._open_hours():
            return "the hours set in host.awake"
        if running := holds.running_commands(self.root):
            return ", ".join(running)
        if jobs := self._jobs():
            return jobs
        now = self.clock()
        if self._asked_at is not None and now - self._asked_at < ASK_SECONDS:
            return None
        self._asked_at = now
        try:
            activity = self.orchestrator.activity(Project(self.root), since=self.woke_at)
        except Exception as exc:  # noqa: BLE001  # reason: shown; a project that does not load must not keep the machine awake for ever
            activity = Activity(starting=(f"the orchestrator, which says: {exc}",))
        names = activity.runs or (activity.starting if starting else ())
        return ", ".join(names[:3]) or None

    def _jobs(self) -> str | None:
        """What Observatory had this machine do, which goes on after its page is closed."""
        from phlo.hostjobs.store import helper_state, recent

        helper = helper_state(self.root)
        if helper is None or not helper.is_there:
            return None
        return next(
            (job.kind for job in recent(self.root) if job.state in {"waiting", "running"}), None
        )

    def _next_wake(self) -> datetime | None:
        config = load_project_model(self.root)
        return next_wake(
            self.orchestrator.wake_times(Project(self.root)),
            config.backup.schedule,
            (*config.host.wake, *config.host.awake) if config.host else (),
            project_timezone(self.root),
            datetime.now(UTC),
        )

    def _may_sleep(self) -> bool:
        """Hold the runs, tell the host when to wake, and stop; False when something came up."""
        hold = holds.place_hold(self.root, "")
        slept = False
        try:
            if not self._everything_ended(hold.id):
                return False
            wake_at = self._next_wake()
            if wake_at is not None and wake_at - datetime.now(UTC) < SOON:
                self._awake_for(f"work that starts at {wake_at:%H:%M} UTC")
                return False
            try:
                self._tell_host(wake_at)
            except HostError as exc:
                say(f"Staying awake, since {self.host.title} could not be told when to wake: {exc}")
                self._not_before = self.clock() + _TRY_AGAIN_SECONDS
                return False
            # From here a command from outside waits for the next time awake.
            self.awake_mark.unlink(missing_ok=True)
            if commands_from_outside(self.sessions) or holds.running_commands(self.root):
                self.awake_mark.touch()
                return False
            say(
                f"Going to sleep until {wake_at:%Y-%m-%d %H:%M} UTC"
                if wake_at
                else "Going to sleep"
            )
            slept = True
            return True
        finally:
            if not slept:
                holds.lift_hold(self.root)

    def _everything_ended(self, hold_id: str) -> bool:
        deadline = self.clock() + _HOLD_SECONDS
        project = Project(self.root, hold_id)
        while self.orchestrator.hold_runs(project):
            if self.clock() > deadline:
                return False
            self.pause(1.0)
        return True

    def _tell_host(self, wake_at: datetime | None) -> None:
        os.environ.update(self.private)
        try:
            self.host.before_sleep(self.plan, wake_at)
        finally:
            for name in self.private:
                os.environ.pop(name, None)


def _stop_when_told(_number: int, _frame: Any) -> None:
    raise SystemExit(0)


def _leave_open(root: Path) -> bool:
    """Stay up for whoever comes to repair the project. Whether somebody did something."""
    awake, quiet, came = Path(machine.AWAKE), 0.0, False
    awake.parent.mkdir(parents=True, exist_ok=True)
    awake.touch()
    try:
        while quiet < QUIET_SECONDS:
            time.sleep(LOOK_SECONDS)
            # A short command is over by now, and only its file is left.
            came = came or any(Path(machine.SESSIONS).glob("*"))
            if commands_from_outside() or holds.running_commands(root):
                quiet = 0.0
            elif came:
                return True
            else:
                quiet += LOOK_SECONDS
        return False
    finally:
        awake.unlink(missing_ok=True)


def _start_again() -> None:
    """Go on as the phlo that is installed now."""
    os.execv(sys.executable, [sys.executable, "-m", "phlo.hosting.keeper"])


def _run(root: Path) -> None:
    from phlo.hosting.settings import planned
    from phlo.orchestrators.selection import get_active_orchestrator

    found = planned(root)
    orchestrator = get_active_orchestrator()
    if found is None:
        say("phlo.yaml has no host any more, so nothing runs here")
        return
    if not isinstance(orchestrator, SleepingOrchestrator) or not isinstance(
        orchestrator, CodeDeployOrchestrator
    ):
        say("The project's orchestrator cannot run on a machine that sleeps")
        return
    host, plan = found
    private = {name: os.environ.pop(name) for name in host.private_variables if name in os.environ}
    # Backups and logs go by the clock of the project.
    os.environ["TZ"] = project_timezone(root).key
    time.tzset()
    keeper = Keeper(root, host, plan, orchestrator, private)
    may_sleep = True
    try:
        may_sleep = keeper.keep()
    finally:
        if may_sleep:
            keeper.stop()
        os.environ.update(private)
    if may_sleep:
        return
    say("Another version is live, so that version's phlo takes over from here")
    _start_again()


def main() -> int:
    """Keep the project in this folder until the machine may sleep."""
    signal.signal(signal.SIGTERM, _stop_when_told)
    signal.signal(signal.SIGINT, _stop_when_told)
    root = Path.cwd()
    try:
        _run(root)
    except Exception:  # noqa: BLE001  # reason: whatever is wrong with the project, its owner must get in to repair it
        traceback.print_exc()
        say("The project does not start. Staying up for a while, so that it can be repaired")
        if _leave_open(root):
            say("Somebody ran a command, so trying again")
            _start_again()
    return 0


if __name__ == "__main__":
    sys.exit(main())
