"""Reading folders that a container can write to, without being led elsewhere.

A container that can write to a folder can put a link in its place, or in place
of a file in it. With a link the host would read, and delete, files of the
container's choosing.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator

_NO_LINKS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)


@contextlib.contextmanager
def held_folder(root: Path, relative: Path) -> Generator[tuple[Path, int | None]]:
    """Hold ``relative`` under ``root`` open, so that nobody can swap it for another.

    Gives the path to put before a file's name, and the folder to open it in.
    Raises ``OSError`` when a part of the way there is a link.
    """
    if os.open not in os.supports_dir_fd:
        at = root
        for part in relative.parts:
            at = at / part
            if at.is_symlink() or at.is_junction():
                raise NotADirectoryError(at)
        yield at, None
        return
    handle = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in relative.parts:
            inner = os.open(part, _NO_LINKS | os.O_DIRECTORY, dir_fd=handle)
            os.close(handle)
            handle = inner
        yield Path(), handle
    finally:
        os.close(handle)


def read_file(path: Path, *, folder: int | None = None, limit: int) -> bytes | None:
    """A file of at most ``limit`` bytes, or None. A link is never followed."""
    try:
        with os.fdopen(os.open(path, _NO_LINKS, dir_fd=folder), "rb") as file:
            content = file.read(limit + 1)
    except OSError:
        return None
    return content if len(content) <= limit else None
