"""The columns the query engine lists, read in one go and kept for a while."""

from __future__ import annotations

import asyncio

from phlo.capabilities.catalog_columns import list_columns
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import resolve_read_only_query

from phlo_api.errors import BackendUnavailableError
from phlo_api.kept import Kept
from phlo_api.v1_contract import Environment, EnvironmentTarget

_columns: Kept[dict[str, dict[str, str]]] = Kept(fresh=600, kept=3600)


def forget() -> None:
    """Drop everything remembered between requests."""
    _columns.forget()


async def _read_columns(env: Environment, ref: str) -> dict[str, dict[str, str]]:
    """The columns, with their types, of every table the query engine holds, by ``schema.table``."""
    try:
        _, engine = resolve_read_only_query()
        return await list_columns(engine, engine.scope(env, ref))
    except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        raise BackendUnavailableError("The query engine did not list the columns.") from exc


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
