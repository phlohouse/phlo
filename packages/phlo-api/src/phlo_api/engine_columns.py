"""The columns the query engine lists, read in one go and kept for a while."""

from __future__ import annotations

import asyncio

from phlo.capabilities.read_only_query import (
    ReadOnlyCatalog,
    ReadOnlyQueryBudget,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import resolve_read_only_query

from phlo_api.errors import BackendUnavailableError
from phlo_api.kept import Kept
from phlo_api.v1_contract import Environment, EnvironmentTarget

_PAGE = 10_000
_MOST_PAGES = 10
_BUDGET = ReadOnlyQueryBudget(
    rows=_PAGE,
    response_bytes=16_777_216,
    page_bytes=16_777_216,
    seconds=30,
    admission_wait=5,
)

_columns: Kept[dict[str, dict[str, str]]] = Kept(fresh=600, kept=3600)


def forget() -> None:
    """Drop everything remembered between requests."""
    _columns.forget()


async def _read_columns(env: Environment, ref: str) -> dict[str, dict[str, str]]:
    """The columns, with their types, of every table the query engine holds, by ``schema.table``."""
    try:
        _, engine = resolve_read_only_query()
        if not isinstance(engine, ReadOnlyCatalog):
            return {}
        scope = engine.scope(env, ref)
        relation = engine.catalog_relations(scope).columns
        found: dict[str, dict[str, str]] = {}
        for page in range(_MOST_PAGES):
            result = await engine.run(
                "SELECT table_schema, table_name, column_name, data_type "
                f"FROM ({relation}) AS phlo_catalog "
                "WHERE table_schema <> 'information_schema' "
                "ORDER BY table_schema, table_name, ordinal_position "
                f"OFFSET {page * _PAGE} LIMIT {_PAGE + 1}",
                scope=scope,
                limit=_PAGE,
                budget=_BUDGET,
            )
            for row in result["rows"]:
                table = f"{row['table_schema']}.{row['table_name']}".lower()
                found.setdefault(table, {})[str(row["column_name"])] = str(row["data_type"])
            if not result["has_more"]:
                break
    except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        raise BackendUnavailableError("The query engine did not list the columns.") from exc
    return found


def read_columns(
    env: Environment, target: EnvironmentTarget
) -> asyncio.Future[dict[str, dict[str, str]]]:
    """Begin to read the columns. A lakehouse of hundreds of tables takes seconds the first time."""
    reading = asyncio.ensure_future(
        _columns.get((env, target.nessie_ref), lambda: _read_columns(env, target.nessie_ref))
    )
    # Whoever only wants the reading to begin does not wait for it to fail.
    reading.add_done_callback(lambda task: task.cancelled() or task.exception())
    return reading


async def column_types(
    relation: str, env: Environment, target: EnvironmentTarget
) -> dict[str, str]:
    """One table's columns with their types, as the query engine lists them."""
    return (await asyncio.shield(read_columns(env, target))).get(relation.lower(), {})
