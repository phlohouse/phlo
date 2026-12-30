"""Ingestion checkpoints in a file of the project, for a project without phlo-postgres.

The file is ``.phlo/state/kafka/checkpoints.sqlite``, beside the state of dlt and file
loads. The broker keeps the consumer group's position; a checkpoint only says whether a
batch was written, so a lost file means at most one batch that merges a second time.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import (
    CheckpointRecord,
    IngestionCheckpointStore,
    SourceOffsetRange,
)
from phlo.config.env import resolve_project_root

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

_COLUMNS = (
    "checkpoint_id, source_id, target_table, status, ranges, snapshot_id, "
    "release_id, idempotency_key, failure_reason, updated_at"
)
_OPEN = "status IN ('claimed', 'staged', 'failed')"
_LOCK_SECONDS = 30.0


def _record(row: tuple[Any, ...]) -> CheckpointRecord:
    checkpoint_id, source_id, target_table, status, ranges, *rest, updated_at = row
    snapshot_id, release_id, idempotency_key, failure_reason = rest
    return CheckpointRecord(
        checkpoint_id=checkpoint_id,
        source_id=source_id,
        target_table=target_table,
        status=status,
        ranges=tuple(SourceOffsetRange(**item) for item in json.loads(ranges)),
        snapshot_id=json.loads(snapshot_id) if snapshot_id is not None else None,
        release_id=release_id,
        idempotency_key=idempotency_key,
        failure_reason=failure_reason,
        updated_at=datetime.fromisoformat(updated_at),
    )


class LocalIngestionCheckpointStore(IngestionCheckpointStore):
    """Checkpoint store in one SQLite file of the project."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path

    @contextmanager
    def _transaction(self) -> Generator[sqlite3.Connection]:
        path = self._path or (
            resolve_project_root() / ".phlo" / "state" / "kafka" / "checkpoints.sqlite"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=_LOCK_SECONDS, isolation_level=None)) as db:
            # Takes the write lock first, so that two runs cannot claim one batch.
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS ingestion_checkpoints ("
                    "position INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "checkpoint_id TEXT NOT NULL UNIQUE, source_id TEXT NOT NULL, "
                    "target_table TEXT NOT NULL, status TEXT NOT NULL, ranges TEXT NOT NULL, "
                    "snapshot_id TEXT, release_id TEXT, idempotency_key TEXT UNIQUE, "
                    "failure_reason TEXT, updated_at TEXT NOT NULL)"
                )
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def _select(self, where: str, *values: Any) -> list[CheckpointRecord]:
        with self._transaction() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM ingestion_checkpoints WHERE {where}", values
            ).fetchall()
        return [_record(row) for row in rows]

    def _update(self, assignments: str, where: str, *values: Any) -> CheckpointRecord | None:
        with self._transaction() as db:
            row = db.execute(
                f"UPDATE ingestion_checkpoints SET {assignments}, updated_at = ? "
                f"WHERE checkpoint_id = ? AND {where} RETURNING {_COLUMNS}",
                (*values[:-1], datetime.now(UTC).isoformat(), values[-1]),
            ).fetchone()
        return _record(row) if row else None

    def claim(
        self,
        *,
        source_id: str,
        target_table: str,
        ranges: list[SourceOffsetRange],
        idempotency_key: str | None = None,
    ) -> CheckpointRecord:
        """Record a claim on the ranges, or return the one that has the same key."""
        with self._transaction() as db:
            row = db.execute(
                f"SELECT {_COLUMNS} FROM ingestion_checkpoints WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if row is None:
                row = db.execute(
                    "INSERT INTO ingestion_checkpoints (checkpoint_id, source_id, target_table, "
                    "status, ranges, idempotency_key, updated_at) "
                    f"VALUES (?, ?, ?, 'claimed', ?, ?, ?) RETURNING {_COLUMNS}",
                    (
                        str(uuid.uuid4()),
                        source_id,
                        target_table,
                        json.dumps([asdict(item) for item in ranges]),
                        idempotency_key,
                        datetime.now(UTC).isoformat(),
                    ),
                ).fetchone()
        return _record(row)

    def record_snapshot(
        self, *, checkpoint_id: str, snapshot_id: int | str, release_id: str | None = None
    ) -> CheckpointRecord:
        """Bind the claimed ranges to the output snapshot that represents them."""
        record = self._update(
            "status = 'staged', snapshot_id = ?, release_id = ?, failure_reason = NULL",
            _OPEN,
            json.dumps(snapshot_id),
            release_id,
            checkpoint_id,
        )
        if record is None:
            raise ValueError(
                f"Checkpoint {checkpoint_id!r} is not open; refusing to bind a snapshot."
            )
        return record

    def commit(self, *, checkpoint_id: str) -> CheckpointRecord:
        """Mark a snapshot-bound checkpoint as committed."""
        record = self._update(
            "status = 'committed'",
            "status = 'staged' AND snapshot_id IS NOT NULL",
            checkpoint_id,
        )
        if record is None:
            raise ValueError(
                f"Checkpoint {checkpoint_id!r} has no audited snapshot; refusing to commit."
            )
        return record

    def fail(self, *, checkpoint_id: str, reason: str) -> CheckpointRecord:
        """Mark a checkpoint failed while retaining its claimed ranges."""
        record = self._update("status = 'failed', failure_reason = ?", _OPEN, reason, checkpoint_id)
        if record is None:
            raise ValueError(f"Checkpoint {checkpoint_id!r} is not open; cannot mark failed.")
        return record

    def latest_committed(self, *, source_id: str, target_table: str) -> CheckpointRecord | None:
        """Return the newest committed checkpoint for one source/table pair."""
        found = self._select(
            "source_id = ? AND target_table = ? AND status = 'committed' "
            "ORDER BY updated_at DESC, position DESC LIMIT 1",
            source_id,
            target_table,
        )
        return found[0] if found else None

    def find_by_idempotency_key(self, *, idempotency_key: str) -> CheckpointRecord | None:
        """Resolve an existing claim by its deterministic idempotency key."""
        found = self._select("idempotency_key = ?", idempotency_key)
        return found[0] if found else None

    def list_open(self, *, source_id: str) -> list[CheckpointRecord]:
        """List claimed-but-uncommitted checkpoints needing reconciliation."""
        return self._select(f"source_id = ? AND {_OPEN} ORDER BY updated_at, position", source_id)
