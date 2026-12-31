"""The process on the host that runs what pages ask for.

``phlo services start`` starts it when the project runs the API, and ``phlo
services stop`` ends it; ``helper: false`` in phlo.yaml keeps it off. It runs
the phlo command line as the person who started it, so every check of that
command applies. A job that changes the services runs alone; others run side by
side. Asked to go, it finishes the job at hand first: half an upgrade is worse
than a late goodbye.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from phlo.hostjobs import names, store, terminals
from phlo.hostjobs.kinds import KINDS, HostJobKind, checked, shown
from phlo.hostjobs.lines import JSON_LINES_ENV
from phlo.hostjobs.reach import why_others_can
from phlo.hostjobs.steps import STEPS_ENV
from phlo.hostjobs.upkeep import ASKED_BY, Clock, UpkeepJob
from phlo.hostjobs.usage import Watch
from phlo.logging import get_logger
from phlo.plugins.compose.git_source import git_install
from phlo.process_lock import hold_lock, lock_file, lock_is_free

logger = get_logger(__name__)

#: Set for a job's command, so that ``services stop`` in it leaves the helper alone.
JOB_ENV = "UNDER_PHLO_HOST_JOB"
_LOOK_EVERY = 0.5
_SAY_EVERY = 5.0
_SIDE_BY_SIDE = 3
_NAMES_EVERY = 5.0
# A page asks once a second how a job goes.
_PRIVATE_FOR = 30.0
_KEPT_JOBS = 300
_WIDE = "110"
_WARNING = "Warning: "


def job_at_hand() -> str | None:
    """The job that this process runs for, or None for a command someone typed."""
    return os.environ.get(JOB_ENV)


def asked_at_this_computer(root: Path) -> bool:
    """Whether someone typed this command here, or pressed a button that works only here."""
    job_id = job_at_hand()
    if job_id is None:
        return True
    job = store.find(root, job_id)
    return job is not None and job.kind in KINDS and KINDS[job.kind].only_here


def can_stop(root: Path, job: store.Job) -> bool:
    """Whether someone may stop a job now: it waits, or puts right what it began."""
    if job.state == "waiting":
        return True
    return (
        os.name != "nt"
        and job.state == "running"
        and job.kind in KINDS
        and KINDS[job.kind].stops
        and store.progress(root, job.id).may_stop
    )


@dataclass
class _Running:
    job: store.Job
    kind: HostJobKind
    process: subprocess.Popen[bytes]
    log: IO[bytes]
    answer: Path
    stopping: bool = False


@dataclass(frozen=True, slots=True)
class _Own:
    """One of phlo's own jobs that waits for its turn, and the time that it is for."""

    job: store.Job
    upkeep: UpkeepJob
    slot: datetime


class Helper:
    """Takes requests one after another until it is asked to go."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.version = _version()
        self.leaving = False
        self._running: list[_Running] = []
        self._terminals: list[subprocess.Popen[bytes]] = []
        # What serves the names of a puddle, and when that was looked at.
        self._names: subprocess.Popen[bytes] | None = None
        self._names_at = float("-inf")
        self._said_at = 0.0
        self._watch = Watch(root)
        self._clock = Clock(root)
        # The jobs of phlo's own whose time came, until nothing is in their way.
        self._own: list[_Own] = []
        # What printed a password, and when that goes.
        self._private: dict[str, float] = {}

    def run(self) -> None:
        """Work until asked to go, or until the project is gone."""
        self._close_left_open()
        terminals.tidy(self.root)
        while (self.root / ".phlo").is_dir():
            self._finish()
            self.leaving = self.leaving or store.was_asked_to_leave(self.root, os.getpid())
            if not self.leaving:
                self._keep_up()
                self._take()
                self._stop_asked()
                self._open_terminals()
            elif not self._running:
                break
            else:
                self._stop_asked()
            self._say()
            self._forget_private()
            self._watch.look()
            self._keep_names()
            if not self._running and not self.leaving and _version() != self.version:
                # An upgrade put another phlo here. Go on as that one.
                logger.info("host_helper_new_version", before=self.version, after=_version())
                self._drop_own()
                self._say(leaving=True)
                self._end_names()
                os.execv(
                    sys.executable, [sys.executable, "-m", "phlo.hostjobs.helper", str(self.root)]
                )
            time.sleep(_LOOK_EVERY)
        self._forget_private(everything=True)
        self._end_names()
        self._drop_own()
        self._say(leaving=True)

    def leave(self, *_: object) -> None:
        """Take nothing new, and go when the work at hand is done."""
        self.leaving = True

    def _say(self, *, leaving: bool = False) -> None:
        gone = leaving or self.leaving
        if not gone and time.monotonic() - self._said_at < _SAY_EVERY:
            return
        self._said_at = time.monotonic()
        state = store.HelperState(
            seen_at=datetime.now(UTC), version=self.version, process=os.getpid(), leaving=gone
        )
        with contextlib.suppress(OSError):
            store.write_private(self.root / store.RECORDS / "helper.json", state.model_dump_json())

    def _forget_private(self, *, everything: bool = False) -> None:
        """Delete the passwords that a page had time to read."""
        for job_id, until in list(self._private.items()):
            if everything or time.monotonic() >= until:
                (self.root / store.RECORDS / f"{job_id}.log").unlink(missing_ok=True)
                del self._private[job_id]

    def _close_left_open(self) -> None:
        """A job without a process was cut off, by a crash or a reboot."""
        for job in store.everything(self.root, _KEPT_JOBS):
            if job.kind in KINDS and KINDS[job.kind].private:
                (self.root / store.RECORDS / f"{job.id}.log").unlink(missing_ok=True)
            # Nothing of phlo's own waits in the folder of requests, so nobody would begin it.
            if job.state == "running" or (job.state == "waiting" and job.asked_by == ASKED_BY):
                job.state, job.finished_at = "interrupted", datetime.now(UTC)
                job.said = "The computer or phlo stopped before this was finished."
                store.keep(self.root, job)
                self._clock.finished(job)
        records = sorted(
            (self.root / store.RECORDS).glob("[0-9a-f]*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        for path in records[_KEPT_JOBS:]:
            for old in path.parent.glob(f"{path.stem}.*"):
                old.unlink(missing_ok=True)

    def _stop_asked(self) -> None:
        """Interrupt what someone wants stopped, as Ctrl-C does where it can be stopped now."""
        if not (wanted := store.stops(self.root)):
            return
        for running in self._running:
            if running.job.id not in wanted or running.stopping:
                continue
            if can_stop(self.root, running.job):
                running.stopping = True
                logger.info("host_job_stopping", job=running.job.id, kind=running.job.kind)
                with contextlib.suppress(OSError):
                    os.killpg(running.process.pid, signal.SIGINT)
            else:
                store.forget_stop(self.root, running.job.id)
        at_hand = {running.job.id for running in self._running} | {own.job.id for own in self._own}
        waiting = {name.removesuffix(".json") for name, _ in store.requests(self.root)}
        for job_id in wanted - at_hand - waiting:
            store.forget_stop(self.root, job_id)

    def _keep_up(self) -> None:
        """Do phlo's own jobs when their time comes, one of each kind at a time."""
        for upkeep, slot in self._clock.due(datetime.now(UTC)):
            if any(own.upkeep is upkeep for own in self._own):
                continue
            if any(running.job.kind == upkeep.kind for running in self._running):
                self._clock.started(upkeep, slot)  # Someone asked for it just before.
                continue
            job = store.Job(
                id=uuid.uuid4().hex,
                kind=upkeep.kind,
                details={},
                asked_by=ASKED_BY,
                asked_at=datetime.now(UTC),
            )
            store.keep(self.root, job)
            self._own.append(_Own(job, upkeep, slot))
        for own in list(self._own):
            kind, details = checked(own.job.kind, {})
            stopped = store.asked_to_stop(self.root, own.job.id)
            if not stopped and self._in_the_way(kind):
                continue
            self._own.remove(own)
            self._clock.started(own.upkeep, own.slot)
            if stopped:
                self._end_before_it_began(own.job, "stopped", "Someone stopped it before it began.")
                store.forget_stop(self.root, own.job.id)
            else:
                self._start(own.job, kind, details)

    def _drop_own(self) -> None:
        """This process ends, and with it what waits only here. The next one finds it is due."""
        for own in self._own:
            self._end_before_it_began(own.job, "interrupted", "phlo stopped before it began.")
        self._own.clear()

    def _end_before_it_began(self, job: store.Job, state: store.State, said: str) -> None:
        job.state, job.said, job.finished_at = state, said, datetime.now(UTC)
        store.keep(self.root, job)
        self._clock.finished(job)

    def _in_the_way(self, kind: HostJobKind) -> bool:
        """Whether something runs that this cannot run beside."""
        return bool(self._running) and (
            kind.alone
            or any(running.kind.alone for running in self._running)
            or len(self._running) >= _SIDE_BY_SIDE
        )

    def _take(self) -> None:
        for name, request in store.requests(self.root):
            if request is None:
                logger.warning("host_job_unreadable", file=name)
                store.discard(self.root, name)
                continue
            job = store.Job.model_validate({**request.model_dump(), "details": {}})
            if store.asked_to_stop(self.root, job.id):
                job.state, job.finished_at = "stopped", datetime.now(UTC)
                job.said = "Someone stopped it before it began."
                store.keep(self.root, job)
                store.discard(self.root, name)
                store.forget_stop(self.root, job.id)
                continue
            try:
                kind, details = checked(request.kind, request.details)
            except ValueError as exc:
                job.state, job.said, job.finished_at = "refused", str(exc), datetime.now(UTC)
                store.keep(self.root, job)
                store.discard(self.root, name)
                continue
            if self._own or self._in_the_way(kind):
                return  # In the order they were asked for.
            if why := self._why_not(kind, details):
                job.state, job.said, job.finished_at = "refused", why, datetime.now(UTC)
                job.details = shown(details)
                store.keep(self.root, job)
                store.discard(self.root, name)
                continue
            job.details = shown(details)
            self._start(job, kind, details)
            store.discard(self.root, name)

    def _why_not(self, kind: HostJobKind, details: Any) -> str | None:
        if kind.only_here and (why := why_others_can(self.root)):
            return f"A page does this only while nobody else can open it. {why}"
        return kind.refuses(self.root, details) if kind.refuses else None

    def _open_terminals(self) -> None:
        """Start a process for each terminal someone asked for, where phlo.yaml allows them.

        It is not a job: it stays when the helper goes, and other jobs do not wait for it.
        """
        self._terminals = [one for one in self._terminals if one.poll() is None]
        for opening in terminals.openings(self.root):
            if not terminals.are_on(self.root):
                logger.warning("terminal_refused", asked_by=opening.asked_by)
                terminals.forget(self.root, opening.id)
                continue
            process = subprocess.Popen(
                [sys.executable, "-m", "phlo.hostjobs.terminal_process", str(self.root)],
                cwd=self.root,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._terminals.append(process)
            if process.stdin:
                process.stdin.write(opening.model_dump_json().encode())
                process.stdin.close()

    def _keep_names(self) -> None:
        """Have a process that serves the names, while phlo.yaml wants them."""
        if time.monotonic() - self._names_at < _NAMES_EVERY:
            return
        self._names_at = time.monotonic()
        try:
            wanted = names.are_on(self.root)
        except ValueError:
            return  # Someone is at work on phlo.yaml.
        if not wanted:
            self._end_names()
        elif self._names is None or self._names.poll() is not None:
            # It ends when this side of its pipe does, also when this process is killed.
            self._names = subprocess.Popen(
                [sys.executable, "-m", "phlo.hostjobs.names_process", str(self.root)],
                cwd=self.root,
                stdin=subprocess.PIPE,
            )

    def _end_names(self) -> None:
        if self._names is None:
            return
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._names.communicate(timeout=5)
        self._names = None

    def _start(self, job: store.Job, kind: HostJobKind, details: Any) -> None:
        job.state, job.started_at = "running", datetime.now(UTC)
        store.keep(self.root, job)
        logger.info("host_job_started", job=job.id, kind=job.kind, asked_by=job.asked_by)
        command = kind.command(details)
        folder = self.root / store.RECORDS
        answer = folder / f"{job.id}.answer"
        log = _private(folder / f"{job.id}.log")
        _private(folder / f"{job.id}.steps").close()
        environment = {
            **os.environ,
            JOB_ENV: job.id,
            STEPS_ENV: str(folder / f"{job.id}.steps"),
            "NO_COLOR": "1",
        }
        # What a person reads goes among the lines as it comes, as wide as the page shows it.
        environment |= (
            {"COLUMNS": _WIDE, "PHLO_VERBOSE": "1"} if kind.prints else {JSON_LINES_ENV: "1"}
        )
        with _private(answer) as output:
            process = subprocess.Popen(
                [sys.executable, "-m", "phlo", *command.arguments],
                cwd=self.root,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=log if kind.prints else output,
                stderr=log,
                # A group of its own, so that stopping it reaches what it runs, and nothing else.
                start_new_session=True,
            )
        with contextlib.suppress(BrokenPipeError):
            if process.stdin and command.secret_input is not None:
                process.stdin.write(command.secret_input.encode())
        with contextlib.suppress(BrokenPipeError):
            if process.stdin:
                process.stdin.close()
        self._running.append(_Running(job, kind, process, log, answer))

    def _finish(self) -> None:
        for running in list(self._running):
            code = running.process.poll()
            if code is None:
                continue
            self._running.remove(running)
            running.log.close()
            job = running.job
            answer = (
                {}
                if running.kind.prints
                else _answer(running.answer) or self._answer_among_the_lines(job)
            )
            if running.kind.alone:
                # First, so that a page that sees this is done also sees what it changed.
                self._watch.look_again()
            job.finished_at, job.version = datetime.now(UTC), self.version
            stopped = running.stopping and code != 0
            job.state = "done" if code == 0 else "stopped" if stopped else "failed"
            store.forget_stop(self.root, job.id)
            job.result = answer.get("data")
            if running.kind.private:
                # Never its own words, which go soon: this stays, and is on the list of jobs.
                job.said = None if code == 0 else f"It ended with exit code {code}."
            elif code == 0:
                # Done, with something the person who asked should know.
                job.said = "\n".join(self._warnings(job, answer)) or None
            else:
                errors = answer.get("errors") or store.lines(self.root, job.id, 3)
                job.said = "\n".join(map(str, errors)) or f"It ended with exit code {code}."
            store.keep(self.root, job)
            self._clock.finished(job)
            if running.kind.private:
                self._private[job.id] = time.monotonic() + _PRIVATE_FOR
            if running.kind.looks:
                store.forget_older_looks(self.root, job)
            running.answer.unlink(missing_ok=True)
            logger.info("host_job_finished", job=job.id, kind=job.kind, state=job.state)

    def _warnings(self, job: store.Job, answer: dict[str, Any]) -> list[str]:
        """The warnings of a job that is done: in its result, and among what it said."""
        said = (
            line.removeprefix(_WARNING)
            for line in store.lines(self.root, job.id, 2000)
            if line.startswith(_WARNING)
        )
        return list(dict.fromkeys([*map(str, answer.get("warnings") or []), *said]))

    def _answer_among_the_lines(self, job: store.Job) -> dict[str, Any]:
        """A command that fails prints its answer with what it says: take it out of there."""
        path = self.root / store.RECORDS / f"{job.id}.log"
        answer = _answer(path)
        if "errors" not in answer:
            return {}
        text = path.read_text("utf-8", errors="replace")
        before = "" if text.startswith("{") else text[: text.find("\n{") + 1]
        said = "".join(f"{line}\n" for line in answer.get("warnings") or [])
        path.write_text(before + said, encoding="utf-8")
        return answer


def _private(path: Path) -> IO[bytes]:
    path.unlink(missing_ok=True)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")


def _answer(path: Path) -> dict[str, Any]:
    """The structured result a command printed, after anything else it said."""
    with contextlib.suppress(OSError, ValueError):
        text = path.read_text("utf-8", errors="replace")
        start = 0 if text.startswith("{") else text.find("\n{") + 1
        # The first of them: a command that ran another also says that it failed itself.
        found, _ = json.JSONDecoder().raw_decode(text[start:])
        if isinstance(found, dict):
            return found
    return {}


def _version() -> str:
    """The installed phlo. One from git has the same number at every commit, so it is named too."""
    importlib.invalidate_caches()
    try:
        version = importlib.metadata.version("phlo")
        installed = git_install()
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
    return f"{version}+{installed.commit[:8]}" if installed else version


# -- starting and ending it ---------------------------------------------------------


def ensure_running(root: Path) -> bool:
    """Start the helper unless it is there. Returns whether it is there, or on its way."""
    if job_at_hand():
        return True
    state = store.helper_state(root)
    if state and state.is_there and not lock_is_free(root / store.RECORDS / "helper.lock"):
        return True
    folder = root / store.RECORDS
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    options: dict[str, Any] = (
        {"creationflags": 0x00000008 | 0x00000200}  # detached, own process group
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with (folder / "helper.log").open("ab") as log:
        subprocess.Popen(
            [sys.executable, "-m", "phlo.hostjobs.helper", str(root)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            cwd=root,
            **options,
        )
    return True


def ask_to_leave(root: Path) -> bool:
    """Ask the helper to go once its work is done. Returns whether there was one."""
    if job_at_hand():
        return False
    state = store.helper_state(root)
    if state is None or lock_is_free(root / store.RECORDS / "helper.lock"):
        return False
    store.ask_to_leave(root, state.process)
    return True


def _wait_for_turn(folder: Path, handle: IO[str]) -> bool:
    """Take the helper's lock, once a helper that is leaving has gone."""
    with hold_lock(folder / "next.lock") as next_in_line:
        while next_in_line:
            if lock_file(handle):
                return True
            state = store.helper_state(folder.parent.parent)
            if state and state.is_there:
                return False
            time.sleep(_LOOK_EVERY)
    return False


def main(arguments: list[str] | None = None) -> int:
    """Entry point of the process."""
    given = sys.argv[1:] if arguments is None else arguments
    root = Path(given[0]).resolve()
    folder = root / store.RECORDS
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / "helper.lock").open("a+", encoding="utf-8") as handle:
        if not _wait_for_turn(folder, handle):
            return 0
        (folder / store.LEAVE).unlink(missing_ok=True)
        helper = Helper(root)
        signal.signal(signal.SIGTERM, helper.leave)
        signal.signal(signal.SIGINT, helper.leave)
        helper.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
