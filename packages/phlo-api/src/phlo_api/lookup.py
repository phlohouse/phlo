"""What a table is called, holds and is used for, so that someone can find it among hundreds.

Columns come from what each table declares or last wrote. For the others they are
read from the query engine in one go, when it can list what it holds. How often a
table was used comes from the queries people ran and the tables they opened.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import get_close_matches
from functools import lru_cache

from anyio.to_thread import run_sync
from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
from phlo.capabilities.resolver import resolve_read_only_query
from phlo.config.process import get_process_settings
from phlo.logging import get_logger
from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from phlo_api import engine_columns
from phlo_api.activity import Table
from phlo_api.api.operation_controls import read_operation_audit
from phlo_api.errors import BackendUnavailableError
from phlo_api.kept import Kept
from phlo_api.v1_contract import Environment, EnvironmentTarget

logger = get_logger(__name__)

USED_DAYS = 7
_uses: Kept[Counter[str]] = Kept(fresh=30, kept=300)


def forget() -> None:
    """Drop everything remembered between requests."""
    engine_columns.forget()
    _uses.forget()


# -- columns -----------------------------------------------------------------------------


async def all_columns(
    tables: Mapping[str, Table], env: Environment, target: EnvironmentTarget, *, wait: float
) -> tuple[dict[str, tuple[str, ...]], bool]:
    """Each table's column names, and whether those of every table are known."""
    known = {asset: table.columns for asset, table in tables.items()}
    missing = [asset for asset, table in tables.items() if table.relation and not table.columns]
    if not missing:
        return known, True
    try:
        held = await asyncio.wait_for(
            asyncio.shield(engine_columns.read_columns(env, target)), timeout=wait
        )
    except (TimeoutError, BackendUnavailableError):
        logger.info("columns_not_known_yet", exc_info=True)
        return known, False
    complete = True
    for asset in missing:
        columns = held.get((tables[asset].relation or "").lower())
        known[asset] = tuple(columns or ())
        # The engine cannot know a table that was never loaded, and nobody misses it.
        complete = complete and (columns is not None or not tables[asset].loaded)
    return known, complete


# -- use ---------------------------------------------------------------------------------


@lru_cache(maxsize=4096)
def tables_read(statement: str, dialect: str) -> frozenset[str]:
    """The ``schema.table`` names that a query reads. A name without a schema could be any."""
    try:
        query = parse_one(statement, read=dialect)
    except SqlglotError:
        return frozenset()
    return frozenset(
        f"{table.db}.{table.name}".lower() for table in query.find_all(exp.Table) if table.db
    )


def _opened(env: Environment, ref: str, since: datetime) -> Counter[str]:
    found: Counter[str] = Counter()
    for record in read_operation_audit("v1_asset_preview"):
        payload = record.get("payload")
        if (
            isinstance(payload, dict)
            and payload.get("env") == env
            and payload.get("nessie_ref") == ref
            and datetime.fromisoformat(str(record["timestamp"])) >= since
        ):
            found[str(payload.get("asset_id"))] += 1
    return found


def _queried(env: Environment, ref: str, since: datetime) -> Counter[str]:
    if not get_process_settings().api_database_url:
        return Counter()
    from phlo_api.query_history import count_query_statements

    try:
        dialect = resolve_read_only_query()[1].sql_dialect
    except ReadOnlyQueryUnavailable:
        return Counter()
    found: Counter[str] = Counter()
    for statement, times in count_query_statements(env, ref, since):
        for relation in tables_read(statement, dialect):
            found[relation] += times
    return found


def _count_uses(env: Environment, ref: str, tables: Mapping[str, Table]) -> Counter[str]:
    since = datetime.now(UTC) - timedelta(days=USED_DAYS)
    counts: Counter[str] = Counter()
    try:
        counts.update(_opened(env, ref, since))
    except (OSError, ValueError, TypeError, KeyError):
        logger.warning("opened_tables_unreadable", exc_info=True)
    try:
        queried = _queried(env, ref, since)
    except BackendUnavailableError:
        logger.warning("query_history_unavailable", exc_info=True)
        queried = Counter()
    for asset, table in tables.items():
        if table.relation:
            counts[asset] += queried[table.relation.lower()]
    return counts


async def uses(
    tables: Mapping[str, Table], env: Environment, target: EnvironmentTarget
) -> Counter[str]:
    """How often each table was queried or opened in the last week."""

    async def work() -> Counter[str]:
        return await run_sync(_count_uses, env, target.nessie_ref, tables)

    return await _uses.get((env, target.nessie_ref), work)


# -- finding -----------------------------------------------------------------------------


def _words(table: str) -> list[str]:
    return [word for word in table.lower().replace("/", "_").split("_") if word]


def did_you_mean(query: str, names: Iterable[str]) -> str | None:
    """The query with each word that nothing has replaced by the nearest one that something has."""
    known: Counter[str] = Counter()
    for name in names:
        known.update({name.lower(), *_words(name)})
    everything = "\n".join(known)
    changed = False
    said: list[str] = []
    for word in query.lower().split():
        if word in everything:
            said.append(word)
            continue
        near = get_close_matches(word, known, n=3, cutoff=0.7)
        if not near:
            return None
        said.append(max(near, key=lambda item: (known[item] > 1, -near.index(item))))
        changed = True
    return " ".join(said) if changed else None


@dataclass(frozen=True, slots=True)
class Found:
    """A table that a search found, and the column that was needed to find it."""

    column: str | None


def where_found(words: list[str], asset: str, table: Table, columns: Iterable[str]) -> Found | None:
    """How a table has every word, if it does."""
    plain = f"{asset}\n{table.relation or ''}\n{table.description or ''}\n{table.domain}".lower()
    column: str | None = None
    names = list(columns)
    for word in words:
        if word in plain:
            continue
        match = next((name for name in names if word in name.lower()), None)
        if match is None:
            return None
        column = column or match
    return Found(column)
