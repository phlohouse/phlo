"""A lock on a file that ends with the process holding it, however that ends."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Generator
from pathlib import Path
from typing import IO


def lock_file(handle: IO[str]) -> bool:
    """Take an open file's lock without waiting. Closing the file, or its process ending, frees it."""
    if os.name == "nt":
        import msvcrt

        # Past the text, which others read while the file is locked.
        handle.seek(1_000_000)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@contextlib.contextmanager
def hold_lock(path: Path) -> Generator[bool]:
    """Hold the lock of ``path`` for the block; yields False when another process has it."""
    with path.open("a+", encoding="utf-8") as handle:
        yield lock_file(handle)


def lock_is_free(path: Path) -> bool:
    """Whether no process holds the lock of ``path`` right now."""
    if not path.exists():
        return True
    with hold_lock(path) as free:
        return free
