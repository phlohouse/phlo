"""Putting a new project's files into a folder that may have files of its own.

``phlo init . --force`` runs in folders that someone has worked in, such as a new
repository with a README. Nothing they wrote is lost: their README stays, their
``.gitignore`` gets phlo's lines too, and any other file phlo needs to replace is kept
beside it.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_IGNORE = ".gitignore"
_README = "README.md"


def put_project(made: Path, project_dir: Path) -> list[str]:
    """Copy the files under ``made`` to ``project_dir``: all of them or none.

    Returns what a person should know about files that were there already.
    """
    notes: list[str] = []
    undo: list[tuple[Path, bytes | None]] = []
    folders: list[Path] = []
    try:
        for folder in [made, *sorted(path for path in made.rglob("*") if path.is_dir())]:
            target = project_dir / folder.relative_to(made)
            for missing in (*reversed(target.parents), target):
                if not missing.exists():
                    missing.mkdir()
                    folders.append(missing)
        for source in sorted(path for path in made.rglob("*") if path.is_file()):
            name = source.relative_to(made)
            _put(source, project_dir / name, name.as_posix(), notes, undo)
    except BaseException:
        for path, content in reversed(undo):
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        for folder in reversed(folders):
            folder.rmdir()
        raise
    return notes


def _put(
    source: Path, target: Path, name: str, notes: list[str], undo: list[tuple[Path, bytes | None]]
) -> None:
    new = source.read_bytes()
    if not target.exists():
        undo.append((target, None))
        shutil.copyfile(source, target)
        return
    old = target.read_bytes()
    if old == new or not new:
        return
    if target.name == "__init__.py":
        return
    if name == _README:
        notes.append(f"{name}: yours stays as it is")
        return
    if target.name == _IGNORE:
        text = old.decode("utf-8")
        has = {line.strip() for line in text.splitlines()}
        lines = [line for line in new.decode("utf-8").splitlines() if line.strip() not in has]
        if lines:
            undo.append((target, old))
            start = text if not text or text.endswith("\n") else f"{text}\n"
            target.write_text(start + "\n".join(lines) + "\n", encoding="utf-8")
            notes.append(f"{name}: phlo's lines were added to yours")
        return
    kept = _free_name(target)
    undo.append((kept, None))
    kept.write_bytes(old)
    undo.append((target, old))
    target.write_bytes(new)
    notes.append(f"{name}: yours is now {kept.name}; move what you need from it")


def _free_name(path: Path) -> Path:
    """A name beside ``path`` that no file has yet."""
    kept = path.with_name(f"{path.name}.bak")
    number = 2
    while kept.exists():
        kept = path.with_name(f"{path.name}.bak{number}")
        number += 1
    return kept
