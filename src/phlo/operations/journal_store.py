"""Durable, cross-process operation journal stores (ADR 0049 §1).

:class:`FileOperationJournalStore` persists one JSON record per operation
under a configured directory using atomic rename, so the advertised
exactly-once contract holds across CLI processes and restarts.
"""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from types import ModuleType

try:  # POSIX-only; Windows raises ImportError at import time.
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - exercised by simulating Windows
    fcntl: ModuleType | None = None
else:
    fcntl = _fcntl

try:  # Windows-only; POSIX raises ImportError at import time.
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - exercised by simulating Windows
    msvcrt: ModuleType | None = None
else:
    msvcrt = _msvcrt

from phlo.config.process import get_process_settings
from phlo.operations.journal import (
    OperationJournalEntry,
    OperationJournalState,
    claims_conflict,
    expire_claim,
    new_claim,
    transition_entry,
)

_MSVCRT_LOCK_SIZE = 1


def project_journal_directory() -> Path | None:
    """Return where this project keeps its operation journal, or None outside a project.

    ``PHLO_OPERATIONS_JOURNAL_DIR`` names it; an initialised project otherwise
    keeps it in ``.phlo/operations-journal``, which the host and the
    containers both write to.
    """
    settings = get_process_settings()
    if settings.phlo_operations_journal_dir:
        return Path(settings.phlo_operations_journal_dir)
    phlo_dir = Path(settings.get("PHLO_PROJECT_PATH") or ".") / ".phlo"
    return phlo_dir / "operations-journal" if phlo_dir.is_dir() else None


def _lock_exclusive(lock_file: Any) -> None:
    """Acquire an exclusive cross-process lock (POSIX ``flock``, else ``msvcrt``)."""
    if fcntl is not None:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        return
    if msvcrt is not None:
        # ``msvcrt.locking`` locks a byte range, so the lock file must hold at
        # least one byte; ``a+`` creates it empty on first use.
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() < _MSVCRT_LOCK_SIZE:
            lock_file.write("\0" * (_MSVCRT_LOCK_SIZE - lock_file.tell()))
            lock_file.flush()
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, _MSVCRT_LOCK_SIZE)
        return
    # No OS lock primitive available: proceed unlocked so imports and single-
    # process use keep working; atomic rename still prevents torn records.


def _unlock_exclusive(lock_file: Any) -> None:
    """Release a lock acquired by :func:`_lock_exclusive`."""
    if fcntl is not None:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        return
    if msvcrt is not None:
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, _MSVCRT_LOCK_SIZE)


class FileOperationJournalStore:
    """A durable operation journal persisted under a directory.

    Records are written atomically (temporary file + rename) so a crashed
    writer never leaves a torn record. ``claim`` refuses an existing active
    claim for the same ``(action, target)``, matching the core contract, and
    refuses to re-claim an operation that already exists. Records survive the
    process, making replay and exactly-once behaviour hold across restarts.
    """

    def __init__(self, directory: str | os.PathLike[str]) -> None:
        self._directory = Path(directory)
        self._directory.mkdir(parents=True, exist_ok=True)
        self._lock_path = self._directory / ".operation-journal.lock"

    # -- paths -------------------------------------------------------------

    def _path(self, operation_id: str) -> Path:
        return self._directory / f"{self._safe_name(operation_id)}.json"

    @staticmethod
    def _safe_name(operation_id: str) -> str:
        """Map an operation id to a single, flat, filesystem-safe filename segment.

        Operation ids embed the absolute restore/upgrade ``target_id`` (which
        contains ``/``) and the ``:`` separators (which many platforms treat as
        path separators in globbing). Collapse every non-portable character to
        ``_``so a durable record is one flat file and reads back deterministically.
        Lossy mappings carry a digest suffix so ``feature/orders`` and
        ``feature_orders`` cannot converge on the same file.
        """
        safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in operation_id)
        if safe != operation_id:
            safe = f"{safe}__{hashlib.sha256(operation_id.encode()).hexdigest()[:8]}"
        return safe

    # -- protocol ----------------------------------------------------------

    def claim(self, entry: OperationJournalEntry) -> bool:
        # An atomic rename prevents torn records, but it does not make the
        # read/check/write claim sequence atomic. Serialize that sequence
        # across CLI processes so only one active claim can own a target.
        entry = new_claim(entry)
        with self._locked():
            if self._path(entry.operation_id).exists():
                return False
            for record in self._iter_records():
                record["state"] = OperationJournalState(record["state"])
                previous = OperationJournalEntry(**record)
                current = expire_claim(previous)
                if current != previous:
                    self._write_atomic(current)
                if claims_conflict(current, entry):
                    return False
            self._write_atomic(entry)
            return True

    def compare_and_set(
        self,
        operation_id: str,
        expected: OperationJournalState,
        state: OperationJournalState,
        result: dict[str, Any] | None = None,
    ) -> bool:
        with self._locked():
            path = self._path(operation_id)
            if not path.is_file():
                return False
            record = json.loads(path.read_text(encoding="utf-8"))
            record["state"] = OperationJournalState(record["state"])
            entry = OperationJournalEntry(**record)
            if entry.state is not expected:
                return False
            self._write_atomic(transition_entry(entry, state, result))
            return True

    def read(self, operation_id: str) -> OperationJournalEntry | None:
        with self._locked():
            path = self._path(operation_id)
            if not path.is_file():
                return None
            record = json.loads(path.read_text(encoding="utf-8"))
        return OperationJournalEntry(
            operation_id=str(record["operation_id"]),
            subject=str(record["subject"]),
            action=str(record["action"]),
            target=str(record["target"]),
            plan_token=str(record["plan_token"]),
            state=OperationJournalState(str(record["state"])),
            claim_expiry=str(record.get("claim_expiry") or ""),
            result=record.get("result"),
            observation_time=str(record.get("observation_time") or ""),
        )

    # -- helpers -----------------------------------------------------------

    @contextmanager
    def _locked(self) -> Any:
        """Hold the journal-wide advisory lock for a state transition."""
        with self._lock_path.open("a+", encoding="utf-8") as lock_file:
            _lock_exclusive(lock_file)
            try:
                yield
            finally:
                _unlock_exclusive(lock_file)

    def _iter_records(self) -> Any:
        for path in sorted(self._directory.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            # Only journal records count toward the active-claim scan; a
            # stray JSON file in the directory must not break claiming.
            if isinstance(record, dict) and {"action", "state", "target"} <= record.keys():
                yield record

    def _write_atomic(self, entry: OperationJournalEntry) -> None:
        self._write_json_atomic(self._path(entry.operation_id), entry.to_dict())

    def _write_json_atomic(self, path: Path, record: dict[str, Any]) -> None:
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(record, sort_keys=True, separators=(",", ":")), encoding="utf-8"
        )
        temporary.replace(path)


__all__ = ["FileOperationJournalStore"]
