"""Reading SQL as text: what is left of it without strings, quoted names and comments."""

from __future__ import annotations

import re


def strip_sql_literals_and_comments(sql: str) -> str:
    """Return SQL with string literals, quoted identifiers, and comments blanked."""
    out: list[str] = []
    i = 0
    quote = ""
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
        elif quote:
            if ch == quote:
                if nxt == quote:
                    out.extend([" ", " "])
                    i += 2
                    continue
                quote = ""
            out.append(" ")
        elif (ch, nxt) in {("-", "-"), ("/", "*")}:
            in_line_comment = ch == "-"
            in_block_comment = ch == "/"
            out.extend([" ", " "])
            i += 2
            continue
        elif ch in "'\"`":
            quote = ch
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
