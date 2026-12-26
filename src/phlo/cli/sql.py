"""Small SQL helpers for CLI surfaces.

Classification is conservative: literals, quoted identifiers, and
comments are blanked (preserving offsets) before verb extraction so a
mutating verb inside a string can never trigger the mutating verdict,
and only an explicit mutating verb counts as unsafe.
"""

from __future__ import annotations

import re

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


def strip_sql_literals_and_comments(sql: str) -> str:
    """Return SQL with string literals, quoted identifiers, and comments blanked."""
    out: list[str] = []
    i = 0
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False
    length = len(sql)

    while i < length:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < length else ""

        if in_line_comment:
            if ch in "\r\n":
                in_line_comment = False
                out.append(ch)
            else:
                out.append(" ")
        elif in_block_comment:
            if ch == "*" and nxt == "/":
                out.extend([" ", " "])
                in_block_comment = False
                i += 2
                continue
            out.append(" ")
        elif in_single:
            if ch == "'":
                if nxt == "'":
                    out.extend([" ", " "])
                    i += 2
                    continue
                in_single = False
            out.append(" ")
        elif in_double:
            if ch == '"':
                if nxt == '"':
                    out.extend([" ", " "])
                    i += 2
                    continue
                in_double = False
            out.append(" ")
        elif (ch, nxt) in {("-", "-"), ("/", "*")}:
            in_line_comment = ch == "-"
            in_block_comment = ch == "/"
            out.extend([" ", " "])
            i += 2
            continue
        elif ch == "'":
            in_single = True
            out.append(" ")
        elif ch == '"':
            in_double = True
            out.append(" ")
        else:
            out.append(ch)
        i += 1

    return "".join(out)


# EXPLAIN ANALYZE runs the statement that it explains. Postgres and DuckDB also take it
# in brackets: EXPLAIN (ANALYZE, VERBOSE).
_EXPLAIN_ANALYZE_PATTERN = re.compile(r"\s*EXPLAIN\s*(?:\([^)]*\bANALY[SZ]E\b|ANALY[SZ]E\b)")


def runs_what_it_explains(sql: str) -> bool:
    """Whether ``sql`` is an ``EXPLAIN ANALYZE``, which runs its statement."""
    cleaned = strip_sql_literals_and_comments(sql).upper()
    return _EXPLAIN_ANALYZE_PATTERN.match(cleaned) is not None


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
