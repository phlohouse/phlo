"""Tables worth making: from what people keep asking, or from what is there."""

from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from phlo.capabilities.model_providers import ModelUnavailable
from phlo.config.process import get_process_settings
from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from phlo_api.api.v1 import _targets
from phlo_api.assistant.asking import TEXT, Asking, answer_shape, many, read_sql
from phlo_api.assistant.schema_text import KnownTable, known_tables, pick_tables
from phlo_api.assistant.sql import looked_over, schema_words, tables_named
from phlo_api.errors import BackendUnavailableError
from phlo_api.incidents import statements_by_person

_LOOKED_BACK = timedelta(days=30)
# Asked less often than this, a query is no habit yet.
_OFTEN = 3
_MOST_IDEAS = 5
# As with other SQL, a small model finds the right table once it is told which one has a column.
_TRIES = 3
_FROM_THE_TABLES = 3
_NAME = re.compile(r"[^a-z0-9]+")
_IDEA = answer_shape(
    name=TEXT,
    why=TEXT,
    sql=TEXT,
    columns=many(answer_shape(name=TEXT, text=TEXT)),
    checks=many(TEXT),
)
_TASK = """You design tables for a data lakehouse, written as one {dialect} select each.
Use only the tables and columns that are listed, with tables always as schema.table.
The table is built once a day for everybody, so leave out filters on one date, one person or one \
place, limits and orderings: whoever reads the table can add those. Keep filters that say what \
counts. Join a table only for a column that is needed. Weeks, months and years are the date on \
which they start, from date_trunc. End with a select that names every column, never *, each with a short name in lower case \
with underscores.
In "name", put a short name for the table in the same style, without a schema.
In "why", say in one or two short sentences what it saves people, for someone who does not read SQL.
In "columns", describe each column of the select in one short sentence.
In "checks", put one or two short sentences on what a person should check before using it, such as \
what it leaves out. Leave it empty when there is nothing."""


_NOT_ADDED_UP = (
    "It has no group by, so a week or month has many rows instead of one with everything added up."
)


@dataclass
class _Habit:
    """The same question, asked again and again with other dates and names in it."""

    times: int = 0
    people: set[str] = field(default_factory=set)
    # How often each wording was used, and by whom.
    wordings: Counter[str] = field(default_factory=Counter)
    by: defaultdict[str, set[str]] = field(default_factory=lambda: defaultdict(set))


async def suggest_models(asking: Asking) -> dict[str, Any]:
    """Drafts of new models, the ones that save the most first."""
    await asking.doing("Looking at your tables")
    tables = await known_tables(asking.lookups)
    if not tables:
        raise ModelUnavailable("There are no tables that you may query yet.")
    engine = await asking.lookups.engine()
    dialect = engine["sql_dialect"]
    task = _TASK.format(dialect=engine["display_name"])
    result: dict[str, Any] = {"items": [], "asked": 0, "days": _LOOKED_BACK.days}
    asking.show("names", "types", "descriptions")

    async def draft(want: str, habit: _Habit | None, about: Sequence[KnownTable]) -> None:
        text = f"{schema_words(about)}\n\n{want}"
        if taken := [item["name"] for item in result["items"]]:
            text += f"\nThere are drafts of {', '.join(taken)} already, so make something else."
        ask, answer, problem, repeats = text, {}, None, []
        for left in reversed(range(_TRIES)):
            answer = await asking.ask_for(task, ask, _IDEA, sql=True)
            sql = read_sql(str(answer["sql"]))[0]
            problem, repeats, wrong = await looked_over(asking, sql, dialect, tables)
            if not wrong and not _columns(sql, dialect):
                problem = wrong = "It has to end with a select that names its columns."
            if not wrong and _not_added_up(sql, dialect):
                wrong = _NOT_ADDED_UP
                repeats = [wrong]
            if not wrong or not left:
                break
            ask = f"{text}\n\nYou wrote this:\n{sql}\n\n{wrong}\nWrite it without that mistake."
        idea = _idea(answer, habit, problem, dialect, tables)
        idea["checks"] += repeats
        if idea["name"] not in taken:
            result["items"].append(idea)
        await asking.so_far(result)

    if said := (asking.given.get("text") or "").strip():
        await asking.doing("Drafting the model")
        await draft(f"Make the table that this describes: {said}", None, pick_tables(tables, said))
        return result

    await asking.doing("Looking at what people asked")
    habits = await _habits(asking, dialect, tables)
    result["asked"] = sum(habit.times for habit in habits)
    if habits:
        asking.show("queries that are asked again and again")
    for number, habit in enumerate(habits, start=1):
        await asking.doing(f"Drafting {number} of {len(habits)}")
        wording = habit.wordings.most_common(1)[0][0]
        named = tables_named(wording, dialect, tables)
        await draft(
            f"People asked this {habit.times} times, with other values in it:\n{wording}\n\n"
            "Make the table that would have saved them the work.",
            habit,
            pick_tables(tables, wording, named),
        )
    if not habits:
        for number in range(1, _FROM_THE_TABLES + 1):
            await asking.doing(f"Drafting {number} of {_FROM_THE_TABLES}")
            await draft(
                "Make one table that would answer questions people are likely to have, and that "
                "none of these tables answers yet. Add up or join what is there.",
                None,
                pick_tables(tables, ""),
            )
    return result


def _not_added_up(sql: str, dialect: str) -> bool:
    """Whether it names weeks or months, and yet has a row for each day in them."""
    query = parse_one(sql, read=dialect)
    return (
        isinstance(query, exp.Select)
        and any(item.find(exp.DateTrunc, exp.TimestampTrunc) for item in query.selects)
        and not (query.args.get("group") or query.args.get("distinct"))
    )


def _tidy(sql: str, dialect: str) -> str:
    """The query as the engine was asked about it.

    A query is read and written again before it reaches the engine, which puts small mistakes
    right. A file of the project is built as it is, so it needs the version without them.
    """
    try:
        return parse_one(sql, read=dialect).sql(dialect=dialect, pretty=True)
    except SqlglotError:
        return sql


def _idea(
    answer: dict[str, Any],
    habit: _Habit | None,
    problem: str | None,
    dialect: str,
    tables: Sequence[KnownTable],
) -> dict[str, Any]:
    sql = _tidy(read_sql(str(answer["sql"]))[0], dialect)
    name = _NAME.sub("_", str(answer["name"]).lower().split(".")[-1]).strip("_")[:63]
    if not name or not name[0].isalpha():
        name = f"table_{name}".rstrip("_")
    said = {
        str(item.get("name", "")).lower(): " ".join(str(item.get("text", "")).split())
        for item in answer["columns"]
        if isinstance(item, dict)
    }
    return {
        "name": name,
        "why": " ".join(str(answer["why"]).split()),
        "times": habit.times if habit else 0,
        "people": len(habit.people) if habit else 0,
        "sql": sql,
        "problem": problem,
        # The names come from the SQL, and the model only says what they are.
        "columns": [
            {"name": column, "text": said.get(column.lower(), "")}
            for column in _columns(sql, dialect)
        ],
        "checks": [text for item in answer["checks"] if (text := " ".join(str(item).split()))],
        "built_from": tables_named(sql, dialect, tables),
    }


def _columns(sql: str, dialect: str) -> list[str]:
    try:
        query = parse_one(sql, read=dialect)
    except SqlglotError:
        return []
    return [name for name in getattr(query, "named_selects", []) if name != "*"]


async def _habits(asking: Asking, dialect: str, tables: Sequence[KnownTable]) -> list[_Habit]:
    """What is asked often enough. Only of tables that the person asking may know of."""
    if not get_process_settings().api_database_url:
        return []
    env = asking.lookups.env
    since = datetime.now(UTC) - _LOOKED_BACK
    try:
        asked = await asyncio.to_thread(
            statements_by_person, env, _targets()[env].nessie_ref, since
        )
    except BackendUnavailableError:
        return []
    return await asyncio.to_thread(
        _group, asked, dialect, {table.name.lower() for table in tables}, asking.person
    )


def _group(
    asked: Sequence[tuple[str, str, int]], dialect: str, known: set[str], person: str
) -> list[_Habit]:
    found: defaultdict[str, _Habit] = defaultdict(_Habit)
    for statement, actor, times in asked:
        try:
            query = parse_one(statement, read=dialect)
        except SqlglotError:
            continue
        if not isinstance(query, exp.Query) or not _is_work(query):
            continue
        made = {cte.alias.lower() for cte in query.find_all(exp.CTE)}
        read = {
            f"{table.db}.{table.name}".lower()
            for table in query.find_all(exp.Table)
            if table.db or table.name.lower() not in made
        }
        if not read or not read <= known:
            continue
        shape = query.transform(_blank).sql(dialect=dialect, normalize=True, comments=False)
        habit = found[shape]
        habit.times += times
        habit.people.add(actor)
        habit.wordings[statement] += times
        habit.by[statement].add(actor)
    often = sorted(
        (habit for habit in found.values() if habit.times >= _OFTEN), key=lambda item: -item.times
    )[:_MOST_IDEAS]
    for habit in often:
        shown = {
            wording
            if person in habit.by[wording] or len(habit.by[wording]) > 1
            # What someone else alone looked for stays theirs.
            else _without_values(wording, dialect): times
            for wording, times in habit.wordings.items()
        }
        habit.wordings = Counter(shown)
    return often


def _is_work(query: exp.Query) -> bool:
    """It adds up or joins. Looking at a table's rows needs no table of its own."""
    return any(
        query.find(kind) is not None for kind in (exp.Group, exp.AggFunc, exp.Join, exp.Window)
    )


def _blank(node: exp.Expr) -> exp.Expr:
    return exp.Placeholder() if isinstance(node, exp.Literal) else node


def _without_values(sql: str, dialect: str) -> str:
    return (
        parse_one(sql, read=dialect)
        .transform(_blank)
        .sql(dialect=dialect, pretty=True, comments=False)
    )


__all__ = ["suggest_models"]
