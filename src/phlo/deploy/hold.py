"""Keep new runs from starting while a deploy changes the project's code.

A deploy writes one file, the hold, into the project's ``.phlo`` folder. The
orchestrator's processes see it there (services mount the project), and so do
the commands that start runs from a terminal, which refuse until it is gone.

Such a command also locks a file of its own for as long as it lives, so a
deploy can wait for the ones that began before it. The system drops the lock
with the process, so a command that was killed is never waited for.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.process_lock import hold_lock, lock_file, lock_is_free

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

logger = get_logger(__name__)

DEPLOY_DIR = Path(".phlo") / "deploy"
_HOLD = "hold.json"
_LOCK = "deploy.lock"
_LAUNCHES = "launches"
# Locked while something reads or replaces the project's data; it ends with that process.
_PAUSE = "pause.lock"
_LOOK_AGAIN = 0.5
# Set by phlo, not a setting: what a command starts goes on under it, and deploys wait
# for that command.
_STARTED_BY_COMMAND = "UNDER_PHLO_COMMAND"


class DeployUnderWay(PhloConfigError):
    """A deploy is changing the project's code, so nothing may start on it now."""


@dataclass(frozen=True, slots=True)
class Hold:
    """The reason new runs wait, and since when."""

    id: str
    # Empty when the machine is going to sleep, which needs no run going either.
    version: str
    since: str

    @property
    def why(self) -> str:
        """Why nothing starts, to begin a sentence with."""
        if self.version:
            return f"{self.version} is being put live"
        return "This machine is going to sleep"


def deploy_dir(root: Path) -> Path:
    """The folder a project's deploys are kept in, out of git's sight."""
    folder = root / DEPLOY_DIR
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return folder


def write_file(path: Path, content: str) -> None:
    """Replace a file in one step: a reader sees the old or the new one, never half."""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def current_hold(root: Path) -> Hold | None:
    """The hold on the project's runs, or None."""
    try:
        content = (root / DEPLOY_DIR / _HOLD).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return Hold(**json.loads(content))


def place_hold(root: Path, version: str) -> Hold:
    """Keep new runs from starting."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    hold = Hold(id=uuid.uuid4().hex, version=version, since=now)
    write_file(deploy_dir(root) / _HOLD, json.dumps(asdict(hold)))
    return hold


def lift_hold(root: Path) -> None:
    """Let runs start again."""
    (root / DEPLOY_DIR / _HOLD).unlink(missing_ok=True)


@contextlib.contextmanager
def only_deploy(root: Path) -> Generator[bool]:
    """Be the project's only deploy; yields False when another one is at work."""
    with hold_lock(deploy_dir(root) / _LOCK) as mine:
        yield mine


def deploy_at_work(root: Path) -> bool:
    """Whether a deploy process is alive (a hold without one was left behind)."""
    return not lock_is_free(root / DEPLOY_DIR / _LOCK)


@contextlib.contextmanager
def starting_runs(root: Path, what: str) -> Generator[None]:
    """Hold off deploys while ``what`` runs; refuse when one is under way."""
    if os.environ.get(_STARTED_BY_COMMAND) or not (root / ".phlo").is_dir():
        yield
        return
    path = deploy_dir(root) / _LAUNCHES / f"{uuid.uuid4().hex}.txt"
    path.parent.mkdir(exist_ok=True)
    with path.open("w+", encoding="utf-8") as handle:
        try:
            handle.write(what)
            handle.flush()
            lock_file(handle)
            # Looked for after taking the lock, as a deploy places its hold before it
            # looks for locks: one of the two always sees the other.
            hold = current_hold(root)
            if hold is not None:
                raise _refusal(root, hold)
            if paused(root):
                raise DeployUnderWay(
                    message="A backup or restore is at work, so nothing new starts until it is done",
                    suggestions=["Try again in a moment"],
                )
            os.environ[_STARTED_BY_COMMAND] = "1"
            yield
        finally:
            os.environ.pop(_STARTED_BY_COMMAND, None)
            # Windows cannot remove an open file; the next deploy does.
            with contextlib.suppress(PermissionError):
                path.unlink(missing_ok=True)


def paused(root: Path) -> bool:
    """Whether a backup or restore holds off new runs now."""
    return not lock_is_free(root / DEPLOY_DIR / _PAUSE)


@contextlib.contextmanager
def no_new_runs(
    root: Path, *, wait_seconds: float, progress: Callable[[str], None]
) -> Generator[None]:
    """Hold off commands that start runs, once the ones at work have ended.

    Raises: TimeoutError when they, or a deploy, are still at work after ``wait_seconds``.
    """
    deadline = time.monotonic() + wait_seconds
    said: list[str] = []
    while True:
        with hold_lock(deploy_dir(root) / _PAUSE) as mine:
            # Looked for after taking the lock, as a command takes its own lock first
            # and then looks for this one: one of the two always sees the other.
            busy = running_commands(root) if mine else ["another backup or restore"]
            if deploy_at_work(root):
                busy.append("a deploy")
            if not busy:
                yield
                return
        if time.monotonic() > deadline:
            raise TimeoutError(
                f"still running after {wait_seconds / 60:g} minutes: {', '.join(busy)}"
            )
        if busy != said:
            progress(f"Waiting for {', '.join(busy)}")
            said = busy
        time.sleep(_LOOK_AGAIN)


def _refusal(root: Path, hold: Hold) -> DeployUnderWay:
    if not hold.version:
        return DeployUnderWay(
            message=f"{hold.why}, so nothing new starts", suggestions=["Try again in a minute"]
        )
    if deploy_at_work(root):
        return DeployUnderWay(
            message=f"{hold.why}, so nothing new starts until that is done",
            suggestions=["Try again in a moment", "See how it stands: phlo deploy --status"],
        )
    return DeployUnderWay(
        message=f"The deploy of {hold.version} stopped half-way, so nothing starts on this code",
        suggestions=["Undo it, so that jobs start again: phlo deploy --back"],
    )


def running_commands(root: Path) -> list[str]:
    """What terminals are running now that would be hurt by changing the code."""
    found = []
    for path in sorted((root / DEPLOY_DIR / _LAUNCHES).glob("*.txt")):
        try:
            with path.open("a+", encoding="utf-8") as handle:
                gone = lock_file(handle)
                handle.seek(0)
                what = handle.read().strip()
        except FileNotFoundError:
            continue
        if gone:
            with contextlib.suppress(PermissionError):
                path.unlink(missing_ok=True)
        else:
            found.append(what or "a phlo command")
    return found
