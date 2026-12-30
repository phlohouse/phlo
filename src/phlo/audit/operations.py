"""The log of what people and programs changed: ``.phlo/audit/operations.jsonl``.

One JSON record per line. The API, the agent tools and the command line write to
it, so every append happens under one lock that all of them take.
"""

from __future__ import annotations

import errno
import json
import os
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path


def operations_log(project_root: Path) -> Path:
    """Return where a project keeps its log of operations."""
    return project_root / ".phlo" / "audit" / "operations.jsonl"


@contextmanager
def operations_lock(audit_dir: Path) -> Generator[None]:
    """Hold the lock that every process takes before it writes to the log."""
    lock_path = audit_dir / "operations.lock"
    if os.name == "nt":
        import msvcrt

        with lock_path.open("a+b") as handle:
            while True:
                try:
                    # Keep the lock file contentless: another process holding
                    # this byte-range lock prevents even reads of the same byte.
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in {errno.EACCES, errno.EDEADLK}:
                        raise
                    time.sleep(0.05)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


def append_operation(
    path: Path, record: dict[str, Any], *, before: Callable[[Path], None] | None = None
) -> None:
    """Durably append one record. ``before`` runs under the same lock, such as to rotate."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with operations_lock(path.parent):
        if before is not None:
            before(path)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def read_operations(path: Path) -> list[dict[str, Any]]:
    """Return every record that is kept, the oldest first, with the rotated files.

    A line that is no record is kept as ``{"malformed": line}``: a log of what
    happened must not lose an entry that it cannot read.
    """
    rotated = [file for file in path.parent.glob(f"{path.name}.*") if file.suffix[1:].isdigit()]
    files = [*sorted(rotated, key=lambda file: -int(file.suffix[1:])), path]
    records: list[dict[str, Any]] = []
    for file in files:
        if not file.exists():
            continue
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                record = None
            records.append(record if isinstance(record, dict) else {"malformed": line})
    return records


__all__ = ["append_operation", "operations_lock", "operations_log", "read_operations"]
