"""``DESCRIBE``, ``SHOW`` and ``EXPLAIN``: statements that look at the lakehouse and change nothing.

Each engine writes and answers these in its own way, and none of them asks who may know of a
table. So a look becomes a query on the engine's own lists, narrowed to what the caller may see.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from phlo.capabilities.read_only_query import ReadOnlyCatalogRelations, ReadOnlyQueryInvalid
from phlo.rbac.statements import is_own_sql
from sqlglot import Dialect
from sqlglot.errors import SqlglotError
from sqlglot.tokens import Token, TokenType

_HELP = (
    "Here you can use DESCRIBE with a table, SHOW TABLES, SHOW TABLES FROM a schema, "
    "SHOW SCHEMAS, and EXPLAIN with a query."
)


@dataclass(frozen=True)
class Look:
    """What a statement asks to see: the columns of a table, or the tables, or the schemas."""

    kind: str
    schema: str | None = None
    table: str | None = None
    like: str | None = None


def _tokens(sql: str, dialect: str) -> list[Token]:
    try:
        return list(Dialect.get_or_raise(dialect).tokenize(sql))
    except SqlglotError:
        return []


def _first(sql: str, dialect: str) -> tuple[str, str]:
    """The first word, and the text after it. Some dialects read that text as one long token."""
    tokens = _tokens(sql, dialect)
    return (tokens[0].text.upper(), sql[tokens[0].end + 1 :]) if tokens else ("", "")


def _word(tokens: list[Token], at: int) -> str:
    return tokens[at].text.upper() if at < len(tokens) else ""


def explained_query(sql: str, dialect: str) -> str | None:
    """The query after ``EXPLAIN``, or None when ``sql`` starts with something else."""
    first, rest = _first(sql, dialect)
    if first != "EXPLAIN":
        return None
    if _word(_tokens(rest, dialect), 0) in {"", "ANALYZE", "ANALYSE", "VERBOSE", "("}:
        raise ReadOnlyQueryInvalid("Write EXPLAIN with only the query after it.")
    return rest.strip()


def _name(tokens: list[Token], scope: str) -> tuple[str | None, str]:
    """Read ``table``, ``schema.table`` or ``catalog.schema.table``."""
    parts = tokens[::2]
    dots = tokens[1::2]
    if (
        not 1 <= len(parts) <= 3
        or len(dots) != len(parts) - 1
        or any(dot.token_type is not TokenType.DOT for dot in dots)
    ):
        raise ReadOnlyQueryInvalid(_HELP)
    names = [part.text for part in parts]
    if len(names) == 3 and names[0].lower() != scope.lower():
        raise ReadOnlyQueryInvalid(f"Leave the catalogue out, or use {scope!r}.")
    return (names[-2] if len(names) > 1 else None), names[-1]


def _shown(tokens: list[Token], scope: str) -> Look:
    if _word(tokens, 0) == "ALL":
        tokens = tokens[1:]
    what, rest = _word(tokens, 0), tokens[1:]
    if what == "COLUMNS" and _word(rest, 0) in {"FROM", "IN"}:
        schema, table = _name(rest[1:], scope)
        return Look("columns", schema, table)
    if what not in {"TABLES", "SCHEMAS", "DATABASES"}:
        raise ReadOnlyQueryInvalid(_HELP)
    like = None
    if len(rest) >= 2 and _word(rest, len(rest) - 2) == "LIKE":
        like, rest = rest[-1].text, rest[:-2]
    schema = None
    if rest and what == "TABLES" and _word(rest, 0) in {"FROM", "IN"}:
        catalog, schema = _name(rest[1:], scope)
        if catalog is not None and catalog.lower() != scope.lower():
            raise ReadOnlyQueryInvalid(f"Leave the catalogue out, or use {scope!r}.")
    elif rest:
        raise ReadOnlyQueryInvalid(_HELP)
    return Look("tables" if what == "TABLES" else "schemas", schema, like=like)


def read_look(sql: str, *, dialect: str, scope: str) -> Look | None:
    """What a ``DESCRIBE`` or ``SHOW`` asks for, or None when ``sql`` is something else."""
    if is_own_sql(sql):
        return None
    first, text = _first(sql, dialect)
    if first not in {"DESCRIBE", "DESC", "SHOW"}:
        return None
    tokens = _tokens(text, dialect)
    while tokens and tokens[-1].token_type is TokenType.SEMICOLON:
        tokens.pop()
    if any(token.token_type is TokenType.SEMICOLON for token in tokens):
        raise ReadOnlyQueryInvalid("Run one statement at a time.")
    if first == "SHOW":
        return _shown(tokens, scope)
    rest = tokens[1:] if _word(tokens, 0) in {"TABLE", "VIEW"} else tokens
    return Look("columns", *_name(rest, scope))


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _same(column: str, value: str) -> str:
    return f"lower({column}) = {_text(value.lower())}"


async def look_sql(
    look: Look,
    relations: ReadOnlyCatalogRelations,
    read: Callable[[str, int], Awaitable[dict[str, Any]]],
) -> str:
    """The query that answers ``look``. ``relations`` hold only what the caller may see."""
    like = "" if look.like is None else f" LIKE {_text(look.like)}"
    if look.kind == "schemas":
        where = f" WHERE schema_name{like}" if like else ""
        return (
            f"SELECT schema_name FROM ({relations.schemas}) AS looked{where} ORDER BY schema_name"
        )
    wanted = [_same("table_schema", look.schema)] if look.schema is not None else []
    if look.kind == "tables":
        wanted += [f"table_name{like}"] if like else []
        where = f" WHERE {' AND '.join(wanted)}" if wanted else ""
        return (
            f"SELECT table_schema, table_name, table_type FROM ({relations.tables}) AS looked"
            f"{where} ORDER BY table_schema, table_name"
        )
    assert look.table is not None
    wanted.append(_same("table_name", look.table))
    found = await read(
        f"SELECT table_schema, table_name FROM ({relations.tables}) AS looked "
        f"WHERE {' AND '.join(wanted)} ORDER BY table_schema LIMIT 3",
        2,
    )
    rows = found["rows"]
    if not rows:
        name = f"{look.schema}.{look.table}" if look.schema else look.table
        raise ReadOnlyQueryInvalid(f"There is no table or view {name} that you can see.")
    if len(rows) > 1:
        both = " and ".join(f"{row['table_schema']}.{row['table_name']}" for row in rows)
        raise ReadOnlyQueryInvalid(f"Say which one you mean: there is {both}.")
    return (
        f"SELECT column_name, data_type, is_nullable FROM ({relations.columns}) AS looked "
        f"WHERE table_schema = {_text(str(rows[0]['table_schema']))} "
        f"AND table_name = {_text(str(rows[0]['table_name']))} ORDER BY ordinal_position"
    )


__all__ = ["Look", "explained_query", "look_sql", "read_look"]
