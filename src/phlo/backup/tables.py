"""Restore one table from a backup while everything else keeps running.

The backup is opened beside the project (:mod:`phlo.backup.table_copy`), its table store
writes the table to files, and the project's own store loads them and compares every
column. Nothing else in the project changes, and the copy is removed again.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from phlo.backup import engine, project_files
from phlo.backup.errors import BackupError
from phlo.backup.table_copy import EXPORTS, FOLDER
from phlo.hostjobs import steps

if TYPE_CHECKING:
    import subprocess
    from pathlib import Path

Progress = Callable[[str], None]
Run = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]

EXPORT_COMMAND = "table-export"
IMPORT_COMMAND = "table-import"
CHECK_COMMAND = "table-check"


class BackupCopy(Protocol):
    """A backup that is open beside the project."""

    root: Path

    def open(self, set_dir: Path, parts: dict[str, Any], progress: Progress) -> None:
        """Make the copy, with what holds its tables running."""
        ...

    def run(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Run a phlo command against the copy."""
        ...

    def close(self) -> None:
        """Remove the copy, and whatever an interrupted one left."""
        ...


@dataclass(frozen=True, slots=True)
class TableRestoreResult:
    """The tables that went back, each with its rows."""

    backup_id: str
    created_at: str | None
    tables: list[dict[str, Any]] = field(default_factory=list)

    @property
    def failed(self) -> list[dict[str, Any]]:
        """Those that did not."""
        return [table for table in self.tables if table["state"] != "copied"]


def recorded_tables(manifest: dict[str, Any]) -> list[str] | None:
    """The tables the backup says it has; None when it was made without that list."""
    tables = manifest.get("tables")
    return [str(name) for name in tables] if isinstance(tables, list) else None


def current_tables(run: Run) -> list[str]:
    """The tables the project has now."""
    return list(answer(run(["phlo", "backup", CHECK_COMMAND]), "list the tables")["tables"])


def check_targets(run: Run, tables: Sequence[str], as_name: str | None = None) -> dict[str, Any]:
    """Whether the project can take these tables, and how many rows each has now."""
    names = [part for table in tables for part in ("--table", table)]
    renamed = ["--as", as_name] if as_name else []
    return answer(
        run(["phlo", "backup", CHECK_COMMAND, *names, *renamed]), "look at the project's tables"
    )


def check_known(set_dir: Path, manifest: dict[str, Any], tables: Sequence[str]) -> None:
    """Refuse a table that the backup says it does not have."""
    known = recorded_tables(manifest)
    if known is not None and (missing := [name for name in tables if name not in known]):
        raise BackupError(_not_there(set_dir, missing))


def _not_there(set_dir: Path, missing: Sequence[str]) -> str:
    return (
        f"the backup has no table {', '.join(missing)}. "
        f"See which it has with: phlo backup tables {set_dir.name}"
    )


def read_set(project_dir: Path, set_dir: Path, *, containers: bool) -> dict[str, Any]:
    """The manifest of a set that is whole, and of a project of this kind."""
    verification = engine.verify_backup(set_dir)
    if not verification.ok or verification.manifest is None:
        raise BackupError(
            "the backup failed verification:\n  " + "\n  ".join(verification.problems)
        )
    manifest = verification.manifest
    if bool(manifest.get("containers", True)) != containers:
        raise BackupError(
            "this backup is of a project that "
            + ("runs without" if containers else "runs in")
            + " containers, and this one does not. Restore it in a project of its own kind."
        )
    if problem := project_files.unopenable_secrets(
        set_dir / "project", manifest["parts"]["project"], project_dir
    ):
        raise BackupError(problem)
    return manifest


@contextmanager
def _opened(
    project_dir: Path,
    set_dir: Path,
    manifest: dict[str, Any],
    copy: BackupCopy,
    progress: Progress,
) -> Generator[None]:
    with engine.project_lock(project_dir):
        copy.close()
        try:
            copy.open(set_dir, manifest["parts"], progress)
            yield
        finally:
            steps.step("Take the copy away")
            progress("Removing the copy of the backup")
            copy.close()


def list_tables(
    project_dir: Path,
    set_dir: Path,
    open_beside: Callable[[], BackupCopy],
    *,
    containers: bool,
    progress: Progress,
) -> list[str]:
    """The tables in a backup; one without a list is opened, by ``open_beside``, to look."""
    project_dir = project_dir.resolve()
    manifest = read_set(project_dir, set_dir, containers=containers)
    if (known := recorded_tables(manifest)) is not None:
        return known
    copy = open_beside()
    with _opened(project_dir, set_dir, manifest, copy, progress):
        done = copy.run(["phlo", "backup", EXPORT_COMMAND])
        return list(answer(done, "read the backup's tables")["tables"])


def restore_tables(
    project_dir: Path,
    set_dir: Path,
    tables: Sequence[str],
    copy: BackupCopy,
    run: Run,
    *,
    containers: bool,
    as_name: str | None = None,
    progress: Progress,
) -> TableRestoreResult:
    """Make each of ``tables`` what it is in the backup, or make ``as_name`` of the one.

    ``run`` runs a phlo command where the project's work runs. The table is replaced only
    once all of its rows are out of the backup.
    """
    project_dir = project_dir.resolve()
    manifest = read_set(project_dir, set_dir, containers=containers)
    check_known(set_dir, manifest, tables)
    check_targets(run, tables, as_name)
    names = [part for table in tables for part in ("--table", table)]
    with _opened(project_dir, set_dir, manifest, copy, progress):
        steps.step("Read it from the backup")
        progress(f"Reading {', '.join(tables)} from the backup")
        found = answer(
            copy.run(["phlo", "backup", EXPORT_COMMAND, *names]), "read the backup's tables"
        )
        if found["missing"]:
            raise BackupError(_not_there(set_dir, found["missing"]))
        steps.step("Write it to the lakehouse")
        progress(f"Writing {as_name or ', '.join(tables)}")
        renamed = ["--as", as_name] if as_name else []
        done = run(["phlo", "backup", IMPORT_COMMAND, *renamed])
        put = answer(done, "write the tables")
    return TableRestoreResult(
        backup_id=str(manifest["backup_id"]),
        created_at=manifest.get("created_at"),
        tables=put["tables"],
    )


def answer(done: subprocess.CompletedProcess[str], doing: str) -> dict[str, Any]:
    """What one of the commands here said, on the last line of its output.

    The start of a container can print lines before it.
    """
    lines = done.stdout.strip().splitlines()
    try:
        said = json.loads(lines[-1]) if lines else None
    except ValueError:
        said = None
    if not isinstance(said, dict) or (done.returncode != 0 and "problem" not in said):
        detail = (done.stderr.strip() or done.stdout.strip())[-2000:]
        raise BackupError(f"phlo could not {doing}" + (f":\n{detail}" if detail else ""))
    if problem := said.get("problem"):
        raise BackupError(str(problem))
    return said


__all__ = [
    "EXPORTS",
    "FOLDER",
    "BackupCopy",
    "TableRestoreResult",
    "check_known",
    "check_targets",
    "current_tables",
    "list_tables",
    "read_set",
    "recorded_tables",
    "restore_tables",
]
