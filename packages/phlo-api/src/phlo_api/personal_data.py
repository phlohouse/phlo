"""What phlo found when it looked for personal data, for Observatory and for SQL.

The names of columns are looked at each time someone asks. Reading values of every
table takes a while, so that runs behind the page, and what it found is kept with
Observatory's other state: the kind of data and how many values fit, and no value.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from phlo.application.personal_data import (
    ANSWER,
    Decided,
    Suggestion,
    as_rows,
    look_at_table,
    suggest,
)
from phlo.capabilities.catalog_columns import list_columns
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryEngine,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import resolve_read_only_query
from phlo.column_origins import Origin
from phlo.config.project import get_environment_targets
from phlo.logging import get_logger
from phlo.rbac.show import Answer
from phlo.rbac.statements import Tables
from phlo.security.labels import PERSONAL, Unsure
from phlo.security.personal_data import Finding
from phlo.security.policies_now import settings_now
from phlo.security.reader import reading_as

from phlo_api import engine_columns
from phlo_api.api.operation_controls import project_root
from phlo_api.errors import BackendUnavailableError, NotFoundError, PhloApiError
from phlo_api.observatory_api.observatory_durable_state import load_collection, mutate_collection
from phlo_api.sql_access import QUERY, DataAccess
from phlo_api.v1_contract import EnvironmentTarget

logger = get_logger(__name__)

_KEPT = "personal_data"
Columns = Mapping[str, str]


@dataclass
class Going:
    """A look at every table that runs now, or ended without a result."""

    total: int = 0
    done: int = 0
    failed: str | None = None
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


_going: dict[str, Going] = {}


@dataclass(frozen=True)
class Known:
    """A column that someone decided about, or that is made from one."""

    table: str
    column: str
    # Whether it has the label ``personal``, and the column that it has that from.
    personal: bool
    made_from: Origin | None
    # Whether a rule hides it from someone.
    hidden: bool


@dataclass(frozen=True)
class Found:
    """What to decide about, and how far phlo has looked."""

    suggestions: list[Suggestion]
    # Cleared columns that the tables still have, as table and column.
    cleared: list[tuple[str, str]]
    # Columns that are known to be personal or that a rule hides from someone.
    known: list[Known]
    # From whom a rule hides personal data by its label, in words.
    hidden_from: str | None
    # Tables that are made from personal data in a way that phlo cannot follow.
    not_followed: list[Unsure]
    # Tables that values were read of, out of those that were asked about.
    read: int
    tables: int
    # Tables whose values could not be read the last time.
    unread: list[str]
    # When phlo last finished looking at every table.
    looked_at: str | None
    going: Going | None


def forget() -> None:
    """Drop what is remembered about looks that ran."""
    _going.clear()


# -- what is kept ------------------------------------------------------------------------------


def _record(env: str) -> dict[str, Any]:
    return next(
        (one for one in load_collection(project_root(), _KEPT) if one.get("env") == env),
        {"env": env, "looked_at": None, "tables": {}},
    )


def _keep(env: str, tables: Mapping[str, dict[str, Any]], *, all_at: str | None = None) -> None:
    """Keep what was found in ``tables``: beside the rest, or with ``all_at`` in its place."""

    def change(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        now = next((one for one in items if one.get("env") == env), {})
        others = {} if all_at else now.get("tables", {})
        kept = {
            "env": env,
            "looked_at": all_at or now.get("looked_at"),
            "tables": {**others, **tables},
        }
        return [*(one for one in items if one.get("env") != env), kept]

    mutate_collection(project_root(), _KEPT, change)


def _to_keep(columns: Columns, found: Mapping[str, Finding | None]) -> dict[str, Any]:
    return {
        "columns": {
            name: {"type": columns[name], "found": asdict(one) if one else None}
            for name, one in found.items()
        }
    }


_UNREAD: dict[str, Any] = {"columns": {}, "unread": True}


def _still_true(kept: Mapping[str, Any], columns: Columns) -> dict[str, Finding | None]:
    """What was found in the columns that are still there with the same type."""
    looked: dict[str, Finding | None] = {}
    for name, one in kept.get("columns", {}).items():
        if columns.get(name) == one["type"]:
            looked[name] = Finding(**one["found"]) if one["found"] else None
    return looked


# -- asking ------------------------------------------------------------------------------------


def _target(env: str) -> EnvironmentTarget:
    try:
        return get_environment_targets()[env]
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise BackendUnavailableError("Environment mapping is unavailable.") from exc


def _decided() -> Decided:
    try:
        return Decided.of(settings_now(project_root()))
    except (OSError, ValueError) as exc:
        raise BackendUnavailableError(f"The project's rules cannot be read: {exc}") from exc


async def _held(access: DataAccess, table: str | None) -> dict[str, dict[str, str]]:
    """The columns of the tables that this person may know of."""
    target = _target(access.env)
    held = await asyncio.shield(engine_columns.read_columns(access.env, target))
    if table is not None:
        name = table.lower()
        if name not in held:
            # A run can have made it a moment ago.
            engine_columns.forget()
            held = await asyncio.shield(engine_columns.read_columns(access.env, target))
        held = {name: held[name]} if name in held else {}
    if access.may_know_everything():
        return dict(held)
    return {name: columns for name, columns in held.items() if access.may_know(name)}


async def found(access: DataAccess, table: str | None = None) -> Found:
    """What is known now, about one table or all of them."""
    held = await _held(access, table)
    decided = await asyncio.to_thread(_decided)
    record = await asyncio.to_thread(_record, access.env)
    kept = record["tables"]
    looked = {
        name: _still_true(kept[name], columns) for name, columns in held.items() if name in kept
    }
    return Found(
        suggestions=suggest(held, decided, looked),
        cleared=[
            (name, column)
            for name, columns in sorted(held.items())
            for column in columns
            if column.lower() in decided.cleared(name)
        ],
        known=_known(held, decided),
        hidden_from=decided.hidden_from,
        not_followed=[
            one for one in decided.labels.unsure if one.table in held and PERSONAL in one.labels
        ],
        read=sum(1 for name in held if name in kept and not kept[name].get("unread")),
        tables=len(held),
        unread=sorted(name for name in held if kept.get(name, {}).get("unread")),
        looked_at=record["looked_at"],
        going=_going.get(access.env),
    )


def _known(held: Mapping[str, Columns], decided: Decided) -> list[Known]:
    known = []
    for name, columns in sorted(held.items()):
        hidden = decided.hidden(name)
        for column in columns:
            labels = decided.labels.of(name, column)
            if PERSONAL in labels or column.lower() in hidden:
                known.append(
                    Known(
                        name,
                        column,
                        personal=PERSONAL in labels,
                        made_from=labels.get(PERSONAL),
                        hidden=column.lower() in hidden,
                    )
                )
    return known


# -- looking -----------------------------------------------------------------------------------


def _engine(env: str) -> tuple[ReadOnlyQueryEngine, str]:
    try:
        _, engine = resolve_read_only_query()
        return engine, engine.scope(env, _target(env).nessie_ref)
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc


async def look_at_one(access: DataAccess, table: str) -> None:
    """Read some values of one table, and keep what they say."""
    held = await _held(access, table)
    if not held:
        raise NotFoundError("The query engine has no such table.")
    ((name, columns),) = held.items()
    access.require_read([name])
    engine, scope = _engine(access.env)
    decided = await asyncio.to_thread(_decided)
    try:
        with reading_as(access.reader):
            seen = await look_at_table(engine, scope, name, decided.open_columns(name, columns))
    except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        raise BackendUnavailableError(f"The values of {name} could not be read. {exc}") from exc
    await asyncio.to_thread(_keep, access.env, {name: _to_keep(columns, seen)})


async def look_at_all(access: DataAccess) -> bool:
    """Begin to read some values of every table. False when that is going on already."""
    going = _going.get(access.env)
    if going is not None and going.running:
        return False
    engine, scope = _engine(access.env)
    going = _going[access.env] = Going()
    going.task = asyncio.create_task(_look_at_all(going, access, engine, scope))
    return True


async def _look_at_all(
    going: Going, access: DataAccess, engine: ReadOnlyQueryEngine, scope: str
) -> None:
    try:
        # What was added a moment ago counts too.
        held = await list_columns(engine, scope)
        engine_columns.forget()
        decided = await asyncio.to_thread(_decided)
        mine = {name: columns for name, columns in held.items() if access.may(QUERY, name)}
        going.total = len(mine)
        tables: dict[str, dict[str, Any]] = {}
        # One after the other: people who run queries meanwhile come first.
        for name, columns in mine.items():
            tables[name] = _UNREAD
            with (
                suppress(ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded, ValueError),
                reading_as(access.reader),
            ):
                seen = await look_at_table(engine, scope, name, decided.open_columns(name, columns))
                tables[name] = _to_keep(columns, seen)
            going.done += 1
        if tables and all(one is _UNREAD for one in tables.values()):
            raise BackendUnavailableError("The query engine did not let phlo read any table.")
        at = datetime.now(UTC).isoformat()
        await asyncio.to_thread(_keep, access.env, tables, all_at=at)
    except (PhloApiError, ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        going.failed = str(exc)
    except Exception:
        logger.exception("personal_data_look_failed", env=access.env)
        going.failed = "phlo could not finish. The log of the API says why."


# -- SHOW PERSONAL DATA ------------------------------------------------------------------------


async def shown(access: DataAccess, tables: Tables | None) -> Answer:
    """The answer to SHOW PERSONAL DATA. Asked about one table, it reads that first."""
    pattern = tables.pattern if tables is not None else "*"
    one = None if pattern.endswith("*") else pattern
    if one is not None:
        await look_at_one(access, one)
    known = await found(access, one)
    schema = pattern.partition(".")[0] if pattern.endswith(".*") else None
    return Answer.of(
        ANSWER,
        as_rows(
            item
            for item in known.suggestions
            if schema is None or item.table.partition(".")[0] == schema
        ),
    )
