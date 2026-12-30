"""Stop a backfill whose days a command starts one after the other.

Its days to come are known to that command alone, so cancelling the run of the
moment does not stop it. Whoever wants it stopped leaves a note in the project's
``.phlo/state``, and the command looks for one while it works. The command also
notes when it ends, so that nobody waits for days it did not start.
"""

from __future__ import annotations

import json
import os
import re
import signal
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

FOLDER = Path(".phlo") / "state" / "backfills"
LOOK_SECONDS = 0.5
# Runs are listed for a month, and nobody asks about an older backfill.
_KEEP_SECONDS = 32 * 86_400
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class BackfillNote:
    """What is noted of a backfill: when it was stopped, and when it last went on."""

    stopped_at: datetime | None = None
    resumed_at: datetime | None = None


def _path(project_root: Path, backfill_id: str) -> Path | None:
    return project_root / FOLDER / f"{backfill_id}.json" if _ID.fullmatch(backfill_id) else None


def _moment(value: object) -> datetime | None:
    try:
        found = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return found if found is not None and found.tzinfo is not None else None


def read_note(project_root: Path, backfill_id: str) -> BackfillNote:
    """What is noted of this backfill; nothing when the note is missing or damaged."""
    path = _path(project_root, backfill_id)
    try:
        said = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
    except (OSError, ValueError):
        said = {}
    if not isinstance(said, dict):
        return BackfillNote()
    return BackfillNote(_moment(said.get("stopped_at")), _moment(said.get("resumed_at")))


def _write(project_root: Path, backfill_id: str, note: BackfillNote) -> None:
    path = _path(project_root, backfill_id)
    if path is None:
        raise ValueError("This is no ID of a backfill.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    said = {
        name: moment.isoformat()
        for name, moment in (("stopped_at", note.stopped_at), ("resumed_at", note.resumed_at))
        if moment is not None
    }
    try:
        temporary.write_text(json.dumps(said), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    oldest = time.time() - _KEEP_SECONDS
    for other in path.parent.iterdir():
        try:
            if other.stat().st_mtime < oldest:
                other.unlink()
        except OSError:  # Another process removed it, or owns it.
            continue


def note_stop(project_root: Path, backfill_id: str) -> None:
    """Note that this backfill was stopped, and have the command behind it end."""
    resumed = read_note(project_root, backfill_id).resumed_at
    _write(project_root, backfill_id, BackfillNote(datetime.now(UTC), resumed))


def _interrupt() -> None:
    os.kill(os.getpid(), signal.SIGINT)


@contextmanager
def stoppable(
    project_root: Path,
    backfill_id: str | None,
    *,
    resumed: bool = False,
    interrupt: Callable[[], None] = _interrupt,
) -> Generator[None]:
    """Work through a backfill, which a note ends as Ctrl-C does.

    ``interrupt`` is called when somebody noted that it is to stop. The block leaves the
    note itself when it ends. ``backfill_id`` is None for a single partition.
    """
    if backfill_id is None:
        yield
        return
    if resumed:
        _noted(lambda: _write(project_root, backfill_id, BackfillNote(None, datetime.now(UTC))))
    over = threading.Event()

    def look() -> None:
        while not over.wait(LOOK_SECONDS):
            if read_note(project_root, backfill_id).stopped_at is not None:
                interrupt()
                return

    watcher = threading.Thread(target=look, name="phlo-backfill-stop", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        over.set()
        watcher.join()
        # Whatever it did not start by now, nothing starts any more.
        _noted(lambda: note_stop(project_root, backfill_id))


def _noted(write: Callable[[], None]) -> None:
    """Keep a note where that is possible; the backfill itself does not depend on it."""
    try:
        write()
    except OSError as error:
        logger.warning("backfill_note_failed", error=str(error))
