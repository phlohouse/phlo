"""The file in which a project without containers keeps what phlo itself has to remember.

Other projects keep these records in their PostgreSQL. A project whose services
are processes on this machine need not have one, and may add or remove it at any
time, so its records are in ``.phlo/state/records.sqlite`` either way: whether
Observatory is there or not, commands, runs and the API find the same ones.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.settings import SettingsRecord, SettingsScope
from phlo.config.project import runs_without_containers
from phlo.exceptions import PhloError, PhloErrorCode
from phlo.plugins.observatory_settings import StorageUnavailableError, check_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

RECORDS = Path(".phlo") / "state" / "records.sqlite"


class ProjectRecordsUnavailable(PhloError, StorageUnavailableError):
    """The records file cannot be read or written."""


def keeps_records_in_a_file(project_root: Path) -> bool:
    """Whether this project's own records are in its folder, not in a database."""
    return runs_without_containers(project_root)


@contextmanager
def open_records(project_root: Path, schema: str) -> Generator[sqlite3.Cursor]:
    """Work on the records in one transaction, with the tables of ``schema`` there.

    One process at a time gets in, so what is read here is still true when it is
    written back. ``now()`` is the current time, as in PostgreSQL.
    """
    path = project_root / RECORDS
    connection: sqlite3.Connection | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        connection = sqlite3.connect(path, timeout=30, isolation_level=None)
        if new:
            path.chmod(0o600)
        connection.create_function("now", 0, lambda: datetime.now(UTC).isoformat())
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(schema)
        cursor = connection.cursor()
        yield cursor
        cursor.close()
        connection.execute("COMMIT")
    except (sqlite3.Error, OSError) as exc:
        raise ProjectRecordsUnavailable(
            message=f"phlo's records in {path} cannot be used: {exc}",
            code=PhloErrorCode.INFRASTRUCTURE_ERROR,
        ) from exc
    finally:
        # Closing without a commit takes the changes back.
        if connection is not None:
            connection.close()


_SETTINGS = """
CREATE TABLE IF NOT EXISTS settings (
  scope TEXT NOT NULL, namespace TEXT NOT NULL, settings TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY (scope, namespace)
)
"""


class FileSettingsStore:
    """A settings store in the project's records file."""

    def __init__(self, project_root: Path) -> None:
        self._root = project_root

    def get(self, scope: SettingsScope, namespace: str) -> SettingsRecord | None:
        """Return the stored record for a scope and namespace, or None."""
        with open_records(self._root, _SETTINGS) as cursor:
            return self._read(cursor, scope, namespace)

    def put(
        self,
        scope: SettingsScope,
        namespace: str,
        settings: dict[str, Any],
        schema: dict[str, Any] | None = None,
    ) -> SettingsRecord:
        """Validate settings against the schema when given, then store and return them."""
        check_settings(settings, schema)
        return self.mutate(scope, namespace, lambda _: settings)

    def mutate(
        self,
        scope: SettingsScope,
        namespace: str,
        mutation: Callable[[dict[str, Any] | None], dict[str, Any]],
    ) -> SettingsRecord:
        """Replace one record with what ``mutation`` makes of it, one process at a time."""
        with open_records(self._root, _SETTINGS) as cursor:
            record = self._read(cursor, scope, namespace)
            settings = mutation(record.settings if record else None)
            now = datetime.now(UTC).isoformat()
            cursor.execute(
                "INSERT OR REPLACE INTO settings VALUES (?, ?, ?, ?)",
                (scope.value, namespace, json.dumps(settings), now),
            )
            return SettingsRecord(scope, namespace, settings, now)

    @staticmethod
    def _read(
        cursor: sqlite3.Cursor, scope: SettingsScope, namespace: str
    ) -> SettingsRecord | None:
        row = cursor.execute(
            "SELECT settings, updated_at FROM settings WHERE scope = ? AND namespace = ?",
            (scope.value, namespace),
        ).fetchone()
        return SettingsRecord(scope, namespace, json.loads(row[0]), row[1]) if row else None


__all__ = [
    "RECORDS",
    "FileSettingsStore",
    "ProjectRecordsUnavailable",
    "keeps_records_in_a_file",
    "open_records",
]
