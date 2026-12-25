"""Literals that a SQL parser reads as something else than the engine does."""

from __future__ import annotations

import re

import sqlglot
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

# Dialects where a DECIMAL without precision and scale is DECIMAL(38, 0).
_WHOLE_DECIMALS = frozenset({"trino", "presto", "athena"})
_NUMBER = re.compile(r"[+-]?(?P<whole>\d*)(?:\.(?P<part>\d*))?")


def with_exact_decimals(sql: str, dialect: str | None) -> str:
    """``sql`` with each ``DECIMAL '1.10'`` written as ``CAST('1.10' AS DECIMAL(3, 2))``.

    The literal has the digits of its text. The parser makes it a cast to
    ``DECIMAL``, which in some dialects has no digits after the point, so
    ``1.10`` would become ``1``. Line breaks and everything else stay as they are.
    """
    if dialect not in _WHOLE_DECIMALS or "decimal" not in sql.lower():
        return sql
    try:
        tokens = sqlglot.tokenize(sql, read=dialect)
    except SqlglotError:
        return sql  # The parser that reads it next says what is wrong.
    parts: list[str] = []
    done = 0
    for name, text in zip(tokens, tokens[1:], strict=False):
        if name.token_type is not TokenType.DECIMAL or text.token_type is not TokenType.STRING:
            continue
        digits = _precision_and_scale(text.text)
        if digits is None:
            continue
        between = sql[name.end + 1 : text.start]
        literal = sql[text.start : text.end + 1]
        parts += [sql[done : name.start], "CAST(", between, literal, f" AS DECIMAL{digits})"]
        done = text.end + 1
    return "".join([*parts, sql[done:]])


def _precision_and_scale(text: str) -> tuple[int, int] | None:
    match = _NUMBER.fullmatch(text.strip())
    if match is None:
        return None
    whole, part = match["whole"].lstrip("0"), match["part"] or ""
    if not (match["whole"] or part):
        return None
    return max(len(whole) + len(part), 1), len(part)
