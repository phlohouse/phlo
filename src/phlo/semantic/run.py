"""Run a semantic or plain SQL query on a query engine's read-only path.

A semantic query compiles to the engine's declared ``sql_dialect`` and then goes
through the same ``validate`` and ``run`` as a query typed into the Query
page, so access policies, masking and budgets apply unchanged. Nothing here
names an engine.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from phlo.capabilities.read_only_query import (
    ReadOnlyCatalog,
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryUnavailable,
)
from phlo.semantic.compiler import CompiledQuery, SemanticCompiler, SemanticQuery
from phlo.semantic.definitions import SemanticLayer, project_semantic_layer
from phlo.semantic.errors import SemanticError

DEFAULT_ROW_LIMIT = 1000
MAX_ROW_LIMIT = 10_000


@dataclass(frozen=True)
class SemanticEngine:
    """A resolved read-only path and the scope it reads for one environment."""

    name: str
    engine: ReadOnlyQueryEngine
    scope: str
    env: str


def resolve_semantic_engine(env: str | None = None, engine: str | None = None) -> SemanticEngine:
    """The selected (or named) engine's read-only path for ``env`` (default: the project's).

    Raises: ReadOnlyQueryUnavailable when no engine can answer for ``env``.
    """
    from phlo.capabilities.resolver import resolve_read_only_query
    from phlo.config.project import (
        get_default_environment_ref,
        get_environment_targets,
    )

    environment, ref = get_default_environment_ref()
    if env is not None and env != environment:
        try:
            target = get_environment_targets().get(env)
        except ValueError:  # none are declared
            target = None
        if target is None:
            raise ReadOnlyQueryUnavailable(f"Environment {env!r} is not configured.")
        environment, ref = env, target.nessie_ref
    name, provider = resolve_read_only_query(engine)
    return SemanticEngine(
        name=name,
        engine=provider,
        scope=provider.scope(environment, ref),
        env=environment,
    )


def compile_for(
    layer: SemanticLayer, query: SemanticQuery, engine: SemanticEngine
) -> tuple[CompiledQuery, str]:
    """Compile for ``engine`` and pass the SQL through its read-only validation."""
    compiled = SemanticCompiler(layer).compile(query, engine.engine.sql_dialect)
    return compiled, engine.engine.validate(compiled.sql, engine.scope)


def rewrite_query_sql(sql: str, engine: ReadOnlyQueryEngine, root: Path) -> str:
    """Compile a semantic SELECT (``FROM semantic.metrics``) for ``engine``; other SQL is unchanged.

    Every place that takes a person's SQL calls this before the engine's own
    validation, so semantic SQL reads the same everywhere.
    """
    from phlo.semantic.sql import rewrite_semantic_sql

    try:
        layer = project_semantic_layer(root)
    except SemanticError as exc:
        if "semantic." in sql.lower():
            raise ReadOnlyQueryInvalid(f"The semantic layer definition is invalid: {exc}") from exc
        return sql
    try:
        compiled = rewrite_semantic_sql(sql, layer, dialect=engine.sql_dialect)
    except SemanticError as exc:
        raise ReadOnlyQueryInvalid(f"Semantic query: {exc}") from exc
    return compiled.sql if compiled is not None else sql


async def run_semantic_query(
    layer: SemanticLayer,
    query: SemanticQuery,
    engine: SemanticEngine,
    *,
    row_limit: int = DEFAULT_ROW_LIMIT,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[CompiledQuery, dict[str, Any]]:
    """Compile, validate and run; return the compiled query and the engine's rows.

    The rows are ``{"columns": [{"name", "type"}], "rows": [...], "has_more": bool}``.
    """
    if not 1 <= row_limit <= MAX_ROW_LIMIT:
        raise ValueError(f"row limit must be between 1 and {MAX_ROW_LIMIT}")
    compiled, sql = compile_for(layer, query, engine)
    limit = min(row_limit, query.limit) if query.limit else row_limit
    return compiled, await _run(engine, sql, max(limit, 1), should_cancel)


async def run_sql(
    sql: str, engine: SemanticEngine, *, root: Path, row_limit: int = DEFAULT_ROW_LIMIT
) -> tuple[str, dict[str, Any]]:
    """Validate and run one read-only statement; return the SQL that ran and its rows."""
    statement = engine.engine.validate(rewrite_query_sql(sql, engine.engine, root), engine.scope)
    return statement, await _run(engine, statement, row_limit, None)


async def list_tables(engine: SemanticEngine, *, row_limit: int = MAX_ROW_LIMIT) -> dict[str, Any]:
    """The tables a query can name: rows of ``table_schema`` and ``table_name``.

    Raises: ReadOnlyQueryUnavailable when the engine cannot list its tables.
    """
    if not isinstance(engine.engine, ReadOnlyCatalog):
        raise ReadOnlyQueryUnavailable(
            f"The {engine.engine.display_name} query engine cannot list its tables; "
            "queries still run."
        )
    relations = engine.engine.catalog_relations(engine.scope)
    return await _run(
        engine,
        f"SELECT table_schema, table_name FROM ({relations.tables}) AS phlo_catalog "
        "ORDER BY table_schema, table_name",
        row_limit,
        None,
    )


async def _run(
    engine: SemanticEngine,
    sql: str,
    limit: int,
    should_cancel: Callable[[], bool] | None,
) -> dict[str, Any]:
    budget = ReadOnlyQueryBudget(
        rows=limit, response_bytes=16 * 1_048_576, page_bytes=32 * 1_048_576
    )
    return await engine.engine.run(
        sql, scope=engine.scope, limit=limit, budget=budget, should_cancel=should_cancel
    )
