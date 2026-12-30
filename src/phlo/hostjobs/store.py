"""Where a page's requests and the host's answers are kept.

There are two folders. Requests go into the project's ``.phlo/state``, which the
API can write. What the host writes back is in ``.phlo/host-jobs``, which a
containerised API can only read, so nothing in a container can make the host
write or read a file of the container's choosing.
"""

from __future__ import annotations

import contextlib
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.hostjobs import steps
from phlo.hostjobs.kinds import KINDS, checked, shown, written
from phlo.hostjobs.shared_folder import held_folder, read_file

if TYPE_CHECKING:
    from collections.abc import Iterator

REQUESTS = Path(".phlo") / "state" / "host-jobs"
RECORDS = Path(".phlo") / "host-jobs"
LEAVE = "leave"
_ALIVE_WITHIN = timedelta(seconds=15)
_LOOK_AGAIN_AFTER = timedelta(seconds=60)
_MAX_REQUEST_BYTES = 256 * 1024
_STOP = ".stop"
_ID = r"^[0-9a-f]{32}$"

State = Literal["waiting", "running", "done", "failed", "refused", "stopped", "interrupted"]
OVER: frozenset[str] = frozenset({"done", "failed", "refused", "stopped", "interrupted"})


class Request(BaseModel):
    """What someone asked for."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_ID)
    kind: str = Field(max_length=64)
    details: dict[str, Any]
    asked_by: str = Field(max_length=256)
    asked_at: datetime


class Job(BaseModel):
    """What someone asked for, and how it went."""

    id: str
    kind: str
    # Without its secrets.
    details: dict[str, Any]
    asked_by: str
    asked_at: datetime
    state: State = "waiting"
    started_at: datetime | None = None
    finished_at: datetime | None = None
    # Why it did not work, in the command's own words.
    said: str | None = None
    result: Any = None
    # The phlo that did it.
    version: str | None = None


class HelperState(BaseModel):
    """Whether the process on the host is there to take requests."""

    seen_at: datetime
    version: str
    process: int
    # It finishes what it is doing and then goes.
    leaving: bool = False

    @property
    def is_there(self) -> bool:
        return not self.leaving and datetime.now(UTC) - self.seen_at < _ALIVE_WITHIN


def write_private(path: Path, content: str) -> None:
    """Replace a file in one step, readable by its owner only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(content)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


# -- asking ---------------------------------------------------------------------


def ask(root: Path, kind: str, details: dict[str, Any], asked_by: str) -> Job:
    """Ask the host for something on the list."""
    _, fitting = checked(kind, details)
    request = Request(
        id=uuid.uuid4().hex,
        kind=kind,
        details=written(fitting),
        asked_by=asked_by,
        asked_at=datetime.now(UTC),
    )
    write_private(root / REQUESTS / f"{request.id}.json", request.model_dump_json())
    return Job.model_validate({**request.model_dump(), "details": shown(fitting)})


def ask_to_stop(root: Path, job_id: str) -> None:
    """Ask the host to stop a job, or not to start one that waits."""
    write_private(root / REQUESTS / f"{job_id}{_STOP}", "")


def asked_to_stop(root: Path, job_id: str) -> bool:
    """Whether someone asked for that, and the host has not done it yet."""
    return (root / REQUESTS / f"{job_id}{_STOP}").exists()


def helper_state(root: Path) -> HelperState | None:
    """What the process on the host last said about itself."""
    with contextlib.suppress(OSError, ValidationError):
        text = (root / RECORDS / "helper.json").read_text("utf-8")
        state = HelperState.model_validate_json(text)
        state.leaving = state.leaving or was_asked_to_leave(root, state.process)
        return state
    return None


def find(root: Path, job_id: str) -> Job | None:
    """One job, whether the host has taken it or not."""
    # Answered first and deleted second, so it is always in one of the two.
    asked = root / REQUESTS / f"{job_id}.json"
    waiting = _waiting(asked)
    return _record(root / RECORDS / f"{job_id}.json") or waiting


def progress(root: Path, job_id: str) -> steps.Progress:
    """What the command of a job noted about how far it is."""
    return steps.read(root / RECORDS / f"{job_id}.steps")


def looks(kind: str) -> bool:
    """Whether a kind only reads, for a page that is open."""
    return kind in KINDS and KINDS[kind].looks


def look(root: Path, kind: str, details: dict[str, Any], asked_by: str) -> tuple[Job | None, bool]:
    """The newest answer to a look, and whether the host is looking again.

    Asks for another look when the answer is a minute old, or when something
    changed the lakehouse after it. An answer from before a change of phlo.yaml is not
    given while the host looks again, because it can be about other settings.
    """
    wanted = shown(checked(kind, details)[1])
    jobs = everything(root)
    same = [job for job in jobs if job.kind == kind and job.details == wanted]
    answer = next((job for job in same if job.state in OVER), None)
    state = helper_state(root)
    if state and answer and answer.version != state.version:
        # An upgrade can give the answer another shape, so pages do not get the old one.
        answer = None
    if any(job.state not in OVER for job in same):
        outdated = answer is not None and _settings_changed_since(root, answer.asked_at)
        return None if outdated else answer, True
    if state is None or not state.is_there:
        return answer, False
    changed = max(
        (job.finished_at for job in jobs if job.finished_at and not looks(job.kind)), default=None
    )
    if answer is not None and _settings_changed_since(root, answer.asked_at):
        # A command in a terminal leaves no job. After one that moved the tables, for
        # example, the old answer would name the place where they were.
        answer = None
    if (
        answer is not None
        and datetime.now(UTC) - answer.asked_at < _LOOK_AGAIN_AFTER
        and (changed is None or answer.asked_at > changed)
    ):
        return answer, False
    ask(root, kind, details, asked_by)
    return answer, True


def _settings_changed_since(root: Path, moment: datetime) -> bool:
    try:
        changed = datetime.fromtimestamp((root / "phlo.yaml").stat().st_mtime, UTC)
    except OSError:
        return False
    # A time that is still to come says nothing, and would hide every answer.
    return moment < changed <= datetime.now(UTC)


def recent(root: Path, limit: int = 50) -> list[Job]:
    """The newest jobs first, without the looks of open pages."""
    return [job for job in everything(root) if not looks(job.kind)][:limit]


def everything(root: Path, limit: int = 300) -> list[Job]:
    """The newest jobs first, looks included."""
    found = {path.stem: _waiting(path) for path in (root / REQUESTS).glob("[0-9a-f]*.json")}
    paths = sorted((root / RECORDS).glob("[0-9a-f]*.json"), key=_modified, reverse=True)
    found.update({path.stem: _record(path) for path in paths[:limit]})
    jobs = [job for job in found.values() if job is not None]
    return sorted(jobs, key=lambda job: job.asked_at, reverse=True)[:limit]


def latest(root: Path, kind: str, state: State) -> Job | None:
    """The newest job of a kind that ended this way."""
    return next((job for job in recent(root, 300) if (job.kind, job.state) == (kind, state)), None)


def lines(root: Path, job_id: str, last: int = 200) -> list[str]:
    """The end of what the command printed while it worked."""
    try:
        with (root / RECORDS / f"{job_id}.log").open("rb") as file:
            file.seek(0, os.SEEK_END)
            file.seek(max(0, file.tell() - 256 * 1024))
            text = file.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    # A command that fails says its answer there too. The helper takes it out of the file.
    return [line for line in text.splitlines() if not line.startswith('{"data": ')][-last:]


def _modified(path: Path) -> float:
    with contextlib.suppress(OSError):
        return path.stat().st_mtime
    return 0.0


def _record(path: Path) -> Job | None:
    with contextlib.suppress(OSError, ValidationError):
        return Job.model_validate_json(path.read_text("utf-8"))
    return None


def _waiting(path: Path) -> Job | None:
    request = read_request(path)
    if request is None:
        return None
    details: dict[str, Any] = {}
    with contextlib.suppress(ValueError):
        details = shown(checked(request.kind, request.details)[1])
    return Job.model_validate({**request.model_dump(), "details": details})


# -- answering, on the host -------------------------------------------------------


def read_request(path: Path, *, folder: int | None = None) -> Request | None:
    """A request, or None when the file is not one. A link is never followed."""
    content = read_file(path, folder=folder, limit=_MAX_REQUEST_BYTES)
    try:
        request = Request.model_validate(json.loads(content or b""))
    except ValueError:
        return None
    return request if request.id == path.stem else None


def requests(root: Path) -> Iterator[tuple[str, Request | None]]:
    """The files that wait for the host by name, the oldest request first."""
    found: list[tuple[str, Request | None]] = []
    with (
        contextlib.suppress(OSError),
        held_folder(root, REQUESTS) as (base, folder),
        os.scandir(base if folder is None else folder) as entries,
    ):
        found = [
            (entry.name, read_request(base / entry.name, folder=folder))
            for entry in entries
            if entry.name.endswith(".json")
        ]
    epoch = datetime.min.replace(tzinfo=UTC)
    yield from sorted(found, key=lambda item: item[1].asked_at if item[1] else epoch)


def stops(root: Path) -> set[str]:
    """The jobs that someone wants stopped, by id."""
    with (
        contextlib.suppress(OSError),
        held_folder(root, REQUESTS) as (base, folder),
        os.scandir(base if folder is None else folder) as entries,
    ):
        return {entry.name.removesuffix(_STOP) for entry in entries if entry.name.endswith(_STOP)}
    return set()


def forget_stop(root: Path, job_id: str) -> None:
    """Take away the word that a job is to stop."""
    discard(root, f"{job_id}{_STOP}")


def discard(root: Path, name: str) -> None:
    """Delete a request that was taken, or that is none."""
    with contextlib.suppress(OSError), held_folder(root, REQUESTS) as (base, folder):
        os.unlink(base / name, dir_fd=folder)


def ask_to_leave(root: Path, process: int) -> None:
    """Leave word for the helper that it can go. A signal would end it at once on Windows."""
    write_private(root / RECORDS / LEAVE, str(process))


def was_asked_to_leave(root: Path, process: int) -> bool:
    """Whether someone left word for this very process."""
    with contextlib.suppress(OSError):
        return (root / RECORDS / LEAVE).read_text("utf-8") == str(process)
    return False


def forget_older_looks(root: Path, job: Job) -> None:
    """Keep only the newest answer to the same look."""
    for old in everything(root):
        same = (old.kind, old.details) == (job.kind, job.details)
        if same and old.id != job.id and old.state in OVER:
            for path in (root / RECORDS).glob(f"{old.id}.*"):
                path.unlink(missing_ok=True)


def keep(root: Path, job: Job) -> None:
    """Write down how a job is going."""
    write_private(root / RECORDS / f"{job.id}.json", job.model_dump_json(indent=2))
