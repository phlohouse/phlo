"""Name the DuckLake's files as project state so ``phlo backup`` keeps them.

A local DuckLake is a catalogue database and a directory of Parquet files,
by default under ``.phlo/ducklake`` in the project. Services reach them
through their mount of the whole project, which a backup does not copy, so
they are declared here. Registered under the ``phlo.project_state`` entry
point. A catalogue in a database server, or data in object storage, is not
a project file and is backed up (or not) where it lives.
"""

from __future__ import annotations

from pathlib import Path

from phlo.yaml_reader import load_yaml

from phlo_ducklake.connect import _uses_ducklake
from phlo_ducklake.settings import get_settings


def _inside(path: str, root: Path) -> str | None:
    if "://" in path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        return candidate.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def state_paths(project_root: Path) -> tuple[str, ...]:
    """Return the project-relative catalogue and data paths of a project's DuckLake."""
    root = project_root.resolve()
    config_path = root / "phlo.yaml"
    try:
        config = load_yaml(config_path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return ()
    if not isinstance(config, dict) or not _uses_ducklake(config):
        return ()
    settings = get_settings(root)
    found: list[str] = []
    # The project's own PostgreSQL is no file, and has no password before `services init`.
    if not settings.in_project_database:
        backend, location = settings.catalog()
        catalogue = _inside(location, root) if backend in {"sqlite", "duckdb"} else None
        if catalogue is not None:
            # The whole directory, so SQLite's journal and WAL files travel with it.
            found.append(Path(catalogue).parent.as_posix())
    data = _inside(settings.data_path().rstrip("/"), root)
    if data is not None:
        found.append(data)
    kept: list[str] = []
    for path in sorted(set(found), key=lambda item: (len(Path(item).parts), item)):
        if path in {"", "."}:
            continue
        if not any(Path(path).is_relative_to(Path(parent)) for parent in kept):
            kept.append(path)
    return tuple(sorted(kept))


__all__ = ["state_paths"]
