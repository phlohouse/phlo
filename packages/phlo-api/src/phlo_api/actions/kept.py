"""What agents asked for, and what became of it.

One file of the project holds all of it, so every process of the API tells the same. A
request that is being carried out is touched every few seconds: one that nobody touched
for a while was cut off, which is not the same as done.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Generator, Iterable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import AwareDatetime, Field

from phlo_api.v1_contract import WireModel

FOLDER = Path(".phlo") / "state" / "agents"
_FILE = "requests.sqlite"
_ALIVE = timedelta(seconds=45)
#: How long a request waits for a person.
WAITS = timedelta(days=7)
# How long what was decided is kept.
_KEPT = timedelta(days=90)
CUT_OFF = "The API stopped while this was being done, so look whether it was."
_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
  id TEXT PRIMARY KEY, asked_by TEXT NOT NULL, key TEXT, state TEXT NOT NULL,
  asked_at TEXT NOT NULL, touched_at TEXT NOT NULL, record TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS requests_by_key ON requests (asked_by, key) WHERE key IS NOT NULL;
CREATE INDEX IF NOT EXISTS requests_by_time ON requests (state, asked_at);
"""

RequestState = Literal[
    # Nobody decided yet.
    "pending",
    "running",
    # A person has to look again before the next step.
    "paused",
    "done",
    "failed",
    "rejected",
    # A person ended it between two steps.
    "stopped",
    # Nobody decided in time.
    "expired",
]
StepState = Literal["waiting", "running", "done", "failed", "skipped"]
OPEN: frozenset[RequestState] = frozenset({"pending", "running", "paused"})


class Difference(WireModel):
    """One thing that a step changes."""

    label: str
    # None where there is nothing yet, or nothing afterwards.
    before: str | None
    after: str | None


class Gives(WireModel):
    """One thing that only the person can give when they approve, such as a password."""

    # An argument of the action, or ``argument.part`` for one of several things in it.
    name: str
    label: str
    kind: Literal["text", "link", "emails", "port", "password"]
    required: bool
    # What it starts with.
    default: str = ""
    placeholder: str = ""
    help: str | None = None
    help_url: str | None = None


class Step(WireModel):
    # Its number from 1, for a later step that uses its result.
    number: int = Field(ge=1)
    action: str
    title: str
    # What it is done to, where the arguments name it.
    target: str | None
    area: str
    arguments: dict[str, Any]
    ends: bool
    # The words to sign it with. Whoever approves it can write their own.
    sign_with: str | None
    secrets: list[Gives]
    changes: list[Difference]
    # What the action itself said that it would do.
    foretold: Any = None
    # The results of earlier steps are in its arguments, and what it says is about those.
    filled: bool = True
    # The file's text that it was written for.
    was: str | None = None
    state: StepState = "waiting"
    started_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    # The job of the lakehouse's computer that does it.
    job: str | None = None
    # What happens now, or why it did not work.
    said: str | None = None
    result: Any = None


class Request(WireModel):
    id: str
    # In the words of whoever asked: what it is, and what it is for.
    title: str
    why: str
    asked_by: str
    asked_name: str
    # The program that it came through, such as ``mcp``.
    through: str
    asked_at: AwareDatetime
    state: RequestState
    steps: list[Step]
    decided_by: str | None = None
    decided_name: str | None = None
    decided_at: AwareDatetime | None = None
    finished_at: AwareDatetime | None = None
    # What the person said, or why it ended.
    reason: str | None = None
    # It ran because the project lets it, and nobody looked.
    by_itself: bool = False
    # Someone wants it to end once the step that runs now is over.
    ends_early: bool = False
    # Whoever approved it had approved all actions of their chat, and did not see this one.
    ahead: bool = False
    # Do not stop before a step that ends something.
    run_all: bool = False
    # The API stopped between two steps, and what was approved covers the next one too.
    interrupted: bool = False
    # The request that this one takes back, and the one that takes this back.
    undoes: str | None = None
    undone_by: str | None = None

    def step(self, number: int) -> Step:
        return self.steps[number - 1]

    @property
    def next_step(self) -> Step | None:
        return next((step for step in self.steps if step.state == "waiting"), None)


class RequestStore:
    """The requests of one project."""

    def __init__(self, root: Path) -> None:
        self._folder = root / FOLDER

    @contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self._folder / _FILE
        new = not path.exists()
        db = sqlite3.connect(path, timeout=10, isolation_level=None)
        try:
            if new:
                path.chmod(0o600)
            db.row_factory = sqlite3.Row
            db.executescript(_SCHEMA)
            yield db
        finally:
            db.close()

    def add(self, request: Request, key: str | None) -> Request:
        """Keep a new request, or return the one that asked for the same before."""
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                same = self._same(db, request, key)
                if same is None:
                    self._forget(db)
                    now = _now().isoformat()
                    db.execute(
                        "INSERT INTO requests VALUES (?,?,?,?,?,?,?)",
                        (
                            request.id,
                            request.asked_by,
                            key,
                            request.state,
                            request.asked_at.isoformat(),
                            now,
                            request.model_dump_json(),
                        ),
                    )
            finally:
                db.execute("COMMIT")
        return same or request

    def _same(self, db: sqlite3.Connection, request: Request, key: str | None) -> Request | None:
        if key is not None:
            row = db.execute(
                "SELECT * FROM requests WHERE asked_by = ? AND key = ?", (request.asked_by, key)
            ).fetchone()
            if row is not None:
                return _read(row)
        waiting = db.execute(
            "SELECT * FROM requests WHERE asked_by = ? AND state = 'pending'", (request.asked_by,)
        ).fetchall()
        if request.state != "pending":
            return None
        asks = [(step.action, step.arguments) for step in request.steps]
        return next(
            (
                one
                for one in map(_read, waiting)
                if one.state == "pending"
                and [(step.action, step.arguments) for step in one.steps] == asks
            ),
            None,
        )

    def _forget(self, db: sqlite3.Connection) -> None:
        db.execute("DELETE FROM requests WHERE asked_at < ?", ((_now() - _KEPT).isoformat(),))

    def find(self, request_id: str) -> Request | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        return _read(row) if row else None

    def recent(
        self, *, asked_by: str | None = None, states: Iterable[str] = (), limit: int = 50
    ) -> list[Request]:
        """The newest first; those that wait for a person count by their own state."""
        with self._open() as db:
            rows = db.execute(
                "SELECT * FROM requests WHERE (? IS NULL OR asked_by = ?)"
                " ORDER BY asked_at DESC LIMIT 1000",
                (asked_by, asked_by),
            ).fetchall()
        wanted = set(states)
        found = [one for one in map(_read, rows) if not wanted or one.state in wanted]
        return found[:limit]

    def waiting(self, asked_by: str | None = None) -> int:
        """How many requests wait for a person."""
        return len(self.recent(asked_by=asked_by, states=("pending", "paused"), limit=1000))

    def change(
        self, request_id: str, change: Callable[[Request], None], *, only: Collection[str] = ()
    ) -> Request | None:
        """Change a request while nobody else can. None when it is in none of those states."""
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
                request = _read(row) if row else None
                if request is None or (only and request.state not in set(only)):
                    return None
                change(request)
                db.execute(
                    "UPDATE requests SET state = ?, touched_at = ?, record = ? WHERE id = ?",
                    (request.state, _now().isoformat(), request.model_dump_json(), request_id),
                )
                return request
            finally:
                db.execute("COMMIT")

    def touch(self, request_id: str) -> None:
        """Say that someone is still working on it."""
        with self._open() as db:
            db.execute(
                "UPDATE requests SET touched_at = ? WHERE id = ?", (_now().isoformat(), request_id)
            )


def _now() -> datetime:
    return datetime.now(UTC)


def _as_now(record: str) -> str:
    """The record in today's shape: an earlier phlo kept only the names of the secrets."""
    whole = json.loads(record)
    for step in whole["steps"]:
        optional = step.pop("optional", ())
        step["secrets"] = [
            {
                "name": one,
                "label": one.replace("_", " ").capitalize(),
                "kind": "password",
                "required": one not in optional,
            }
            if isinstance(one, str)
            else one
            for one in step["secrets"]
        ]
    return json.dumps(whole)


def _read(row: sqlite3.Row) -> Request:
    """A request as it is now: time alone ends some of them."""
    request = Request.model_validate_json(_as_now(row["record"]))
    touched = datetime.fromisoformat(row["touched_at"])
    if request.state == "pending" and _now() - request.asked_at > WAITS:
        request.state = "expired"
        request.finished_at = request.asked_at + WAITS
    elif request.state == "paused" and _now() - touched > WAITS:
        request.finished_at = touched + WAITS
        end(request, "stopped", None)
    elif request.state == "running" and _now() - touched > _ALIVE:
        for step in request.steps:
            if step.state == "running":
                step.state, step.said, step.finished_at = "failed", CUT_OFF, touched
        request.finished_at = touched
        end(request, "failed", None)
    return request


def end(request: Request, state: RequestState, reason: str | None) -> None:
    """Close a request. What was not done yet will not be."""
    request.state = state
    request.reason = reason or request.reason
    request.finished_at = request.finished_at or _now()
    for step in request.steps:
        if step.state == "waiting":
            step.state = "skipped"
