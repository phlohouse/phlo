"""The files people write that say how the lakehouse works and who may do what.

``phlo.yaml``, the files it includes and everything in ``access/`` are in each backup, so
that going back to one brings back the settings, roles and rules of that moment. Models and
pipelines are not: those belong in git.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.config.layout import ACCESS
from phlo.config.project_file import PROJECT_FILE, project_file_names

if TYPE_CHECKING:
    from collections.abc import Mapping


def paths(project_dir: Path) -> list[Path]:
    """The project-relative paths of the settings, sorted.

    A link is left out: what it leads to is kept somewhere else.
    """
    inside = [name for name in project_file_names(project_dir) if Path(name).parts[0] != ACCESS]
    return sorted(Path(name) for name in {*inside, ACCESS} if not (project_dir / name).is_symlink())


def held_by(evidence: Mapping[str, Any]) -> bool:
    """Whether a backup has the settings, by what it recorded about the project's files."""
    return any(
        entry.get("path") == PROJECT_FILE and entry.get("kind") == "file"
        for entry in evidence.get("paths") or []
    )


def with_later_files(project_dir: Path, evidence: dict[str, Any]) -> dict[str, Any]:
    """The same record, with the settings files that were made after it as absent.

    ``phlo.yaml`` can include a whole folder, so one that stayed would still count.
    """
    if not held_by(evidence):
        return evidence
    kept = {str(entry["path"]) for entry in evidence["paths"]}
    later = [path.as_posix() for path in paths(project_dir) if path.as_posix() not in kept]
    absent = [{"path": path, "kind": "absent"} for path in later]
    return {**evidence, "paths": [*evidence["paths"], *absent]}


def contents(project_dir: Path) -> dict[str, bytes]:
    """What each settings file holds, to see whether a restore changed them."""
    return {
        name: (project_dir / name).read_bytes()
        for name in project_file_names(project_dir)
        if (project_dir / name).is_file()
    }
