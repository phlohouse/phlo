"""Small SQL helpers for CLI surfaces.

Classification is conservative: literals, quoted identifiers, and
comments are blanked (preserving offsets) before verb extraction so a
mutating verb inside a string can never trigger the mutating verdict,
and only an explicit mutating verb counts as unsafe.
"""

from __future__ import annotations

import re

from phlo.sql_text import runs_what_it_explains, strip_sql_literals_and_comments

_LEADING_COMMENT_PATTERN = re.compile(
    r"""
    \A
    (?:
      \s+
      | --[^\n]*(?:\n|$)
      | /\*.*?\*/
    )+
    """,
    re.DOTALL | re.VERBOSE,
)

_MUTATING_SQL_VERBS = frozenset(
    {
        "ALTER",
        "ATTACH",
        "CALL",
        "COMMENT",
        "COPY",
        "CREATE",
        "DELETE",
        "DENY",
        "DETACH",
        "DROP",
        "EXCHANGE",
        "EXECUTE",
        "GRANT",
        "INSERT",
        "IMPORT",
        "KILL",
        "MERGE",
        "OPTIMIZE",
        "REFRESH",
        "RENAME",
        "REPLACE",
        "REVOKE",
        "SYSTEM",
        "TRUNCATE",
        "UNDROP",
        "UPDATE",
    }
)
_MUTATING_SQL_PATTERN = re.compile(rf"\b({'|'.join(sorted(_MUTATING_SQL_VERBS))})\b")


def _first_sql_verb_from_cleaned(sql: str) -> str:
    stripped = _LEADING_COMMENT_PATTERN.sub("", sql)
    match = re.match(r"([A-Za-z_]+)", stripped)
    return match.group(1).upper() if match else ""


def first_sql_verb(sql: str) -> str:
    """Return the leading SQL verb after whitespace and comments."""
    return _first_sql_verb_from_cleaned(strip_sql_literals_and_comments(sql))


def is_mutating_sql(sql: str) -> bool:
    """Return true when a SQL statement is clearly mutating state."""
    cleaned = strip_sql_literals_and_comments(sql)
    for statement in cleaned.split(";"):
        verb = _first_sql_verb_from_cleaned(statement)
        if verb in _MUTATING_SQL_VERBS:
            return True
        holds_another = verb == "WITH" or runs_what_it_explains(statement)
        if holds_another and _MUTATING_SQL_PATTERN.search(statement.upper()):
            return True
    return False
