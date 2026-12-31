"""How far a job is: named steps with their times, each service's state, what is downloaded.

The helper gives a job's command a file to write to. The command notes there what it
begins, and a page reads it while the command works. A command that someone typed has
no such file, and then nothing here does anything.

A command that runs another phlo command hands the file on. What that one begins is
part of the step at hand and no step of its own.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, Literal

from pydantic import BaseModel, ValidationError

#: The file a job's command writes to.
STEPS_ENV = "UNDER_PHLO_HOST_JOB_STEPS"
#: The process whose steps these are. Any other one only adds to the step at hand.
WHOSE_ENV = "UNDER_PHLO_HOST_JOB_STEPS_OF"
_MAX_BYTES = 1024 * 1024
_FETCHED_EVERY = 0.5
_ABOUT_LENGTH = 300

StepState = Literal["worked", "running", "failed", "stopped"]
# One that only sets something up is "finished" once it did.
ServiceState = Literal[
    "downloading", "stopping", "stopped", "starting", "ready", "finished", "failed"
]


# -- writing, in the command ------------------------------------------------------


#: What else follows the command: the steps that a terminal shows.
listeners: list[Callable[[str, dict[str, Any]], None]] = []


def _note(what: str, **fields: Any) -> None:
    for listener in listeners:
        listener(what, fields)
    path = os.environ.get(STEPS_ENV)
    if not path:
        return
    line = json.dumps({"at": datetime.now(UTC).isoformat(), "do": what, **fields})
    # A command never fails because nobody can read how far it is.
    with contextlib.suppress(OSError), Path(path).open("a", encoding="utf-8") as file:
        file.write(f"{line}\n")


def _is_part() -> bool:
    whose = os.environ.get(WHOSE_ENV)
    return whose is not None and whose != str(os.getpid())


_at_hand: str | None = None


def step(name: str) -> None:
    """Begin a step, which ends the one before. Its name is the same every time it is done.

    The same name once more goes on with the step at hand.
    """
    global _at_hand
    if not os.environ.get(STEPS_ENV):
        for listener in listeners:
            listener("step", {"name": name})
        return
    if _is_part():
        part(name)
        return
    if name == _at_hand:
        return
    os.environ[WHOSE_ENV], _at_hand = str(os.getpid()), name
    _note("step", name=name)


def part(about: str) -> None:
    """Say what the step at hand is doing."""
    about = about.strip().removesuffix("...")
    if about:
        _note("part", about=about[:_ABOUT_LENGTH])


def say(text: str) -> None:
    """Hand on what a tool printed: a terminal shows it when the step fails."""
    for listener in listeners:
        listener("said", {"text": text})


def coming(names: Sequence[str]) -> None:
    """Say which steps follow, for a page that shows them before they begin."""
    if not _is_part():
        _note("coming", names=list(names))


def went_wrong() -> None:
    """Say that the step at hand failed, for a command that goes on to put things back."""
    global _at_hand
    if not _is_part():
        _at_hand = None
        _note("failed")


def worked() -> None:
    """Say that the step at hand worked, for a command that fails after it put things back."""
    global _at_hand
    if not _is_part():
        _at_hand = None
        _note("worked")


def service(name: str, state: ServiceState, why: str | None = None) -> None:
    """Say how one service is while the command changes the services, and why it failed."""
    _note("service", name=name, state=state, **({"why": why} if why else {}))


def no_way_back() -> None:
    """From here on nobody can stop the command half way."""
    if not os.environ.get(STEPS_ENV) or _is_part():
        return
    # First, so that a request to stop that is on its way does nothing.
    with contextlib.suppress(ValueError):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    _note("may_stop", yes=False)


# -- following a Compose command ----------------------------------------------------

_CONTAINER = re.compile(r"^\s*(?:[✔✘⠿]\s+)?Container\s+(\S+)\s+([A-Z][a-z]+)")
_FOR_ONE_COMMAND = re.compile(r"[-_]run[-_][0-9a-f]{12}$")
_LAYER = re.compile(
    r"^\s*([0-9a-f]{12})\s+(Downloading|Download complete|Pull complete)"
    r"(?:\s+\[[^\]]*\])?(?:\s+([\d.]+)\s*([kKMG]?B)(?:/([\d.]+)\s*([kKMG]?B))?)?"
)
_SIZES = {"B": 1, "KB": 10**3, "MB": 10**6, "GB": 10**9}
_STATES: Mapping[str, ServiceState] = {
    "Stopping": "stopping",
    "Stopped": "stopped",
    "Removing": "stopping",
    "Removed": "stopped",
    "Recreate": "starting",
    "Creating": "starting",
    "Starting": "starting",
    "Waiting": "starting",
    "Started": "starting",
    "Healthy": "ready",
    "Exited": "finished",
    "Error": "failed",
}


class ComposeLines:
    """Reads the lines of a Compose command for what they say about services and downloads."""

    def __init__(self, project: str | None) -> None:
        self._prefix = f"{project}-" if project else ""
        self._layers: dict[str, tuple[float, float | None]] = {}
        self._said_at = float("-inf")

    def read(self, line: str) -> None:
        if found := _CONTAINER.match(line):
            # A container that runs one command and goes away is no service.
            if (state := _STATES.get(found[2])) and not _FOR_ONE_COMMAND.search(found[1]):
                service(self._service(found[1]), state)
        elif found := _LAYER.match(line):
            self._layer(found)

    def _service(self, container: str) -> str:
        return re.sub(r"-\d+$", "", container.removeprefix(self._prefix))

    def _layer(self, found: re.Match[str]) -> None:
        # A newer Compose says how much of a layer is there, and no longer how large it is.
        layer, doing = found[1], found[2]
        there, whole = self._layers.get(layer, (0.0, None))
        if doing == "Downloading":
            there = float(found[3]) * _SIZES[found[4].upper()] if found[3] else there
            whole = float(found[5]) * _SIZES[found[6].upper()] if found[5] else whole
        else:
            # One so small that nothing was said about it before does not count.
            whole = whole if there else 0.0
            there = there if whole is None else whole
        self._layers[layer] = (there, whole)
        done = sum(there for there, _ in self._layers.values())
        sizes = [whole for _, whole in self._layers.values() if whole is not None]
        total = sum(sizes) if len(sizes) == len(self._layers) else None
        now = time.monotonic()
        over = doing != "Downloading" and total in (None, done)
        if done and (over or now - self._said_at >= _FETCHED_EVERY):
            self._said_at = now
            _note("fetched", done=int(done), total=None if total is None else int(total))


def _project_of(argv: Sequence[str]) -> str | None:
    for flag in ("-p", "--project-name"):
        if flag in argv[:-1]:
            return argv[list(argv).index(flag) + 1]
    return next(
        (word.split("=", 1)[1] for word in argv if word.startswith("--project-name=")), None
    )


def followed(argv: Sequence[str]) -> bool:
    """Whether someone follows this command, and it is a Compose one with something to say."""
    return bool(os.environ.get(STEPS_ENV) or listeners) and any(
        "compose" in word for word in argv[:2]
    )


def run_followed(
    argv: Sequence[str],
    *,
    capture_output: bool = False,
    timeout: float | None = None,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a Compose command as ``subprocess.run`` does, and note what it says as it comes."""
    lines = ComposeLines(_project_of(argv))
    out: list[str] = []
    err: list[str] = []

    def read(stream: IO[str], take: Callable[[str], None]) -> threading.Thread:
        def work() -> None:
            for line in stream:
                take(line)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        return thread

    def take_error(line: str) -> None:
        lines.read(line)
        if capture_output:
            err.append(line)
        elif listeners:
            say(line)
        else:
            sys.stderr.write(line)

    with subprocess.Popen(
        list(argv),
        stdout=subprocess.PIPE if capture_output or listeners else None,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        env=None if env is None else dict(env),
    ) as process:
        readers = [read(process.stderr, take_error)] if process.stderr else []
        if process.stdout:
            readers.append(read(process.stdout, out.append if capture_output else say))
        try:
            code = process.wait(timeout)
        except BaseException:
            process.kill()
            raise
        for reader in readers:
            reader.join(timeout=5)
    said = ("".join(out), "".join(err)) if capture_output else (None, None)
    return subprocess.CompletedProcess(list(argv), code, *said)


# -- reading, for a page ------------------------------------------------------------


class Step(BaseModel):
    """One step of a job, and how long it took."""

    name: str
    about: str | None = None
    state: StepState = "running"
    started_at: datetime
    ended_at: datetime | None = None


class ServiceNow(BaseModel):
    """How a service is while a job changes the services."""

    name: str
    state: ServiceState
    at: datetime


class Progress(BaseModel):
    """What a command noted so far."""

    steps: list[Step] = []
    # What it said comes next, without what began already.
    coming: list[str] = []
    # Whether the command said what all its steps are.
    planned: bool = False
    services: list[ServiceNow] = []
    fetched_bytes: int | None = None
    fetching_bytes: int | None = None
    may_stop: bool = True


def _apply(progress: Progress, event: dict[str, Any], planned: list[str]) -> None:
    at = datetime.fromisoformat(event["at"])
    steps = progress.steps
    now = steps[-1] if steps and steps[-1].ended_at is None else None
    match event["do"]:
        case "step":
            if now:
                now.state, now.ended_at = "worked", at
            steps.append(Step(name=event["name"], started_at=at))
            # A download belongs to the step that it happened in.
            progress.fetched_bytes = progress.fetching_bytes = None
        case "part" if now:
            # A command within this one can only repeat the name of the step.
            now.about = event["about"] if event["about"] != now.name else None
        case "failed" if now:
            now.state, now.ended_at = "failed", at
        case "worked" if now:
            now.state, now.ended_at = "worked", at
        case "coming":
            planned[:] = event["names"]
        case "service":
            others = [item for item in progress.services if item.name != event["name"]]
            seen = ServiceNow(name=event["name"], state=event["state"], at=at)
            progress.services = sorted([*others, seen], key=lambda item: item.name)
            if seen.state == "starting":
                # Compose starts nothing before it has all images.
                progress.fetched_bytes = progress.fetching_bytes = None
        case "fetched":
            progress.fetched_bytes, progress.fetching_bytes = event["done"], event["total"]
        case "may_stop":
            progress.may_stop = event["yes"]


def numbered(names: Sequence[str]) -> list[tuple[str, int]]:
    """Each step with which time it is: an upgrade starts the services twice, for one."""
    seen: Counter[str] = Counter()
    found = []
    for name in names:
        seen[name] += 1
        found.append((name, seen[name]))
    return found


def read(path: Path) -> Progress:
    """What the command noted in its file. Nothing when it notes nothing."""
    progress = Progress()
    planned: list[str] = []
    try:
        with path.open("rb") as file:
            text = file.read(_MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return progress
    for line in text.splitlines():
        # The last line can be half written.
        with contextlib.suppress(ValueError, KeyError, TypeError, ValidationError):
            _apply(progress, json.loads(line), planned)
    begun = set(numbered([step.name for step in progress.steps]))
    progress.coming = [name for name, time in numbered(planned) if (name, time) not in begun]
    progress.planned = bool(planned)
    return progress
