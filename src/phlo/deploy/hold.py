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
import uuid
from collections.abc import Generator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

logger = get_logger(__name__)

DEPLOY_DIR = Path(".phlo") / "deploy"
_HOLD = "hold.json"
_LOCK = "deploy.lock"
_LAUNCHES = "launches"
# Set by phlo, not a setting: what a command starts goes on under it, and deploys wait
# for that command.
_STARTED_BY_COMMAND = "UNDER_PHLO_COMMAND"


class DeployUnderWay(PhloConfigError):
    """A deploy is changing the project's code, so nothing may start on it now."""


@dataclass(frozen=True, slots=True)
class Hold:
    """The reason new runs wait: which version is being put live, since when."""

    id: str
    version: str
    since: str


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


def _lock(handle: IO[str]) -> bool:
    """Take a file's lock without waiting; it ends with the process."""
    if os.name == "nt":
        import msvcrt

        # Past the text, which others read while the file is locked.
        handle.seek(1_000_000)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@contextlib.contextmanager
def only_deploy(root: Path) -> Generator[bool]:
    """Be the project's only deploy; yields False when another one is at work."""
    with (deploy_dir(root) / _LOCK).open("a+", encoding="utf-8") as handle:
        yield _lock(handle)


def deploy_at_work(root: Path) -> bool:
    """Whether a deploy process is alive (a hold without one was left behind)."""
    if not (root / DEPLOY_DIR / _LOCK).exists():
        return False
    with only_deploy(root) as free:
        return not free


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
            _lock(handle)
            # Looked for after taking the lock, as a deploy places its hold before it
            # looks for locks: one of the two always sees the other.
            hold = current_hold(root)
            if hold is not None:
                raise _refusal(root, hold)
            os.environ[_STARTED_BY_COMMAND] = "1"
            yield
        finally:
            os.environ.pop(_STARTED_BY_COMMAND, None)
            # Windows cannot remove an open file; the next deploy does.
            with contextlib.suppress(PermissionError):
                path.unlink(missing_ok=True)


def _refusal(root: Path, hold: Hold) -> DeployUnderWay:
    if deploy_at_work(root):
        return DeployUnderWay(
            message=f"{hold.version} is being put live, so nothing new starts until that is done",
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
                gone = _lock(handle)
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
