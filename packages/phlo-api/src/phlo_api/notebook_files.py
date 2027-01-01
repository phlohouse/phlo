"""Read and write project notebooks as plain ``.ipynb`` files.

Notebooks live under ``<project>/notebooks``. They are standard nbformat 4
documents so they open in JupyterLab and VS Code. phlo keeps its own cell
details (SQL engine, result name) in ``metadata.phlo`` and never writes
outputs, so diffs stay readable and results never land in git.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

from croniter import croniter

NOTEBOOK_DIR = "notebooks"
MAX_NOTEBOOK_BYTES = 2 * 1024 * 1024
MAX_NOTEBOOKS = 500
CellKind = Literal["markdown", "python", "sql"]
# "lakehouse" runs on a query engine's read-only path: the cell's ``query_engine``
# when it names one, else whichever engine the project selects. "trino" is what
# files saved before engines were selectable say; it is read as it is (a
# schedule's signature covers it) and means the same as "lakehouse".
# "duckdb" runs in the kernel on the notebook's own results.
SqlEngine = Literal["lakehouse", "trino", "duckdb"]
QUERY_ENGINE_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
ROLE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@ -]{0,127}$")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
_WRITE_LOCK = threading.Lock()

_fcntl: Any = None
with suppress(ImportError):  # Windows: the in-process lock still serialises saves.
    import fcntl as _fcntl


class NotebookPathError(ValueError):
    """The requested path is not a notebook inside the project's notebooks folder."""


class NotebookConflict(RuntimeError):
    """The notebook changed on disk since the caller read it."""


class NotebookInvalid(ValueError):
    """The file is not a notebook phlo can read."""


@dataclass(frozen=True)
class NotebookCell:
    id: str
    kind: CellKind
    source: str
    name: str | None = None
    engine: SqlEngine | None = None
    # The installed query engine a lakehouse SQL cell runs on; None means the selected one.
    query_engine: str | None = None

    @property
    def on_lakehouse(self) -> bool:
        """Whether this is an SQL cell for a query engine, not for the DuckDB in its kernel."""
        # ast-grep-ignore: no-tool-name-check, reason: a kind of cell, kept in the notebook's file
        return self.kind == "sql" and self.engine != "duckdb"


@dataclass(frozen=True)
class NotebookSummary:
    path: str
    size: int
    modified_at: datetime


@dataclass(frozen=True)
class NotebookSchedule:
    """Run the whole notebook headlessly on a cron schedule, as ``owner``."""

    cron: str
    env: str
    owner: str
    enabled: bool = True
    # When it was set (epoch seconds). Due times before it never run, so a new
    # schedule does not fire at once for the slot it was set in.
    since: int | None = None
    # Whether the owner could query the lakehouse when they set it.
    query: bool = False
    # What the sign-in service said about the owner when they set it. Their roles
    # are worked out from it at each run, so a role taken away since does not count.
    owner_type: str = "user"
    owner_groups: tuple[str, ...] = ()
    # Only one that the sign-in service had checked: roles.yaml can name people by it.
    owner_email: str | None = None
    # The one role they worked in, or None when all of theirs counted or the
    # notebook has a role of its own.
    role: str | None = None
    # The API's HMAC over the schedule and the notebook's code (see
    # ``notebook_signing``). A schedule without a valid one never runs.
    signature: str | None = None


@dataclass(frozen=True)
class NotebookSettings:
    packages: tuple[str, ...] = ()
    schedule: NotebookSchedule | None = None
    # The role that its SQL works in. None is the role of whoever runs it.
    role: str | None = None


@dataclass(frozen=True)
class NotebookDocument:
    path: str
    digest: str
    cells: tuple[NotebookCell, ...]
    settings: NotebookSettings = NotebookSettings()


def notebook_root(project: Path) -> Path:
    return project / NOTEBOOK_DIR


def resolve_notebook_path(project: Path, path: str) -> Path:
    """Map a request path such as ``market/trials.ipynb`` to a file in the notebooks folder."""
    # One spelling for each notebook: its outputs and runs are kept under this name.
    if not path or "\\" in path or path.startswith("/") or str(PurePosixPath(path)) != path:
        raise NotebookPathError("Give a path relative to the notebooks folder, such as a/b.ipynb.")
    parts = PurePosixPath(path).parts
    if not parts or any(not _SEGMENT.fullmatch(part) for part in parts):
        raise NotebookPathError("Notebook paths use letters, digits, '_', '-' and '.' only.")
    if not parts[-1].endswith(".ipynb"):
        raise NotebookPathError("Notebook paths end in .ipynb.")
    root = notebook_root(project).resolve()
    target = (root / PurePosixPath(*parts)).resolve()
    if root not in target.parents:
        raise NotebookPathError("Notebook paths must stay inside the notebooks folder.")
    if target.is_dir():
        raise NotebookPathError(f"{path} is a folder.")
    for folder in target.parents:
        if folder == root:
            break
        if folder.exists() and not folder.is_dir():
            raise NotebookPathError(f"{folder.name} is a notebook, not a folder.")
    return target


def list_notebooks(project: Path) -> tuple[list[NotebookSummary], bool]:
    root = notebook_root(project).resolve()
    if not root.is_dir():
        return [], False
    found: list[NotebookSummary] = []
    for file in sorted(root.rglob("*.ipynb")):
        relative = file.relative_to(root).as_posix()
        if any(part.startswith(".") for part in PurePosixPath(relative).parts):
            continue
        if not file.is_file() or file.is_symlink():
            continue
        stat = file.stat()
        found.append(
            NotebookSummary(
                path=relative,
                size=stat.st_size,
                modified_at=datetime.fromtimestamp(stat.st_mtime, UTC),
            )
        )
        if len(found) > MAX_NOTEBOOKS:
            return found[:MAX_NOTEBOOKS], True
    return found, False


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _source(value: Any) -> str:
    if isinstance(value, list):
        return "".join(str(part) for part in value)
    if isinstance(value, str):
        return value
    raise NotebookInvalid("A cell's source must be text.")


def _cell_from_json(value: object, index: int) -> NotebookCell:
    if not isinstance(value, dict):
        raise NotebookInvalid(f"Cell {index + 1} is not an object.")
    raw = cast(dict[str, Any], value)
    cell_type = raw.get("cell_type")
    source = _source(raw.get("source", ""))
    cell_id = str(raw.get("id") or f"cell-{index}")
    phlo = (raw.get("metadata") or {}).get("phlo") or {}
    name = phlo.get("name") if isinstance(phlo.get("name"), str) else None
    if name is not None and not _NAME.fullmatch(name):
        name = None
    if cell_type == "markdown" or cell_type == "raw":
        return NotebookCell(id=cell_id, kind="markdown", source=source)
    if cell_type != "code":
        raise NotebookInvalid(f"Cell {index + 1} has an unknown type.")
    if phlo.get("kind") == "sql":
        engine = (
            phlo.get("engine")
            # ast-grep-ignore: no-tool-name-check, reason: a kind of cell, kept in the notebook's file
            if phlo.get("engine") in ("lakehouse", "trino", "duckdb")
            else "trino"
        )
        # ast-grep-ignore: no-tool-name-check, reason: a kind of cell, kept in the notebook's file
        query_engine = phlo.get("query_engine") if engine != "duckdb" else None
        if not isinstance(query_engine, str) or not QUERY_ENGINE_NAME.fullmatch(query_engine):
            query_engine = None
        return NotebookCell(
            id=cell_id,
            kind="sql",
            source=source,
            name=name,
            engine=engine,
            query_engine=query_engine,
        )
    return NotebookCell(id=cell_id, kind="python", source=source, name=name)


_CRON_FIELD = re.compile(r"^[0-9*/,\-]{1,40}$")
_ENV = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def validate_cron(cron: str) -> str:
    """Five-field cron (minute hour day month weekday), no seconds or macros."""
    fields = cron.split()
    if len(fields) != 5 or any(not _CRON_FIELD.fullmatch(part) for part in fields):
        raise NotebookInvalid("Schedules use five cron fields: minute hour day month weekday.")
    if not croniter.is_valid(" ".join(fields)):
        raise NotebookInvalid("That cron schedule is not valid.")
    return " ".join(fields)


def _settings_from_json(metadata: object) -> NotebookSettings:
    phlo = cast(dict[str, Any], metadata).get("phlo") if isinstance(metadata, dict) else None
    if not isinstance(phlo, dict):
        return NotebookSettings()
    raw_packages = phlo.get("packages")
    packages = (
        tuple(item for item in raw_packages if isinstance(item, str) and 0 < len(item) <= 200)[:50]
        if isinstance(raw_packages, list)
        else ()
    )
    schedule = None
    raw = phlo.get("schedule")
    if isinstance(raw, dict):
        cron, env, owner = raw.get("cron"), raw.get("env"), raw.get("owner")
        if isinstance(cron, str) and isinstance(env, str) and isinstance(owner, str):
            try:
                schedule = NotebookSchedule(
                    cron=validate_cron(cron),
                    env=env if _ENV.fullmatch(env) else "",
                    owner=owner[:256],
                    enabled=raw.get("enabled") is not False,
                    since=raw["since"] if type(raw.get("since")) is int else None,
                    query=raw.get("query") is True,
                    owner_type=str(raw.get("owner_type") or "user"),
                    owner_groups=_names(raw.get("owner_groups")),
                    owner_email=raw["owner_email"]
                    if isinstance(raw.get("owner_email"), str)
                    else None,
                    role=_role_name(raw.get("role")),
                    signature=raw["signature"][:128]
                    if isinstance(raw.get("signature"), str)
                    else None,
                )
            except NotebookInvalid:
                schedule = None
    if schedule is not None and not schedule.env:
        schedule = None
    return NotebookSettings(packages=packages, schedule=schedule, role=_role_name(phlo.get("role")))


def _role_name(value: object) -> str | None:
    return value if isinstance(value, str) and ROLE_NAME.fullmatch(value) else None


def _names(value: object) -> tuple[str, ...]:
    return tuple(item for item in value if isinstance(item, str)) if isinstance(value, list) else ()


def _settings_to_json(settings: NotebookSettings) -> dict[str, Any]:
    phlo: dict[str, Any] = {}
    if settings.packages:
        phlo["packages"] = list(settings.packages)
    if settings.role is not None:
        if not ROLE_NAME.fullmatch(settings.role):
            raise NotebookInvalid(f"'{settings.role}' is not a role name.")
        phlo["role"] = settings.role
    if settings.schedule is not None:
        if not _ENV.fullmatch(settings.schedule.env):
            raise NotebookInvalid("A schedule needs an environment name.")
        schedule: dict[str, Any] = {
            "cron": validate_cron(settings.schedule.cron),
            "env": settings.schedule.env,
            "owner": settings.schedule.owner,
            "enabled": settings.schedule.enabled,
        }
        if settings.schedule.since is not None:
            schedule["since"] = settings.schedule.since
        if settings.schedule.query:
            schedule["query"] = True
        if settings.schedule.owner_type != "user":
            schedule["owner_type"] = settings.schedule.owner_type
        if settings.schedule.owner_groups:
            schedule["owner_groups"] = list(settings.schedule.owner_groups)
        if settings.schedule.owner_email:
            schedule["owner_email"] = settings.schedule.owner_email
        if settings.schedule.role:
            schedule["role"] = settings.schedule.role
        if settings.schedule.signature:
            schedule["signature"] = settings.schedule.signature
        phlo["schedule"] = schedule
    return phlo


def read_notebook(project: Path, path: str) -> NotebookDocument:
    file = resolve_notebook_path(project, path)
    if not file.is_file() or file.is_symlink():
        raise FileNotFoundError(path)
    raw = file.read_bytes()
    if len(raw) > MAX_NOTEBOOK_BYTES:
        raise NotebookInvalid("This notebook is larger than 2 MB.")
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise NotebookInvalid("This file is not valid notebook JSON.") from exc
    if not isinstance(document, dict) or document.get("nbformat") != 4:
        raise NotebookInvalid("Only nbformat 4 notebooks are supported.")
    cells = document.get("cells")
    if not isinstance(cells, list):
        raise NotebookInvalid("The notebook has no cell list.")
    return NotebookDocument(
        path=path,
        digest=_digest(raw),
        cells=tuple(_cell_from_json(cell, index) for index, cell in enumerate(cells)),
        settings=_settings_from_json(document.get("metadata")),
    )


def _lines(source: str) -> list[str]:
    return source.splitlines(keepends=True)


def _cell_to_json(cell: NotebookCell) -> dict[str, Any]:
    if cell.name is not None and not _NAME.fullmatch(cell.name):
        raise NotebookInvalid(f"'{cell.name}' is not a valid result name.")
    if cell.kind == "markdown":
        return {
            "cell_type": "markdown",
            "id": cell.id,
            "metadata": {},
            "source": _lines(cell.source),
        }
    phlo: dict[str, Any] = {}
    if cell.kind == "sql":
        phlo = {"kind": "sql", "engine": cell.engine or "lakehouse"}
        if cell.query_engine and cell.on_lakehouse:
            if not QUERY_ENGINE_NAME.fullmatch(cell.query_engine):
                raise NotebookInvalid(f"'{cell.query_engine}' is not a query engine name.")
            phlo["query_engine"] = cell.query_engine
    if cell.name:
        phlo["name"] = cell.name
    return {
        "cell_type": "code",
        "execution_count": None,
        "id": cell.id,
        "metadata": {"phlo": phlo} if phlo else {},
        "outputs": [],
        "source": _lines(cell.source),
    }


def render_notebook(
    cells: list[NotebookCell], settings: NotebookSettings = NotebookSettings()
) -> bytes:
    metadata: dict[str, Any] = {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
    }
    phlo = _settings_to_json(settings)
    if phlo:
        metadata["phlo"] = phlo
    document = {
        "cells": [_cell_to_json(cell) for cell in cells],
        "metadata": metadata,
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    return (json.dumps(document, indent=1, ensure_ascii=False) + "\n").encode()


def write_notebook(
    project: Path,
    path: str,
    cells: list[NotebookCell],
    expected_digest: str | None,
    settings: NotebookSettings = NotebookSettings(),
) -> NotebookDocument:
    """Write a notebook, refusing when the file changed since ``expected_digest`` was read.

    ``expected_digest`` is ``None`` only when creating a notebook that must not exist yet.
    """
    file = resolve_notebook_path(project, path)
    if file.is_symlink():
        raise NotebookPathError("Notebook paths cannot be symbolic links.")
    raw = render_notebook(cells, settings)
    if len(raw) > MAX_NOTEBOOK_BYTES:
        raise NotebookInvalid("Notebooks are limited to 2 MB.")
    file.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive(file.parent):
        # The digest is checked under the lock, so two saves of one version cannot both win.
        current = _digest(file.read_bytes()) if file.exists() else None
        if current != expected_digest:
            raise NotebookConflict(path)
        handle, temp = tempfile.mkstemp(dir=file.parent, prefix=".notebook-", suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
            Path(temp).replace(file)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
    return NotebookDocument(path=path, digest=_digest(raw), cells=tuple(cells), settings=settings)


def _check_digest(file: Path, path: str, expected_digest: str) -> None:
    if file.is_symlink():
        raise NotebookPathError("Notebook paths cannot be symbolic links.")
    if not file.is_file():
        raise FileNotFoundError(path)
    if _digest(file.read_bytes()) != expected_digest:
        raise NotebookConflict(path)


def move_notebook(project: Path, path: str, to: str, expected_digest: str) -> NotebookDocument:
    """Rename or move a notebook without overwriting one that already exists at ``to``."""
    source = resolve_notebook_path(project, path)
    target = resolve_notebook_path(project, to)
    if source == target:
        raise NotebookPathError("The new path is the same as the old one.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive(source.parent):
        _check_digest(source, path, expected_digest)
        try:
            # A hard link fails when the target exists, so a concurrent create is never clobbered.
            os.link(source, target)
        except FileExistsError as exc:
            raise NotebookConflict(to) from exc
        source.unlink()
    _prune_empty(project, source.parent)
    return read_notebook(project, to)


def delete_notebook(project: Path, path: str, expected_digest: str) -> None:
    """Delete a notebook only if it is still the version the caller last read."""
    file = resolve_notebook_path(project, path)
    with _exclusive(file.parent):
        _check_digest(file, path, expected_digest)
        file.unlink()
    _prune_empty(project, file.parent)


def _prune_empty(project: Path, folder: Path) -> None:
    """Remove folders a move or delete left empty, stopping at the notebooks folder."""
    root = notebook_root(project).resolve()
    current = folder.resolve()
    while current != root and root in current.parents:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


@contextmanager
def _exclusive(folder: Path) -> Generator[None, None, None]:
    """Serialise check-and-replace in a folder across threads and API processes."""
    with _WRITE_LOCK:
        if _fcntl is None:
            yield
            return
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            _fcntl.flock(descriptor, _fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)
