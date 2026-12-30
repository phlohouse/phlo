"""Cross-process file locks for state several phlo-dbt processes share.

Containers bind-mount the same project, so the Dagster code server, the
daemon's runs and phlo-api can touch one dbt project at once.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


@contextmanager
def exclusive_lock(path: Path) -> Generator[None, None, None]:
    """Hold an exclusive lock in a ``.lock`` file beside ``path`` for the block."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as handle:
        fd = handle.fileno()
        # fcntl is POSIX-only and msvcrt Windows-only, so import the one this OS has.
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)


__all__ = ["exclusive_lock"]
