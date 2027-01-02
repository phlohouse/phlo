"""The SQL of each model, for phlo to follow columns through (:mod:`phlo.column_origins`).

The engine says which models there are and what they read. It knows where a column
comes from only when it knows the columns of every table behind it, which it does not
for tables that something else loads, so phlo reads the SQL itself.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

import sqlglot
from phlo.column_origins import ModelQuery
from phlo.config.workspace_files import workspace_file_names
from sqlglot.errors import SqlglotError

from phlo_transform.settings import TransformSettings, get_settings
from phlo_transform.workspace import (
    TransformWorkspace,
    WorkspaceModel,
    find_workspace,
    load_workspace,
)

# The engine reads the SQL of each of these, and does not say which a model is written in.
_DIALECTS = ("duckdb", "trino", "snowflake", "clickhouse")
# How a model is built when it makes no table.
_INSIDE_OTHERS = "ephemeral"


def model_queries(project: Path, folders: Iterable[Path]) -> tuple[ModelQuery, ...]:
    """The SQL of every model; the same tuple while no file of the workspace changes."""
    settings = get_settings(project)
    root = find_workspace(project, settings)
    if root is None:
        return ()
    files = [
        *(root / name for name in workspace_file_names(root)),
        *sorted({path for folder in folders if folder.is_dir() for path in folder.rglob("*.sql")}),
    ]
    stamps = tuple(
        (str(path), info.st_mtime_ns, info.st_size)
        for path in files
        if path.is_file() and (info := path.stat())
    )
    return _read(project, settings.adapter, stamps)


@lru_cache(maxsize=4)
def _read(project: Path, adapter: str | None, _stamps: object) -> tuple[ModelQuery, ...]:
    settings: TransformSettings = get_settings(project)
    workspace = load_workspace(project, settings)
    return () if workspace is None else queries_of(workspace, adapter)


def queries_of(workspace: TransformWorkspace, adapter: str | None = None) -> tuple[ModelQuery, ...]:
    """The SQL of every model in ``workspace``."""
    tables = {model.name: _table(model) for model in workspace.models}
    # A model is read by its own name, which can be another than that of its table.
    return tuple(_query(workspace, model, tables, adapter) for model in workspace.models)


def _table(model: WorkspaceModel) -> str:
    return ".".join(model.target.split(".")[-2:]).lower()


def _query(
    workspace: TransformWorkspace,
    model: WorkspaceModel,
    tables: dict[str, str],
    adapter: str | None,
) -> ModelQuery:
    sql, why = "", model.problem
    if model.path is not None and why is None:
        try:
            sql = (workspace.root / model.path).read_text(encoding="utf-8")
        except OSError:
            why = "its file cannot be read"
    return ModelQuery(
        table=tables[model.name],
        sql=(sql,) if sql else (),
        dialect=_dialect(sql, adapter),
        reads=tuple(
            dict.fromkeys([*(tables.get(name, name) for name in model.depends_on), *model.sources])
        ),
        names=tables,
        why=why,
        built=model.materialization != _INSIDE_OTHERS,
    )


def _dialect(sql: str, adapter: str | None) -> str:
    dialects = [adapter] if adapter else _DIALECTS
    for dialect in dialects:
        try:
            sqlglot.parse(sql, read=dialect)
        except (SqlglotError, ValueError):
            continue
        return dialect
    return dialects[0]


__all__ = ["model_queries", "queries_of"]
