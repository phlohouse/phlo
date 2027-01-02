"""The SQL of the models in a project's dbt folders, read again only when it changed."""

from __future__ import annotations

import json
import operator
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

from phlo.column_origins import ModelQuery
from phlo.exceptions import PhloConfigError

from phlo_dbt.model_queries import project_variables, queries_in
from phlo_dbt.settings import get_settings
from phlo_dbt.transformer import ensure_compiled


def model_queries(projects: Iterable[Path]) -> tuple[ModelQuery, ...]:
    """The SQL of every model in ``projects``.

    The same tuple comes back while no manifest changes.
    """
    global _last
    several = [_of_project(path) for path in projects]
    known, together = _last
    if len(known) != len(several) or not all(map(operator.is_, known, several)):
        together = tuple(query for queries in several for query in queries)
        _last = (several, together)
    return together


# What was read last of each project, and all of it together.
_last: tuple[list[tuple[ModelQuery, ...]], tuple[ModelQuery, ...]] = ([], ())


def _of_project(path: Path) -> tuple[ModelQuery, ...]:
    if not (path / "dbt_project.yml").is_file():
        return ()
    manifest = path / "target" / "manifest.json"
    if not manifest.is_file():
        problems: list[str] = []
        if not ensure_compiled(path, get_settings().dbt_profiles_path, problems=problems):
            raise PhloConfigError(
                message=f"dbt could not read the models in {path.name}: {'; '.join(problems)}",
                suggestions=["Run phlo dbt compile to see what is wrong"],
            )
    return _read(path, manifest.stat().st_mtime_ns, manifest.stat().st_size)


@lru_cache(maxsize=8)
def _read(path: Path, _changed: int, _size: int) -> tuple[ModelQuery, ...]:
    manifest = json.loads((path / "target" / "manifest.json").read_text(encoding="utf-8"))
    return queries_in(manifest, project_variables(path))
