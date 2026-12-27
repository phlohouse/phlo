"""What a change is, and where it is kept.

There are two folders, as for the requests to the host (:mod:`phlo.hostjobs.store`).
What people write is in ``.phlo/state/changes``, which the API can write. What
the host did with it is in ``.phlo/changes``, which a containerised API can only
read. The host trusts the first for nothing but the text it holds: which file it
may write is decided by :mod:`phlo.changes.model_files`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.exceptions import PhloConfigError
from phlo.hostjobs.shared_folder import held_folder, read_file
from phlo.hostjobs.store import write_private

WRITTEN = Path(".phlo") / "state" / "changes"
DONE = Path(".phlo") / "changes"
MAX_FILE_BYTES = 256 * 1024
# Descriptions of many tables can take a small file for each.
MAX_FILES = 1000
# All of a change's text: twenty of the largest files, before and after.
MAX_TEXT = 2 * 20 * MAX_FILE_BYTES
# With room for what JSON writes in two characters.
_MAX_BYTES = 24 * 1024 * 1024
_ID = re.compile(r"^[a-z0-9_-]{1,100}-[0-9]{1,9}$")

State = Literal["draft", "review", "approved", "sent_back", "live", "undone", "thrown_away"]


class ChangedFile(BaseModel):
    """One file of a change. ``before`` is None for a new one."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=1024)
    before: str | None = Field(max_length=MAX_FILE_BYTES)
    content: str = Field(max_length=MAX_FILE_BYTES)


class Asked(BaseModel):
    """Someone asked for a review."""

    by: str
    at: datetime
    digest: str


class Decision(BaseModel):
    """What a reviewer said, about exactly the text they saw."""

    by: str
    at: datetime
    digest: str
    approved: bool
    said: str | None = None


class Comment(BaseModel):
    """Something someone wrote under a change."""

    by: str
    at: datetime
    text: str


class Change(BaseModel):
    """A change as people wrote it."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=_ID.pattern)
    model: str = Field(min_length=1, max_length=512)
    # Other models whose files it changes too.
    also: list[str] = Field(default_factory=list, max_length=19)
    # What it is for, in the author's words.
    note: str = Field(default="", max_length=4000)
    by: str
    created_at: datetime
    updated_at: datetime
    files: list[ChangedFile] = Field(min_length=1, max_length=MAX_FILES)
    asked: Asked | None = None
    decision: Decision | None = None
    comments: list[Comment] = Field(default_factory=list, max_length=500)
    thrown_away_at: datetime | None = None

    @property
    def digest(self) -> str:
        """Names exactly this text, so that a try or an approval holds for no other."""
        said = [[file.path, file.content] for file in sorted(self.files, key=lambda f: f.path)]
        return hashlib.sha256(json.dumps(said).encode()).hexdigest()


class PutLive(BaseModel):
    """The host wrote a change's files. ``files`` is its own copy, to write them back from."""

    by: str
    at: datetime
    digest: str
    files: list[ChangedFile]
    # The assets that were built after it, and those that were not because they send data on.
    assets: list[str] = Field(default_factory=list)
    left_out: list[str] = Field(default_factory=list)
    build: Literal["running", "done", "failed"] = "running"
    # Why the build failed, in its own words.
    said: str | None = None
    commit: str | None = None


class Outcome(BaseModel):
    """What the host did with a change."""

    id: str
    live: PutLive
    undone: PutLive | None = None


def state_of(change: Change, outcome: Outcome | None) -> State:
    """Where a change stands."""
    if outcome is not None:
        return "undone" if outcome.undone else "live"
    if change.thrown_away_at:
        return "thrown_away"
    decision = change.decision
    if decision and decision.digest == change.digest:
        return "approved" if decision.approved else "sent_back"
    # A new text needs a new look, and the reviewer was already asked for one.
    return "review" if change.asked else "draft"


# -- what people write ----------------------------------------------------------------


def new_id(root: Path, model: str) -> str:
    """Claim the next free ``<model>-<number>``."""
    name = re.split(r"[./]", model)[-1].lower()
    slug = re.sub(r"[^a-z0-9_-]+", "_", name).strip("-_")[:100] or "model"
    folder = root / WRITTEN
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    number = 1
    while True:
        try:
            os.close(os.open(folder / f"{slug}-{number}.json", os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            number += 1
            continue
        return f"{slug}-{number}"


def write(root: Path, change: Change) -> None:
    """Keep a change as it is now."""
    write_private(root / WRITTEN / f"{change.id}.json", change.model_dump_json(indent=2))


def _read(path: Path, folder: int | None) -> Change | None:
    content = read_file(path, folder=folder, limit=_MAX_BYTES)
    try:
        change = Change.model_validate_json(content or b"")
    except ValidationError:
        # Claimed but not written yet, or not one.
        return None
    return change if change.id == path.stem else None


def find(root: Path, change_id: str) -> Change | None:
    """One change, or None."""
    if not _ID.fullmatch(change_id):
        return None
    with contextlib.suppress(OSError), held_folder(root, WRITTEN) as (base, folder):
        return _read(base / f"{change_id}.json", folder)
    return None


def get(root: Path, change_id: str) -> Change:
    """One change, or a refusal that names the ones there are."""
    change = find(root, change_id)
    if change is None:
        known = ", ".join(item.id for item in everything(root)[:20])
        raise PhloConfigError(
            message=f"There is no change called {change_id!r}",
            suggestions=[f"There are: {known}" if known else "There are no changes"],
        )
    return change


def everything(root: Path) -> list[Change]:
    """Every change, the one that was touched last first."""
    found: list[Change] = []
    with (
        contextlib.suppress(OSError),
        held_folder(root, WRITTEN) as (base, folder),
        os.scandir(base if folder is None else folder) as entries,
    ):
        found = [
            change
            for entry in entries
            if entry.name.endswith(".json")
            and (change := _read(base / entry.name, folder)) is not None
        ]
    return sorted(found, key=lambda change: change.updated_at, reverse=True)


# -- what the host did ------------------------------------------------------------------


def outcome(root: Path, change_id: str) -> Outcome | None:
    """What the host did with a change, or None when it did nothing yet."""
    with contextlib.suppress(OSError, ValidationError):
        return Outcome.model_validate_json((root / DONE / f"{change_id}.json").read_bytes())
    return None


def keep(root: Path, done: Outcome) -> None:
    """Write down what the host did."""
    write_private(root / DONE / f"{done.id}.json", done.model_dump_json(indent=2))


def now() -> datetime:
    """The time, to the second."""
    return datetime.now(UTC).replace(microsecond=0)
