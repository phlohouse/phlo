"""A copy of the project's files with a change in it, so that a try leaves the real ones alone."""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.changes.model_files import checked_path, prepare
from phlo.config.project_file import PROJECT_FILE, project_file_names
from phlo.config.workspace_files import WORKSPACE_FILE, workspace_file_names
from phlo.project_layout import DOMAINS

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

    from phlo.changes.records import Change

_LEFT_BEHIND = shutil.ignore_patterns("__pycache__", ".git", "node_modules", ".venv")


@contextlib.contextmanager
def with_change(root: Path, change: Change) -> Generator[Path]:
    """The project with ``change`` in it, in a folder that is gone afterwards.

    Only ``domains/`` and the top folders that the change touches or that hold settings are
    copied, since settings are not read through a link that leads out of the project. The rest are
    links, so the data, the secrets and the records of the project are its own.
    """
    root = root.resolve()
    for file in change.files:
        checked_path(root, file.path)
    changed = (file.path for file in change.files)
    # The project's code reads the files beside it, which a link would lead back to the real ones.
    copied = {DOMAINS, *(Path(name).parts[0] for name in [*_settings(root), *changed])}
    scratch = Path(tempfile.mkdtemp(prefix="phlo-change-")).resolve()
    try:
        for entry in root.iterdir():
            if entry.name in copied and entry.is_dir():
                shutil.copytree(entry, scratch / entry.name, symlinks=True, ignore=_LEFT_BEHIND)
            elif entry.name in copied:
                shutil.copy2(entry, scratch / entry.name)
            else:
                (scratch / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
        prepare(scratch, [file.path for file in change.files])
        for file in change.files:
            target = scratch / file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(file.content.encode("utf-8"))
        yield scratch
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _settings(root: Path) -> list[str]:
    """The files besides the main ones that ``phlo.yaml`` and ``phlo.toml`` are split into."""
    names = [*project_file_names(root), *workspace_file_names(root)]
    return [name for name in names if name not in (PROJECT_FILE, WORKSPACE_FILE)]


def environment(root: Path, copy: Path, env: Mapping[str, str]) -> dict[str, str]:
    """``env`` for a process in the copy: what points into the project points into the copy."""
    root = root.resolve()

    def moved(part: str) -> str:
        if part == str(root):
            return str(copy)
        inside = part.removeprefix(f"{root}{os.sep}")
        return str(copy / inside) if inside != part else part

    changed = {
        name: os.pathsep.join(moved(part) for part in value.split(os.pathsep))
        for name, value in env.items()
        if str(root) in value
    }
    return {**env, **changed, "PHLO_PROJECT_PATH": str(copy)}
