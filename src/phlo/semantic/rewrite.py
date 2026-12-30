"""Turns SQL about the project's metrics into SQL that a query engine knows."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.capabilities.read_only_query import (
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
)
from phlo.semantic.definitions import project_semantic_layer
from phlo.semantic.errors import SemanticError
from phlo.semantic.sql import parse_semantic_sql
from phlo.semantic.tables import Allowed, compile_on

if TYPE_CHECKING:
    from pathlib import Path


async def rewrite_query_sql(
    sql: str,
    engine: ReadOnlyQueryEngine,
    scope: str,
    root: Path,
    *,
    allowed: Allowed | None = None,
) -> str:
    """Compile a semantic SELECT (``FROM semantic.metrics``) for ``engine``; other SQL is unchanged.

    Every place that takes a person's SQL calls this before the engine's own
    validation, so semantic SQL reads the same everywhere. ``allowed`` refuses SQL that
    reads what this person may not: phlo looks at the tables before it writes the SQL.
    """
    try:
        layer = project_semantic_layer(root)
    except SemanticError as exc:
        if "semantic." in sql.lower():
            raise ReadOnlyQueryInvalid(f"The semantic layer definition is invalid: {exc}") from exc
        return sql
    # Without a semantic layer, a schema can be called semantic.
    if layer is None:
        return sql
    try:
        query = parse_semantic_sql(sql, layer, dialect=engine.sql_dialect)
        if query is None:
            return sql
        return (await compile_on(layer, query, engine, scope, root=root, allowed=allowed)).sql
    except (SemanticError, ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        raise ReadOnlyQueryInvalid(f"Semantic query: {exc}") from exc
