"""Every question to the model: who asked, which model answered, and what it was shown.

A question is worked on behind the page, which looks here for how far it is. So
that any process of the API can tell, all of it goes through this one file, and a
question that nobody has worked on for a while counts as cut off.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

AskState = Literal[
    "working",
    "done",
    "failed",
    "stopped",
    # The API stopped before the end of an answer in a chat, which another answer goes on from.
    "cut_off",
]
FOLDER = Path(".phlo") / "state" / "assistant"
_FILE = "asks.sqlite"
# Whoever works on a question says so more often than this.
_ALIVE = timedelta(seconds=45)
_CUT_OFF = "The API stopped while the model was answering. Ask again."
_SCHEMA = """
CREATE TABLE IF NOT EXISTS asks (
  id TEXT PRIMARY KEY, env TEXT NOT NULL, kind TEXT NOT NULL,
  person TEXT NOT NULL, role TEXT, chat TEXT, given TEXT NOT NULL,
  asked_at TEXT NOT NULL, touched_at TEXT NOT NULL, finished_at TEXT,
  state TEXT NOT NULL, stop INTEGER NOT NULL DEFAULT 0,
  provider TEXT NOT NULL, model TEXT NOT NULL,
  sent TEXT NOT NULL DEFAULT '[]', shown TEXT NOT NULL DEFAULT '[]',
  read INTEGER NOT NULL DEFAULT 0, wrote INTEGER NOT NULL DEFAULT 0,
  doing TEXT, said TEXT NOT NULL DEFAULT '', result TEXT, why TEXT
);
CREATE INDEX IF NOT EXISTS asks_by_time ON asks (asked_at);
CREATE INDEX IF NOT EXISTS asks_by_chat ON asks (chat, asked_at);
CREATE TABLE IF NOT EXISTS settled (
  ask TEXT NOT NULL, item TEXT NOT NULL, change TEXT, PRIMARY KEY (ask, item)
);
"""


@dataclass(frozen=True)
class Ask:
    """One question, as it is now."""

    id: str
    env: str
    kind: str
    person: str
    role: str | None
    # The chat that it is a part of.
    chat: str | None
    given: dict[str, Any]
    asked_at: datetime
    finished_at: datetime | None
    state: AskState
    provider: str
    model: str
    # Each request to the model, as it went out.
    sent: list[Any]
    # What kinds of things the model saw, in words.
    shown: list[str]
    read: int
    wrote: int
    # What is happening now.
    doing: str | None
    # The answer in words, as far as it is.
    said: str
    result: dict[str, Any] | None
    why: str | None


@dataclass(frozen=True)
class Use:
    """What was asked in a month."""

    tokens: int
    asks: int
    people: int


@dataclass(frozen=True)
class Chat:
    """A chat, by its first question."""

    id: str
    title: str
    last_at: datetime


class AskStore:
    """The questions of one project."""

    def __init__(self, root: Path) -> None:
        self._folder = root / FOLDER

    @contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self._folder / _FILE
        new = not path.exists()
        connection = sqlite3.connect(path, timeout=10, isolation_level=None)
        try:
            if new:
                path.chmod(0o600)
            connection.row_factory = sqlite3.Row
            connection.executescript(_SCHEMA)
            yield connection
        finally:
            connection.close()

    def begin(
        self,
        *,
        env: str,
        kind: str,
        person: str,
        role: str | None,
        chat: str | None,
        given: Mapping[str, Any],
        provider: str,
        model: str,
        ask: str | None = None,
    ) -> str:
        """Write down a new question, and return its id, which is ``ask`` when that is given."""
        ask, now = ask or uuid4().hex, _now()
        with self._open() as db:
            db.execute(
                "INSERT INTO asks (id, env, kind, person, role, chat, given, asked_at, touched_at,"
                " state, provider, model) VALUES (?,?,?,?,?,?,?,?,?,'working',?,?)",
                (
                    ask,
                    env,
                    kind,
                    person,
                    role,
                    chat,
                    json.dumps(given),
                    now,
                    now,
                    provider,
                    model,
                ),
            )
        return ask

    def tell(self, ask: str, **now: Any) -> bool:
        """Write down how far a question is. False when someone stopped it."""
        values = {"touched_at": _now(), **{key: _kept(value) for key, value in now.items()}}
        columns = ", ".join(f"{key} = ?" for key in values)
        with self._open() as db:
            row = db.execute("SELECT stop FROM asks WHERE id = ?", (ask,)).fetchone()
            if row is None or row["stop"]:
                return False
            db.execute(
                f"UPDATE asks SET {columns} WHERE id = ? AND state = 'working'",
                (*values.values(), ask),
            )
        return True

    def end(self, ask: str, state: AskState, **last: Any) -> None:
        """Write down how a question ended."""
        values = {"state": state, "finished_at": _now(), "doing": None}
        values |= {key: _kept(value) for key, value in last.items()}
        columns = ", ".join(f"{key} = ?" for key in values)
        with self._open() as db:
            db.execute(
                f"UPDATE asks SET {columns} WHERE id = ? AND state = 'working'",
                (*values.values(), ask),
            )

    def cut_off(self, ask: str, **last: Any) -> None:
        """Write down that the API stops before a question is answered."""
        with self._open() as db:
            row = db.execute("SELECT kind, stop FROM asks WHERE id = ?", (ask,)).fetchone()
        if row is not None:
            state, why = _cut(row["kind"], stopped=bool(row["stop"]))
            self.end(ask, state, why=why, **last)

    def change_offer(self, ask: str, number: int, field: str, was: Any, now: Any) -> bool:
        """Write down what became of something an answer offered. False when it says otherwise."""
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT result FROM asks WHERE id = ?", (ask,)).fetchone()
            result = json.loads(row["result"]) if row and row["result"] else {}
            offers = result.get("offers", [])
            fits = number < len(offers) and offers[number].get(field) == was
            if fits:
                offers[number][field] = now
                db.execute("UPDATE asks SET result = ? WHERE id = ?", (json.dumps(result), ask))
            db.execute("COMMIT")
        return fits

    def stop(self, ask: str) -> None:
        """Ask whoever works on it to stop."""
        with self._open() as db:
            db.execute(
                "UPDATE asks SET stop = 1,"
                " state = CASE state WHEN 'cut_off' THEN 'stopped' ELSE state END"
                " WHERE id = ? AND state IN ('working', 'cut_off')",
                (ask,),
            )

    def find(self, ask: str, person: str | None) -> Ask | None:
        """One question of ``person``, or of anybody with None."""
        with self._open() as db:
            row = db.execute(
                "SELECT * FROM asks WHERE id = ? AND (? IS NULL OR person = ?)",
                (ask, person, person),
            ).fetchone()
        return _ask(row) if row else None

    def last_try(self, provider: str, model: str) -> Ask | None:
        """The newest answer of this model, or how trying its connection went."""
        with self._open() as db:
            row = db.execute(
                "SELECT * FROM asks WHERE provider = ? AND model = ?"
                " AND (state = 'done' OR (kind = 'test' AND state = 'failed'))"
                " ORDER BY finished_at DESC LIMIT 1",
                (provider, model),
            ).fetchone()
        return _ask(row) if row else None

    def recent(self, env: str, limit: int) -> list[Ask]:
        """What everybody asked, the newest first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT * FROM asks WHERE env = ? ORDER BY asked_at DESC LIMIT ?", (env, limit)
            ).fetchall()
        return [_ask(row) for row in rows]

    def working(self, person: str) -> int:
        """How many questions of ``person`` are being worked on."""
        with self._open() as db:
            return db.execute(
                "SELECT count(*) FROM asks WHERE person = ? AND state = 'working'"
                " AND touched_at > ?",
                (person, (datetime.now(UTC) - _ALIVE).isoformat()),
            ).fetchone()[0]

    def used_since(self, since: datetime) -> Use:
        """What was asked since a moment. Trying the connection counts for its tokens only."""
        with self._open() as db:
            row = db.execute(
                "SELECT coalesce(sum(read + wrote), 0) AS tokens,"
                " count(CASE WHEN kind <> 'test' THEN 1 END) AS asks,"
                " count(DISTINCT CASE WHEN kind <> 'test' THEN person END) AS people"
                " FROM asks WHERE asked_at >= ?",
                (since.astimezone(UTC).isoformat(),),
            ).fetchone()
        return Use(row["tokens"], row["asks"], row["people"])

    def answer_seconds(self, since: datetime) -> float | None:
        """How long the middle one of the answers took."""
        with self._open() as db:
            rows = db.execute(
                "SELECT asked_at, finished_at FROM asks WHERE state = 'done' AND asked_at >= ?"
                " ORDER BY asked_at DESC LIMIT 101",
                (since.astimezone(UTC).isoformat(),),
            ).fetchall()
        took = sorted(
            (_at(row["finished_at"]) - _at(row["asked_at"])).total_seconds() for row in rows
        )
        return took[len(took) // 2] if took else None

    # -- suggestions ---------------------------------------------------------------------

    def suggestions(
        self, person: str, env: str, kind: str, asset_id: str | None, limit: int
    ) -> list[Ask]:
        """Someone's questions of one kind that have an answer, or part of one, the newest first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT * FROM asks WHERE person = ? AND env = ? AND kind = ?"
                " AND (? IS NULL OR json_extract(given, '$.asset_id') = ?)"
                " AND (result IS NOT NULL OR (state = 'working' AND NOT stop))"
                " ORDER BY asked_at DESC LIMIT ?",
                (person, env, kind, asset_id, asset_id, limit),
            ).fetchall()
        # Someone stopped it, and whoever works on it has not noticed yet.
        return [
            replace(ask, state="stopped", doing=None)
            if row["stop"] and ask.state == "working"
            else ask
            for row, ask in ((row, _ask(row)) for row in rows)
        ]

    def settle(self, ask: str, items: Sequence[str], change: str | None) -> None:
        """Write down which change these suggestions became, or that they are not wanted."""
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            db.executemany(
                "INSERT INTO settled (ask, item, change) VALUES (?, ?, ?)"
                " ON CONFLICT (ask, item) DO UPDATE SET change = excluded.change",
                [(ask, item, change) for item in items],
            )
            db.execute("COMMIT")

    def settled(self, ask: str) -> dict[str, str | None]:
        """What became of the suggestions of one answer: a change, or None when unwanted."""
        with self._open() as db:
            rows = db.execute("SELECT item, change FROM settled WHERE ask = ?", (ask,)).fetchall()
        return {row["item"]: row["change"] for row in rows}

    # -- chats ---------------------------------------------------------------------------

    def chats(self, person: str, env: str, limit: int) -> list[Chat]:
        """Someone's chats, the one they last wrote in first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT chat, max(asked_at) AS last_at, (SELECT given FROM asks AS first"
                " WHERE first.chat = asks.chat ORDER BY asked_at LIMIT 1) AS given"
                " FROM asks WHERE person = ? AND env = ? AND chat IS NOT NULL"
                " GROUP BY chat ORDER BY last_at DESC LIMIT ?",
                (person, env, limit),
            ).fetchall()
        return [
            Chat(
                row["chat"],
                str(json.loads(row["given"]).get("text", ""))[:200],
                _at(row["last_at"]),
            )
            for row in rows
        ]

    def chat(self, chat: str, person: str) -> list[Ask]:
        """The questions of one chat, in order."""
        with self._open() as db:
            rows = db.execute(
                "SELECT * FROM asks WHERE chat = ? AND person = ? ORDER BY asked_at",
                (chat, person),
            ).fetchall()
        return [_ask(row) for row in rows]

    def forget_chat(self, chat: str, person: str) -> bool:
        """Take a chat out of someone's list. The record of who asked what stays."""
        with self._open() as db:
            done = db.execute(
                "UPDATE asks SET chat = NULL WHERE chat = ? AND person = ?",
                (chat, person),
            )
            return done.rowcount > 0

    def tidy(self, keep_days: int) -> None:
        """Delete what is older than the project keeps it. The count of this month stays right."""
        now = datetime.now(UTC)
        before = min(now - timedelta(days=keep_days), month_start(now)).isoformat()
        words = (now - timedelta(days=keep_days)).isoformat()
        if not (self._folder / _FILE).exists():
            return
        with self._open() as db:
            db.execute("DELETE FROM asks WHERE asked_at < ?", (before,))
            db.execute(
                "UPDATE asks SET given = '{}', sent = '[]', said = '', result = NULL, chat = NULL"
                " WHERE asked_at < ?",
                (words,),
            )
            db.execute(
                "DELETE FROM settled WHERE ask NOT IN (SELECT id FROM asks WHERE result IS NOT NULL)"
                " AND ask NOT IN (SELECT id FROM asks WHERE state = 'working')"
            )


def month_start(at: datetime) -> datetime:
    """When the month of ``at`` began."""
    return at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _kept(value: Any) -> Any:
    return json.dumps(value, default=str) if isinstance(value, (dict, list)) else value


def _cut(kind: str, *, stopped: bool) -> tuple[AskState, str | None]:
    """What a question is once the API stopped while it was being answered."""
    if stopped:
        return "stopped", None
    return ("cut_off", None) if kind == "chat" else ("failed", _CUT_OFF)


def _ask(row: sqlite3.Row) -> Ask:
    state, why = row["state"], row["why"]
    if state == "working" and datetime.now(UTC) - _at(row["touched_at"]) > _ALIVE:
        state, why = _cut(row["kind"], stopped=bool(row["stop"]))
    return Ask(
        **{key: row[key] for key in ("id", "env", "kind", "person", "role", "chat", "provider")},
        **{key: row[key] for key in ("model", "read", "wrote", "doing", "said")},
        given=json.loads(row["given"]),
        sent=json.loads(row["sent"]),
        shown=json.loads(row["shown"]),
        result=json.loads(row["result"]) if row["result"] else None,
        asked_at=_at(row["asked_at"]),
        finished_at=_at(row["finished_at"]) if row["finished_at"] else None,
        state=state,
        why=why,
    )
