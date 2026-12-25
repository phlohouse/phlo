"""Terminals that a page opens on the lakehouse's computer: who may, and their files.

A terminal is a shell of the person who started phlo, so it is off until
``terminal.enabled`` says otherwise in phlo.yaml. A page can turn it on only while
nobody at another computer can open it (:mod:`phlo.hostjobs.reach`).

It opens no port. The API writes what someone types to a file in
``.phlo/state/host-jobs/terminals``, and the terminal's own process
(:mod:`phlo.hostjobs.terminal_process`) writes what the shell says to files in
``.phlo/host-jobs/terminals``, which a containerised API can only read.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.config.project_file import settings_or_empty
from phlo.hostjobs import store
from phlo.hostjobs.shared_folder import held_folder, read_file

ASKED = store.REQUESTS / "terminals"
SAID = store.RECORDS / "terminals"
#: What the shell said is kept in parts, and the oldest go first.
PART_BYTES = 256 * 1024
KEPT_PARTS = 8
MOST_OPEN = 8
MOST_TYPED = 64 * 1024
#: A terminal nobody looks at ends after this long, with what runs in it.
ALONE_FOR = timedelta(minutes=30)
_ID = r"^[0-9a-f]{32}$"
_ALIVE_WITHIN = timedelta(seconds=15)
_KEPT_FOR = timedelta(days=30)


class Size(BaseModel):
    """How many characters fit."""

    model_config = ConfigDict(extra="forbid")

    columns: int = Field(ge=2, le=1000)
    rows: int = Field(ge=1, le=1000)


class Opening(BaseModel):
    """What someone asked for."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_ID)
    asked_by: str = Field(max_length=256)
    asked_at: datetime
    size: Size


class Terminal(BaseModel):
    """One terminal, as its own process last wrote it down."""

    id: str
    asked_by: str
    opened_at: datetime
    seen_at: datetime
    ended_at: datetime | None = None
    # Why it ended, where the shell did not end by itself.
    said: str | None = None

    @property
    def is_open(self) -> bool:
        """A process that was cut off says nothing more, and does not say that it ended."""
        return self.ended_at is None and datetime.now(UTC) - self.seen_at < _ALIVE_WITHIN


@dataclass(frozen=True, slots=True)
class Words:
    """What the shell said from ``start``, and where the next words begin."""

    start: int
    content: bytes

    @property
    def end(self) -> int:
        """Where the next words begin."""
        return self.start + len(self.content)


def are_on(root: Path) -> bool:
    """Whether phlo.yaml lets pages open a terminal. Only exactly ``true`` does."""
    block = settings_or_empty(root).get("terminal")
    return isinstance(block, dict) and block.get("enabled") is True


# -- for the page -----------------------------------------------------------------


def ask(root: Path, asked_by: str, size: Size) -> Opening:
    """Ask the host for a terminal."""
    opening = Opening(id=uuid.uuid4().hex, asked_by=asked_by, asked_at=datetime.now(UTC), size=size)
    # Made first, so that there is a file to read from as soon as the shell starts.
    store.write_private(root / ASKED / f"{opening.id}.typed", "")
    store.write_private(root / ASKED / f"{opening.id}.json", opening.model_dump_json())
    return opening


def asked_for(root: Path, terminal_id: str) -> Opening | None:
    """An opening the host has not taken yet."""
    return _opening(root / ASKED / f"{terminal_id}.json")


def find(root: Path, terminal_id: str) -> Terminal | None:
    """One terminal, or None when there is none with this name."""
    with contextlib.suppress(OSError, ValidationError):
        text = (root / SAID / f"{terminal_id}.json").read_text("utf-8")
        return Terminal.model_validate_json(text)
    return None


def everything(root: Path) -> list[Terminal]:
    """All of them, the newest first."""
    found = (find(root, path.stem) for path in (root / SAID).glob("[0-9a-f]*.json"))
    return sorted(filter(None, found), key=lambda one: one.opened_at, reverse=True)


def tell(root: Path, terminal_id: str, **what: object) -> None:
    """Pass something on to a terminal: ``typed`` text, a new ``size``, ``here`` or ``close``."""
    line = json.dumps(what, separators=(",", ":")).encode() + b"\n"
    flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    handle = os.open(root / ASKED / f"{terminal_id}.typed", flags)
    try:
        os.write(handle, line)
    finally:
        os.close(handle)


def part(root: Path, terminal_id: str, number: int) -> Path:
    """The file with the ``number``-th part of what a shell said."""
    return root / SAID / f"{terminal_id}.{number}.out"


def _parts(root: Path, terminal_id: str) -> list[int]:
    return sorted(
        int(path.name.split(".")[1]) for path in (root / SAID).glob(f"{terminal_id}.*.out")
    )


def said_so_far(root: Path, terminal_id: str) -> int:
    """Where the next words of a shell begin."""
    with contextlib.suppress(OSError, IndexError):
        last = _parts(root, terminal_id)[-1]
        return last * PART_BYTES + part(root, terminal_id, last).stat().st_size
    return 0


def listen(root: Path, terminal_id: str, start: int) -> Words:
    """What the shell said from ``start``, or from the oldest that is still there."""
    kept = _parts(root, terminal_id)
    if not kept:
        return Words(start, b"")
    number, offset = divmod(max(start, 0), PART_BYTES)
    if number < kept[0]:
        number, offset = kept[0], 0
    if number > kept[-1]:
        return Words(start, b"")
    content = b""
    with contextlib.suppress(OSError), part(root, terminal_id, number).open("rb") as file:
        file.seek(offset)
        content = file.read()
    return Words(number * PART_BYTES + offset, content)


# -- for the host -----------------------------------------------------------------


def openings(root: Path) -> Iterator[Opening]:
    """What waits for the host, taken away as it is read."""
    with (
        contextlib.suppress(OSError),
        held_folder(root, ASKED) as (base, folder),
        os.scandir(base if folder is None else folder) as entries,
    ):
        for entry in entries:
            if not entry.name.endswith(".json") or entry.name.startswith("."):
                continue
            opening = _opening(base / entry.name, folder=folder)
            os.unlink(base / entry.name, dir_fd=folder)
            if opening is not None:
                yield opening


def keep(root: Path, terminal: Terminal) -> None:
    """Write down how a terminal is."""
    store.write_private(root / SAID / f"{terminal.id}.json", terminal.model_dump_json(indent=2))


def startup_folder(root: Path, terminal_id: str) -> Path:
    """Where the startup files of one shell are."""
    return root / SAID / f"{terminal_id}.start"


def forget(root: Path, terminal_id: str) -> None:
    """Delete what was typed and said. That it was open, and for whom, stays."""
    shutil.rmtree(startup_folder(root, terminal_id), ignore_errors=True)
    for path in (root / SAID).glob(f"{terminal_id}.*.out"):
        path.unlink(missing_ok=True)
    with contextlib.suppress(OSError), held_folder(root, ASKED) as (base, folder):
        os.unlink(base / f"{terminal_id}.typed", dir_fd=folder)


def tidy(root: Path) -> None:
    """Delete what ended terminals left, and the records of old ones."""
    for terminal in everything(root):
        if terminal.is_open:
            continue
        forget(root, terminal.id)
        if datetime.now(UTC) - terminal.opened_at > _KEPT_FOR:
            (root / SAID / f"{terminal.id}.json").unlink(missing_ok=True)


def _opening(path: Path, *, folder: int | None = None) -> Opening | None:
    try:
        opening = Opening.model_validate_json(read_file(path, folder=folder, limit=4096) or b"")
    except ValidationError:
        return None
    return opening if opening.id == path.stem else None
