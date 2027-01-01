"""Run models on a private copy of the lakehouse (``phlo try``) without touching anything live.

Two things would otherwise reach the project. The engine writes each model to
its default catalogue, so the session has to be on the copy
(``SessionQueryEngine.engine_session(ref=...)``). It also remembers what it
built in ``.phlo/transform`` of its workspace, and a live run would skip a
model that only a try had built. A private run therefore works in a copy of
the workspace: the same models, and the live engine's memory as it was, so an
incremental model adds to its table exactly as its next live run would.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterable, Mapping
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Lock

from phlo.capabilities import RuntimeContext, routing_from_context
from phlo.capabilities.interfaces import EngineSession
from phlo.capabilities.refs import is_try_ref
from phlo.config.workspace_files import workspace_file_names
from phlo.exceptions import PhloConfigError

from phlo_transform.settings import TransformSettings
from phlo_transform.workspace import TransformWorkspace, WorkspaceModel

STATE_VARIABLE = "PHLO_STATE_URL"
_STATE = Path(".phlo") / "transform" / "state.db"
_SKIPPED = {"dbt_packages", "node_modules", "target", "__pycache__"}
_NOTHING_RAN = "Nothing was run, and the live tables were not touched"

# One copy per ref and workspace: the steps of a run share the engine's memory.
_workspaces: dict[tuple[str, Path], Path] = {}
_guard = Lock()


def private_copy(runtime: RuntimeContext | None) -> str | None:
    """Return the ref of the private copy a run is on, or None for a live run."""
    ref = routing_from_context(runtime).ref if runtime is not None else None
    return ref if is_try_ref(ref) else None


def refuse_without_copy(
    settings: TransformSettings, adapter: str | None, session: EngineSession | None
) -> None:
    """Stop a private run whose engine invocation would not be on the copy."""
    if settings.duckdb_path:
        raise PhloConfigError(
            message="PHLO_TRANSFORM_DUCKDB_PATH points the models at a database of its own, "
            "which has no private copy",
            suggestions=[
                "Unset it, so the models are built in the project's lakehouse",
                _NOTHING_RAN,
            ],
        )
    if session is None:
        raise PhloConfigError(
            message=f"The phlo-transform adapter {adapter!r} is not the project's query engine, "
            "so it cannot reach a private copy of the lakehouse",
            suggestions=[
                "Unset PHLO_TRANSFORM_ADAPTER, so the models run on the project's query engine",
                _NOTHING_RAN,
            ],
        )
    # ast-grep-ignore: no-tool-name-check, reason: the setting is for this adapter of the engine only
    if adapter == "trino" and settings.trino_endpoint not in {None, session.endpoint}:
        raise PhloConfigError(
            message="PHLO_TRANSFORM_TRINO_ENDPOINT points the models at a Trino other than the "
            "project's query engine, which does not have the private copy",
            suggestions=["Unset it, so the models run on the project's query engine", _NOTHING_RAN],
        )


def _leads_back(folder: Path, name: str) -> bool:
    """Whether a link in ``folder`` goes to a folder around it, and so never ends."""
    link = folder / name
    return link.is_symlink() and folder.resolve().is_relative_to(link.resolve())


def copy_inputs(source: Path, target: Path) -> None:
    """Copy what the engine reads: SQL, workspace files and seeds.

    Links are followed, as the engine does: a project with an unsaved change in
    it (``phlo.changes``) is a folder of links to the real one.
    """
    for folder, folders, files in os.walk(source, followlinks=True):
        here = Path(folder)
        relative = here.relative_to(source)
        # A folder with an environment in it (its marker names it) holds no models.
        folders[:] = [
            name
            for name in folders
            if not name.startswith(".")
            and name not in _SKIPPED
            and not (here / name / "pyvenv.cfg").is_file()
            and not _leads_back(here, name)
        ]
        suffixes = {".sql", ".toml"} | ({".csv"} if relative.parts[:1] == ("seeds",) else set())
        for name in files:
            path = here / name
            if path.suffix.lower() in suffixes and path.is_file():
                (target / relative).mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target / relative / name)
    # An included settings file can also be in a folder that is skipped above.
    for name in workspace_file_names(source):
        if (source / name).is_file() and not (target / name).exists():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target / name)


def _in_postgres(location: str) -> bool:
    return location.startswith(("postgres://", "postgresql://"))


def _refuse_forgotten_state(location: str, models: Iterable[WorkspaceModel]) -> None:
    """Stop when an incremental model would be rebuilt whole, unlike its next live run."""
    incremental = sorted(model.name for model in models if model.incremental_strategy)
    if incremental and _in_postgres(location):
        raise PhloConfigError(
            message=f"{', '.join(incremental)} would be rebuilt whole instead of added to: the "
            f"engine keeps what it built before in Postgres ({STATE_VARIABLE}), which a "
            "private run cannot copy",
            suggestions=["The live tables were not touched"],
        )


def _copy_state(location: str, target: Path) -> None:
    destination = target / _STATE
    destination.parent.mkdir(parents=True, exist_ok=True)
    if _in_postgres(location) or not Path(location).is_file():
        return
    # Its own backup, since a live run may be writing it at this moment.
    with (
        closing(sqlite3.connect(f"{Path(location).resolve().as_uri()}?mode=ro", uri=True)) as live,
        closing(sqlite3.connect(destination)) as copy,
    ):
        live.backup(copy)


def isolated_workspace(
    workspace: TransformWorkspace,
    ref: str,
    models: Iterable[WorkspaceModel],
    settings: TransformSettings,
) -> TransformWorkspace:
    """Return ``workspace`` as a copy only the private run ``ref`` works in.

    The copy is deleted when this process, which lives for one run, ends.
    """
    location = settings.state_url or str(workspace.root / _STATE)
    _refuse_forgotten_state(location, models)
    with _guard:
        root = _workspaces.get((ref, workspace.root))
        if root is None:
            root = Path(tempfile.mkdtemp(prefix="phlo-transform-private-"))
            atexit.register(shutil.rmtree, root, ignore_errors=True)
            copy_inputs(workspace.root, root)
            _copy_state(location, root)
            _workspaces[(ref, workspace.root)] = root
    return replace(workspace, root=root)


def state_environment(workspace: TransformWorkspace) -> Mapping[str, str]:
    """Point the engine at the copied memory, whatever the project's setting says."""
    return {STATE_VARIABLE: str(workspace.root / _STATE)}


__all__ = [
    "copy_inputs",
    "isolated_workspace",
    "private_copy",
    "refuse_without_copy",
    "state_environment",
]
