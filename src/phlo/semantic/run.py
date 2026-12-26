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

import sqlglot
from sqlglot import exp

from phlo.ai_functions.statements import (
    Asker,
    OnProgress,
    WithAnswers,
    fetch_with,
    mentions_a_function,
    with_answers,
)
from phlo.capabilities.read_only_query import (
    ReadOnlyCatalog,
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
)
from phlo.semantic.compiler import CompiledQuery, SemanticQuery
from phlo.semantic.definitions import SemanticLayer, project_semantic_layer
from phlo.semantic.errors import SemanticError
from phlo.semantic.tables import Allowed, compile_on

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


async def compile_for(
    layer: SemanticLayer, query: SemanticQuery, engine: SemanticEngine
) -> tuple[CompiledQuery, str]:
    """Compile for the tables on ``engine`` and pass the SQL through its read-only validation."""
    compiled = await compile_on(layer, query, engine.engine, engine.scope)
    return compiled, engine.engine.validate(compiled.sql, engine.scope)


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
    from phlo.semantic.sql import parse_semantic_sql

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


async def run_semantic_query(
    layer: SemanticLayer,
    query: SemanticQuery,
    engine: SemanticEngine,
    *,
    row_limit: int | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[CompiledQuery, dict[str, Any]]:
    """Compile, validate and run; return the compiled query and the engine's rows.

    Without a ``row_limit`` the query's own LIMIT counts, up to the most rows there can be.
    The rows are ``{"columns": [{"name", "type"}], "rows": [...], "has_more": bool}``.
    """
    if row_limit is None:
        row_limit = min(query.limit or DEFAULT_ROW_LIMIT, MAX_ROW_LIMIT)
    if not 1 <= row_limit <= MAX_ROW_LIMIT:
        raise ValueError(f"row limit must be between 1 and {MAX_ROW_LIMIT}")
    compiled, sql = await compile_for(layer, query, engine)
    limit = min(row_limit, query.limit) if query.limit else row_limit
    return compiled, await _run(engine, sql, max(limit, 1), should_cancel)


async def run_sql(
    sql: str,
    engine: SemanticEngine,
    *,
    root: Path,
    person: str,
    row_limit: int = DEFAULT_ROW_LIMIT,
    on_progress: OnProgress | None = None,
) -> tuple[str, dict[str, Any], str | None]:
    """Validate and run one read-only statement.

    Returns the SQL, its rows, and what to know about the answers of ``ai_`` functions in it.
    ``person`` is on the project's record as the one who asked the model for them.
    """
    path = engine.engine
    rewritten = await rewrite_query_sql(sql, path, engine.scope, root)
    statement = path.validate(rewritten, engine.scope)
    answered = WithAnswers(statement)
    if mentions_a_function(statement):
        answered = await with_answers(
            # Only the rows that are shown need an answer.
            _at_most(statement, row_limit + 1, path.sql_dialect),
            dialect=path.sql_dialect,
            fetch=fetch_with(path, engine.scope),
            root=root,
            asker=Asker(person, engine.env),
            on_progress=on_progress,
        )
    return statement, await _run(engine, answered.sql, row_limit, None), answered.warning


def _at_most(sql: str, rows: int, dialect: str) -> str:
    """``sql`` with a LIMIT, where it is a SELECT without one."""
    query = sqlglot.parse_one(sql, read=dialect)
    if isinstance(query, exp.Select) and not query.args.get("limit"):
        return query.limit(rows).sql(dialect=dialect)
    return sql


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
