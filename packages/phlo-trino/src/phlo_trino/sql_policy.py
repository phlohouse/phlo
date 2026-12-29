"""Main-write protection at the Trino statement submission boundary."""

from __future__ import annotations

import re

from phlo.cli.sql import first_sql_verb
from phlo.plugins.observatory_settings import get_operational_settings
from phlo.sql_text import runs_what_it_explains
from sqlglot import exp, parse
from sqlglot.errors import ParseError

_BLANK = r"(?:\s|--[^\n]*\n|/\*.*?\*/)"
_EXPLAIN_ANALYZE = re.compile(
    rf"{_BLANK}*EXPLAIN{_BLANK}+ANALYZE{_BLANK}+(?:VERBOSE{_BLANK}+)?", re.IGNORECASE | re.DOTALL
)


def require_governed_sql(sql: str, *, ref: str | None, catalog: str | None) -> None:
    """Allow reads and provably branch-scoped writes when main is protected."""
    if not get_operational_settings().protect_main:
        return
    if explained := _EXPLAIN_ANALYZE.match(sql):
        sql = sql[explained.end() :]  # It runs the statement, so that one's rules count.
    try:
        statements = [item for item in parse(sql, read="trino") if item is not None]
    except ParseError as exc:
        raise PermissionError(
            "Protected SQL must have a verifiable read or branch-write intent."
        ) from exc
    if len(statements) != 1:
        raise PermissionError("Protected SQL requires exactly one statement.")
    statement = statements[0]
    if _only_describes(statement, sql):
        return
    tables = [table for table in statement.find_all(exp.Table) if not _names_a_schema(table)]
    if any(not isinstance(table.this, exp.Identifier) for table in tables):
        raise PermissionError(
            "Connector passthrough and table functions cannot prove main-write protection."
        )
    if isinstance(statement, (exp.Query, exp.Values)) and not statement.find(exp.DML):
        return
    if not ref or ref == "main":
        raise PermissionError(
            "Direct SQL writes to main are protected; write to a branch and use a signed merge."
        )
    if (
        not isinstance(
            statement,
            (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter),
        )
        or not catalog
        or not (named := list(statement.find_all(exp.Table)))
        or any(table.catalog and table.catalog != catalog for table in named)
    ):
        raise PermissionError(
            "SQL mutation does not prove the selected branch catalogue; use a branch-scoped table operation."
        )


def _only_describes(statement: exp.Expr, sql: str) -> bool:
    """DESCRIBE, SHOW and an EXPLAIN that does not run what it explains."""
    if isinstance(statement, (exp.Describe, exp.Show)):
        return not statement.find(exp.DML)
    if not isinstance(statement, exp.Command):
        return False
    verb = first_sql_verb(sql)
    return verb in {"SHOW", "DESCRIBE", "DESC"} or (
        verb == "EXPLAIN" and not runs_what_it_explains(sql)
    )


def _names_a_schema(table: exp.Table) -> bool:
    """The parser reads the target of CREATE SCHEMA and DROP SCHEMA as a table without a name."""
    kind = str(table.parent.args.get("kind") or "").upper() if table.parent else ""
    return not table.this and isinstance(table.parent, (exp.Create, exp.Drop)) and kind == "SCHEMA"
