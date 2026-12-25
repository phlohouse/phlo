"""SQL from plain words, and SQL that did not work put right."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from phlo.capabilities.model_providers import ModelTurn, ModelUnavailable
from sqlglot import exp, parse, parse_one
from sqlglot.errors import OptimizeError, SqlglotError
from sqlglot.optimizer.scope import traverse_scope

from phlo_api.assistant.asking import ERROR_TEXT, Asking, read_sql, sql_is_there
from phlo_api.assistant.schema_text import (
    KnownTable,
    has_it_all,
    known_tables,
    metrics_text,
    pick_tables,
    row_keys,
    semantic_layer,
)

# A small model often names a column that is in another table, and finds it when told.
_TRIES = 3
# A small model that hears the date for no reason answers for that day only.
_TIME = re.compile(
    r"\b(today|yesterday|now|current|recent|ago|since|last|past|this|previous|latest|to date)\b",
    re.IGNORECASE,
)
_DATE = re.compile(r"\d{4}-\d{2}")
_MONTH = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)
# Words that ask for a few rows rather than all.
_FEW = re.compile(
    r"\b(top|first|few|some|limit|sample|example|most|best|least|worst|biggest|largest|smallest"
    r"|highest|lowest|one|single|two|three|four|five|ten|twenty|hundred|last|latest|newest|oldest)\b",
    re.IGNORECASE,
)
_TASK = """You write {dialect} SQL for a data lakehouse.{today}
Use only the tables and columns that are listed, with the names written exactly as they are there \
and tables always as schema.table. Prefer a table in the gold schema when it has what is asked.
Write one query that only reads. Give what you work out a short name. Add a filter on dates or a \
limit only when the question asks for it. When the project says how it counts something, count it \
that way.
Keep the query as short as the question. Read one table when one has everything that is asked. \
Join tables only on the columns that "How the tables belong together" lists, or on an id that both \
have. "Highest first" only means an order by. Only for the highest or lowest of each group, add up \
first in a with query and then rank within the group.
Answer with one or two short sentences for someone who does not read SQL: what the query counts, \
and what it leaves out. Then write the query between ```sql and ```, over several lines, with \
keywords in lower case. Write nothing after it. Do not say that you ran it, because nobody did."""
_CHANGE = """There is SQL in the editor already:
```sql
{sql}
```

{asked}
Change only what is needed, and keep the rest as it is written. In the sentence before the query, \
say what you changed."""


async def write_sql(asking: Asking) -> dict[str, Any]:
    """SQL for what someone wants to know, or a change to the SQL that they have."""
    given = asking.given
    return await sql_for(asking, given["text"], given.get("sql") or "")


async def sql_for(asking: Asking, text: str, now: str = "") -> dict[str, Any]:
    """SQL that answers ``text``, or ``now`` changed the way it says."""
    text, now = text.strip(), now.strip()
    asked = f"Change it like this: {text}" if now else f"Write a query that answers: {text}"
    return await _written(asking, asked, now, search=f"{text} {now}", words=text)


async def fix_sql(asking: Asking) -> dict[str, Any]:
    """The same SQL, without what the engine refused."""
    given = asking.given
    error = (given.get("error") or "").strip()
    asked = "The query engine does not take it. Put it right."
    if error and asking.assistant.settings.show_errors:
        asking.show(ERROR_TEXT)
        asked = f"It failed with this error: {error[:2000]}\nPut it right."
    return await _written(asking, asked, given["sql"], search=given["sql"], broken=True)


async def _written(
    asking: Asking, asked: str, now: str, *, search: str, words: str = "", broken: bool = False
) -> dict[str, Any]:
    await asking.doing("Looking at your tables")
    engine = await asking.lookups.engine()
    dialect = engine["sql_dialect"]
    tables = await known_tables(asking.lookups)
    if not tables:
        raise ModelUnavailable("There are no tables that you may query yet.")
    picked = pick_tables(tables, search, tables_named(now, dialect, tables))
    asking.show("names", "types", "descriptions", *(["the SQL in the editor"] if now else []))
    if broken and (why := await problem_with(asking, now, dialect)):
        asked = f"{asked}\n{_told(why, now, dialect, tables)}"
    await asking.doing("Writing the SQL")
    whole = _CHANGE.format(sql=now, asked=asked) if now else asked
    today = f" Today is {asking.today}." if _TIME.search(words) else ""
    task = _TASK.format(dialect=engine["display_name"], today=today)
    enough = "" if broken else has_it_all(picked, words)
    turns = [ModelTurn("person", "\n\n".join(filter(None, (schema_words(picked), enough, whole))))]
    sql, note, problem, repeats = "", "", None, []
    for left in reversed(range(_TRIES)):
        # In plain text, because a model that was made for SQL knows no other way to answer.
        answer = await asking.ask(task, turns, until=sql_is_there)
        sql, note = read_sql(answer.turn.text)
        problem, repeats, wrong = await looked_over(asking, sql, dialect, tables)
        if words and not problem:
            repeats += not_asked_for(sql, dialect, words, now)
            wrong = "\n".join(repeats)
        if not wrong or not left:
            break
        await asking.doing("Putting it right")
        turns += [
            ModelTurn("model", answer.turn.text or "(nothing)"),
            ModelTurn(
                "person",
                f"{wrong}\nWrite the sentence and the whole query "
                "again without that mistake. Do not mention the mistake.",
            ),
        ]
    if not sql:
        raise ModelUnavailable(note or "The model wrote no SQL. Ask it in other words.")
    return {
        "sql": sql,
        "note": " ".join([note, *repeats]).strip(),
        "problem": problem,
        "tables": tables_named(sql, dialect, tables),
    }


async def looked_over(
    asking: Asking, sql: str, dialect: str, tables: Sequence[KnownTable]
) -> tuple[str | None, list[str], str]:
    """What the engine refuses, what counts rows twice, and both in words for the model."""
    problem = await problem_with(asking, sql, dialect)
    if problem:
        return problem, [], _told(problem, sql, dialect, tables)
    repeats = repeated_rows(sql, dialect, row_keys(semantic_layer()))
    return None, repeats, "\n".join(repeats)


def not_asked_for(sql: str, dialect: str, words: str, now: str = "") -> list[str]:
    """Dates and a limit that a query has and the question does not. ``now`` had what it had."""
    if any(letter.isdigit() for letter in words):
        return []
    found = []
    try:
        query = parse_one(sql, read=dialect)
        dates = {
            literal.this
            for literal in query.find_all(exp.Literal)
            if literal.is_string and _DATE.match(literal.this) and literal.this not in now
        }
        if dates and not _TIME.search(words) and not _MONTH.search(words):
            found.append(f"It keeps only some dates, by {' and '.join(sorted(dates))}.")
        limit = query.args.get("limit")
        if limit and not _FEW.search(words) and "limit" not in now.lower():
            found.append(f"It stops after {limit.expression.sql(dialect)} rows.")
    except SqlglotError:
        return []
    return [f"{one} Nobody asked for that." for one in found]


def _told(problem: str, sql: str, dialect: str, tables: Sequence[KnownTable]) -> str:
    """What the engine refused, with what the tables really have beside it."""
    wrong = missing_columns(sql, dialect, tables)
    return "\n".join([f"The query engine does not take that: {problem[:1500]}", *wrong])


def missing_columns(sql: str, dialect: str, tables: Sequence[KnownTable]) -> list[str]:
    """Which columns a query asks of a table that lacks them, and where they are."""
    known = {table.name.lower(): table for table in tables}
    found: list[str] = []
    try:
        queries = [item for item in parse(sql, read=dialect) if item is not None]
        for scope in (part for query in queries for part in traverse_scope(query)):
            read = {
                alias: known.get(f"{source.db}.{source.name}".lower())
                for alias, source in scope.sources.items()
                if isinstance(source, exp.Table)
            }
            for column in scope.columns:
                held = (
                    [read[column.table]]
                    if column.table in read
                    # Without a table's name it could come from any, also from a query inside.
                    else (
                        []
                        if column.table or len(read) < len(scope.sources)
                        else list(read.values())
                    )
                )
                name = column.name.lower()
                if not held or None in held or name in _named_here(scope.expression):
                    continue
                if any(name in _names_of(table) for table in held if table):
                    continue
                has = " ".join(
                    f"{table.name} has only: {', '.join(table.columns)}." for table in held if table
                )
                there = [table.name for table in tables if name in _names_of(table)]
                also = f" {column.name} is in {', '.join(there[:4])}." if there else ""
                found.append(f"There is no {column.name} there. {has}{also}")
    except (SqlglotError, OptimizeError):
        return []
    return list(dict.fromkeys(found))


def repeated_rows(sql: str, dialect: str, keys: Mapping[str, str]) -> list[str]:
    """Joins that make a row count more than once: of two tables, on the key of neither.

    ``keys`` has the column that is different in each row, for the tables where that is known.
    """
    found = []
    try:
        queries = [item for item in parse(sql, read=dialect) if item is not None]
        for scope in (part for query in queries for part in traverse_scope(query)):
            read = {
                alias: f"{source.db}.{source.name}"
                for alias, source in scope.sources.items()
                if isinstance(source, exp.Table)
            }
            on: dict[tuple[str, ...], list[tuple[exp.Column, exp.Column]]] = {}
            for same in scope.find_all(exp.EQ):
                left, right = same.left, same.right
                if (
                    isinstance(left, exp.Column)
                    and isinstance(right, exp.Column)
                    and left.table != right.table
                    and {left.table, right.table} <= set(read)
                ):
                    on.setdefault(tuple(sorted((left.table, right.table))), []).append(
                        (left, right)
                    )
            for pair, columns in on.items():
                keyed = [(name, keys.get(read[name].lower())) for name in pair]
                used = {(column.table, column.name.lower()) for both in columns for column in both}
                known = [(name, key) for name, key in keyed if key]
                if known and not any((name, key) in used for name, key in known):
                    name, key = known[0]
                    first, second = (read[name] for name in pair)
                    found.append(
                        f"The join of {first} and {second} may count rows more than once, "
                        f"because {read[name]} has one row for each {key}."
                    )
    except (SqlglotError, OptimizeError):
        return []
    return list(dict.fromkeys(found))


def _names_of(table: KnownTable) -> set[str]:
    return {column.lower() for column in table.columns}


def _named_here(query: exp.Expr) -> set[str]:
    """The names that a query gives to columns of its own, which it may order by."""
    return {
        item.alias.lower() for item in getattr(query, "selects", []) if isinstance(item, exp.Alias)
    }


def schema_words(tables: Sequence[KnownTable]) -> str:
    """The tables, how they belong together and how the project counts."""
    metrics = metrics_text(semantic_layer(), [table.name for table in tables])
    return "\n\n".join([*(table.text() for table in tables), *([metrics] if metrics else [])])


async def problem_with(asking: Asking, sql: str, dialect: str) -> str | None:
    """Why this SQL cannot be used, or None. The engine looks at it without running it."""
    try:
        statements = [item for item in parse(sql, read=dialect) if item is not None]
    except SqlglotError as exc:
        return f"It is not valid SQL. {str(exc).splitlines()[0]}"
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        return "It has to be one query that only reads."
    return await asking.lookups.explain(sql)


def tables_named(sql: str, dialect: str, tables: Sequence[KnownTable]) -> list[str]:
    """Which of the tables a query names, also when it cannot be parsed."""
    if not sql:
        return []
    try:
        named = {
            f"{table.db}.{table.name}".lower()
            for query in parse(sql, read=dialect)
            if query is not None
            for table in query.find_all(exp.Table)
        }
    except SqlglotError:
        low = sql.lower()
        return [table.name for table in tables if table.name.lower() in low]
    return [table.name for table in tables if table.name.lower() in named]


__all__ = [
    "fix_sql",
    "problem_with",
    "schema_words",
    "sql_for",
    "tables_named",
    "write_sql",
]
