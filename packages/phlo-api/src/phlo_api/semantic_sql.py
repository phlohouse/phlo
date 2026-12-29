"""Semantic SQL that a person types where they type any other SQL."""

from __future__ import annotations

from collections.abc import Callable

from phlo.capabilities.read_only_query import ReadOnlyQueryEngine
from phlo.semantic.rewrite import rewrite_query_sql as rewrite_project_sql

from phlo_api.api.operation_controls import project_root


async def rewrite_query_sql(
    sql: str, engine: ReadOnlyQueryEngine, scope: str, allowed: Callable[[str], None]
) -> str:
    """Compile a semantic SELECT with this project's layer; other SQL is unchanged."""
    return await rewrite_project_sql(sql, engine, scope, project_root(), allowed=allowed)
