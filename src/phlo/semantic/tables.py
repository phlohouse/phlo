"""What a metric query has to know about the tables that it reads, before it can count.

Two things that no definition says, and that make numbers wrong without a word: whether
a time has a zone, so that its days are not the project's, and whether the primary key of
a joined table is unique, because rows are counted twice where it is not.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import sqlglot

from phlo.capabilities.read_only_query import ReadOnlyQueryBudget, ReadOnlyQueryEngine
from phlo.config.project import project_timezone
from phlo.semantic.compiler import (
    CompiledQuery,
    SemanticCompiler,
    SemanticQuery,
    duplicate_key_sql,
    time_types_sql,
)
from phlo.semantic.errors import SemanticQueryError

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.semantic.definitions import SemanticLayer

_BUDGET = ReadOnlyQueryBudget(rows=1, seconds=60, admission_wait=5)

# Refuses SQL that reads what a person may not read.
Allowed = Callable[[str], None]


async def compile_on(
    layer: SemanticLayer,
    query: SemanticQuery,
    engine: ReadOnlyQueryEngine,
    scope: str,
    *,
    root: Path | None = None,
    allowed: Allowed | None = None,
) -> CompiledQuery:
    """Compile ``query`` for the tables as they are on ``engine``.

    Days, weeks and longer of a time with a zone are those of the project's ``timezone``.
    Raises ``SemanticQueryError`` when a joined table has two rows with the same key, and
    what the engine raises when it cannot say.
    """
    compiled = SemanticCompiler(layer).compile(query, engine.sql_dialect)
    timezone = project_timezone(root).key

    async def ask(sql: str) -> dict[str, Any]:
        checked = engine.validate(sqlglot.transpile(sql, write=engine.sql_dialect)[0], scope)
        if allowed is not None:
            allowed(checked)
        return await engine.run(checked, scope=scope, limit=1, budget=_BUDGET)

    times: dict[str, list[str]] = {}
    # Also for a project in UTC, because a column can have a zone of its own.
    for model, name in compiled.calendar_times:
        times.setdefault(model, []).append(name)
    zoned = []
    for model, names in times.items():
        columns = (await ask(time_types_sql(layer, model, names)))["columns"]
        for name, column in zip(names, columns, strict=True):
            if "with time zone" in str(column["type"]).lower():
                zoned.append((model, name))
    for model in compiled.joined:
        if twice := (await ask(duplicate_key_sql(layer, model)))["rows"]:
            raise _not_unique(layer, model, next(iter(twice[0].values())))
    if not zoned:
        return compiled
    return SemanticCompiler(layer, timezone=timezone, zoned=zoned).compile(
        query, engine.sql_dialect
    )


def _not_unique(layer: SemanticLayer, name: str, value: object) -> SemanticQueryError:
    model = layer.model(name)
    assert model is not None and model.primary_entity is not None
    return SemanticQueryError(
        f"{model.table} has several rows where {model.primary_entity.sql} is {value}, so rows "
        f"joined to it would be counted more than once. Make the table's key unique, or correct "
        f"the primary entity of semantic model {name!r}"
    )
