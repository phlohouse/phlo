"""Mark a folder in ``.phlo`` whose contents phlo downloads again when they are gone.

The mark is the CACHEDIR.TAG file that ``tar``, ``rsync`` and backup tools
already know (https://bford.info/cachedir/), so phlo's backups and people's own
leave the folder out without a list of names.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

TAG = "CACHEDIR.TAG"
# The first line is fixed by the convention; tools check it.
_CONTENT = (
    "Signature: 8a477f597d28d172789f06886806bc55\n"
    "# phlo downloads the contents of this folder again when they are missing.\n"
)


def mark_cache(folder: Path) -> Path:
    """Create ``folder`` when needed, mark it as a cache and return it."""
    tag = folder / TAG
    if not tag.exists():
        folder.mkdir(parents=True, exist_ok=True)
        tag.write_text(_CONTENT, encoding="utf-8")
    return folder


def is_cache(folder: Path) -> bool:
    """Whether ``folder`` is marked as a cache."""
    return (folder / TAG).is_file()
