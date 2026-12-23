#!/usr/bin/env python3
"""Remove restored bytecode whose source is not installed, and the folders it leaves empty.

A cache from an older lock file can hold a package that is gone since. Its leftover
folder would still import, as an empty namespace package, so code that asks whether an
optional package is installed would get the wrong answer.
"""

from __future__ import annotations

import sys
from pathlib import Path


def source(bytecode: Path) -> Path:
    """Return the file ``bytecode`` was made from; pytest adds its own suffix to some."""
    name = bytecode.name.split(f".{sys.implementation.cache_tag}")[0]
    return bytecode.parent.with_name(f"{name}.py")


def prune(root: Path) -> int:
    """Delete orphaned bytecode under ``root`` and return how many files went."""
    orphans = [path for path in root.rglob("__pycache__/*.pyc") if not source(path).exists()]
    for path in orphans:
        path.unlink()
        folder = path.parent
        while folder != root and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    return len(orphans)


if __name__ == "__main__":
    print(f"Removed {sum(prune(Path(root)) for root in sys.argv[1:])} orphaned bytecode files")
