"""``phlo query``: run one read-only SQL query on the selected query engine.

The same path as the Observatory Query page: the engine validates the SQL, so
access policies, masking and limits apply, and ``FROM semantic.metrics`` reads
the project's metrics. No engine is named here, so it works on every stack.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.cli._local_user import local_user
from phlo.cli.commands._query_client import run_in_query_client
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope, only_looks, user_error
from phlo.decimals import plain_decimal

_MAX_ROWS = 10_000  # phlo.semantic.run.MAX_ROW_LIMIT, without importing sqlglot for --help
_DEFAULT_QUERY_ROWS = 100


@click.command("query", cls=PhloCommand)
@click.argument("sql", required=False)
@click.option("--tables", is_flag=True, help="List the tables you can query instead.")
@click.option("--env", default=None, help="Environment to read (default: the project's).")
@click.option("--engine", default=None, help="Query engine (default: the selected one).")
@click.option(
    "--limit",
    type=click.IntRange(1, _MAX_ROWS),
    default=None,
    help=f"Rows to return (default: {_DEFAULT_QUERY_ROWS}, or {_MAX_ROWS:,} tables with --tables).",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the query engine client service."
)
@only_looks
def query_cmd(
    sql: str | None,
    tables: bool,
    env: str | None,
    engine: str | None,
    limit: int | None,
    output_json: bool,
    local: bool,
) -> None:
    """Run one read-only SQL query on the lakehouse and print the rows.

    SQL is a single SELECT, or - to read it from standard input. SELECT ...
    FROM semantic.metrics reads the metrics defined in domains/*/metrics/*.yml. ai_classify,
    ai_filter, ai_extract and ai_complete ask your project's model about texts.
    """
    if tables == (sql is not None):
        raise click.UsageError("Give either a SQL query or --tables.")
    if sql == "-":
        sql = sys.stdin.read()
    if not local:
        options = ["--tables"] if tables else []
        for flag, value in (("--env", env), ("--engine", engine), ("--limit", limit)):
            if value is not None:
                options += [flag, str(value)]
        if output_json:
            options.append("--json")
        # After "--", SQL that starts with a comment is not read as an option.
        status = run_in_query_client(["query"], options + (["--", sql] if sql is not None else []))
        if status is not None:
            sys.exit(status)

    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.read_only_query import (
        ReadOnlyQueryInvalid,
        ReadOnlyQueryLimitExceeded,
        ReadOnlyQueryRejected,
        ReadOnlyQueryUnavailable,
    )
    from phlo.semantic.run import list_tables, resolve_semantic_engine, run_sql

    discover_capabilities()
    statement = warning = None
    try:
        selected = resolve_semantic_engine(env, engine)
        if sql is None:
            result = asyncio.run(list_tables(selected, row_limit=limit or _MAX_ROWS))
        else:
            statement, result, warning = asyncio.run(
                run_sql(
                    sql,
                    selected,
                    root=Path.cwd(),
                    person=f"local:{local_user()}",
                    row_limit=limit or _DEFAULT_QUERY_ROWS,
                    on_progress=lambda words: show.note(words, err=True),
                )
            )
    except (ReadOnlyQueryInvalid, ReadOnlyQueryRejected) as exc:
        _fail(str(exc), output_json, "invalid_query")
    except ReadOnlyQueryLimitExceeded:
        _fail(
            "The query went over the time or size limit. Narrow it or lower --limit.",
            output_json,
            "limit_exceeded",
        )
    except ReadOnlyQueryUnavailable as exc:
        _fail(str(exc), output_json, "engine_unavailable")
    if warning is not None:
        show.warning(f"{warning}")
    _print(selected, statement, result, output_json)


def _print(selected: Any, statement: str | None, result: dict[str, Any], output_json: bool) -> None:
    if output_json:
        from phlo.orchestrators.results import json_safe

        show.raw(
            json_envelope(
                data={
                    "engine": selected.name,
                    "dialect": selected.engine.sql_dialect,
                    "env": selected.env,
                    "sql": statement,
                    "columns": result["columns"],
                    "rows": json_safe(result["rows"]),
                    "has_more": result["has_more"],
                }
            )
        )
        return
    names = [column["name"] for column in result["columns"]]
    rows = [
        ["" if row.get(name) is None else str(plain_decimal(row.get(name))) for name in names]
        for row in result["rows"]
    ]
    if show.at_a_terminal():
        if statement is None:
            # What each engine keeps there about itself is no table of the project.
            rows = [row for row in rows if row[0] != "information_schema"]
            names = ["Schema", "Table"]
        show.table(names, rows)
    else:
        # For another program: a tab between values, whatever is in them.
        show.raw("\n".join("\t".join(row) for row in [names, *rows]))
    if result["has_more"]:
        show.note("There are more rows: --limit shows them.", err=True)


def _fail(message: str, output_json: bool, reason: str) -> None:
    if not output_json:
        raise user_error(message, reason_code=reason)
    show.raw(json_envelope(errors=[message], status="error", reason_code=reason))
    sys.exit(1)
