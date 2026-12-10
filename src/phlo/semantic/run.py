"""Run a semantic query on a query engine's read-only path.

The query compiles to the engine's declared ``sql_dialect`` and then goes
through the same ``validate`` and ``run`` as a query typed into the Query
page, so access policies, masking and budgets apply unchanged. Nothing here
names an engine.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from phlo.capabilities.read_only_query import ReadOnlyQueryBudget, ReadOnlyQueryEngine
from phlo.semantic.compiler import CompiledQuery, SemanticCompiler, SemanticQuery
from phlo.semantic.definitions import SemanticLayer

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
    from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
    from phlo.capabilities.resolver import resolve_read_only_query
    from phlo.config.project import get_default_environment, get_environment_targets

    environment = env or get_default_environment()
    targets = get_environment_targets()
    if environment not in targets:
        raise ReadOnlyQueryUnavailable(f"Environment {environment!r} is not configured.")
    name, provider = resolve_read_only_query(engine)
    return SemanticEngine(
        name=name,
        engine=provider,
        scope=provider.scope(environment, targets[environment].nessie_ref),
        env=environment,
    )


def compile_for(
    layer: SemanticLayer, query: SemanticQuery, engine: SemanticEngine
) -> tuple[CompiledQuery, str]:
    """Compile for ``engine`` and pass the SQL through its read-only validation."""
    compiled = SemanticCompiler(layer).compile(query, engine.engine.sql_dialect)
    return compiled, engine.engine.validate(compiled.sql, engine.scope)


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
    limit = max(limit, 1)
    budget = ReadOnlyQueryBudget(
        rows=limit, response_bytes=16 * 1_048_576, page_bytes=32 * 1_048_576
    )
    result = await engine.engine.run(
        sql, scope=engine.scope, limit=limit, budget=budget, should_cancel=should_cancel
    )
    return compiled, result
