"""The answers that phlo has, so that a text is asked about once.

An answer is kept under a hash of the text, the question and the model. The text
itself is not kept. The answer is, and it can say something about a person, so an
answer that nothing used for as long as the project keeps chats is deleted.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from phlo.asks import FOLDER

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping
    from pathlib import Path

_FILE = "answers.sqlite"
# Another way to ask gives other answers. Raise it when a prompt changes.
_ASKED_LIKE_THIS = "1"
_AT_ONCE = 500
_SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, answer TEXT, used_on TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS answers_by_use ON answers (used_on);
"""


class AnswerStore:
    """The kept answers of one project, for one question to one model."""

    def __init__(self, root: Path, *, model: str, question: str) -> None:
        self._folder = root / FOLDER
        self._about = "\n".join([_ASKED_LIKE_THIS, model, question])

    @contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self._folder / _FILE
        new = not path.exists()
        connection = sqlite3.connect(path, timeout=30, isolation_level=None)
        try:
            if new:
                path.chmod(0o600)
            connection.executescript(_SCHEMA)
            yield connection
        finally:
            connection.close()

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self._about}\n{text}".encode()).hexdigest()

    def find(self, texts: Iterable[str]) -> dict[str, str | None]:
        """The answers that are there already. None is an answer too: there is nothing to say."""
        by_key = {self._key(text): text for text in texts}
        keys, today = list(by_key), _today()
        found: dict[str, str | None] = {}
        with self._open() as db:
            for start in range(0, len(keys), _AT_ONCE):
                some = keys[start : start + _AT_ONCE]
                marks = ",".join("?" * len(some))
                rows = db.execute(
                    f"SELECT key, answer FROM answers WHERE key IN ({marks})", some
                ).fetchall()
                found |= {by_key[key]: answer for key, answer in rows}
                db.execute(
                    f"UPDATE answers SET used_on = ? WHERE key IN ({marks}) AND used_on <> ?",
                    (today, *some, today),
                )
        return found

    def keep(self, answers: Mapping[str, str | None]) -> None:
        """Keep new answers."""
        with self._open() as db:
            db.executemany(
                "INSERT OR REPLACE INTO answers VALUES (?, ?, ?)",
                [(self._key(text), answer, _today()) for text, answer in answers.items()],
            )

    def tidy(self, keep_days: int) -> None:
        """Delete the answers that nothing used for so many days."""
        before = (datetime.now(UTC) - timedelta(days=keep_days)).date().isoformat()
        if not (self._folder / _FILE).exists():
            return
        with self._open() as db:
            db.execute("DELETE FROM answers WHERE used_on < ?", (before,))


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


__all__ = ["AnswerStore"]
