"""``phlo duckdb``: query the lakehouse in-process and check transform SQL for Trino.

Queries run on this machine with DuckDB against the selected table store; no
service has to be running. ``portability`` checks compiled transform SQL so a
project can move to the Iceberg and Trino stack later without rewriting it.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import click
import duckdb
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import (
    echo_json,
    empty_file_error,
    exclusive_options_error,
    file_read_error,
    json_option,
    missing_query_error,
    user_error,
)
from phlo.cli.sql import is_mutating_sql
from phlo.decimals import plain_decimal

from phlo_duckdb.authorization import get_adapter

DEFAULT_COMPILED = Path("dbt/target/compiled")


def _read_query(query: str | None, file: Path | None) -> str:
    if query and file:
        raise exclusive_options_error("an inline query", "--file")
    if file is not None:
        try:
            sql = file.read_text(encoding="utf-8")
        except OSError as exc:
            raise file_read_error(file) from exc
        if sql.strip():
            return sql
        raise empty_file_error(file)
    if query and query.strip():
        return query
    raise missing_query_error(command_hint='phlo duckdb query "SELECT 1"')


def _format(value: object) -> str:
    return "" if value is None else str(plain_decimal(value))


@click.group(name="duckdb")
def duckdb_group() -> None:
    """Query the lakehouse with DuckDB and check SQL portability."""


@duckdb_group.command(name="query")
@click.argument("query", required=False)
@click.option(
    "--file",
    "query_file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Path to a SQL file to run.",
)
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["table", "csv"]),
    default="table",
    show_default=True,
)
@click.option("--json", "output_json", is_flag=True, help="Return the rows as a structured result.")
def duckdb_query(
    query: str | None, query_file: Path | None, output_format: str, output_json: bool
) -> None:
    """Run SQL with DuckDB on the lakehouse (tables are lake.NAMESPACE.TABLE).

    Example:
        $ phlo duckdb query "SELECT count(*) FROM raw.events"
    """
    from phlo_duckdb.engine import DuckDBEngine

    sql = _read_query(query, query_file)
    mutating = is_mutating_sql(sql)
    if mutating:
        enforce_surface_mutation_authorization("duckdb.query", get_adapter)
    engine = DuckDBEngine(read_only=not mutating)
    with _errors_in_words(), engine.connect() as conn:
        cursor = conn.execute(sql)
        columns = [column[0] for column in cursor.description or []]
        rows = cursor.fetchall() if columns else []
    if output_json:
        keys = _told_apart(columns)
        show.raw(json.dumps([dict(zip(keys, row, strict=True)) for row in rows], default=_format))
        return
    lines = [columns] if columns else []
    lines.extend([_format(value) for value in row] for row in rows)
    if output_format == "csv":
        text = io.StringIO()
        csv.writer(text, lineterminator="\n").writerows(lines)
        show.raw(text.getvalue(), nl=False)
        return
    if sys.stdout.isatty() and lines:
        show.table(lines[0], lines[1:])
        return
    for line in lines:
        show.raw("\t".join(line))


def _told_apart(columns: list[str]) -> list[str]:
    """The names with ``_1``, ``_2`` and so on after one that came before, as DuckDB adds."""
    keys: list[str] = []
    for column in columns:
        key, count = column, 0
        while key in keys or (count and key in columns):
            count += 1
            key = f"{column}_{count}"
        keys.append(key)
    return keys


@contextmanager
def _errors_in_words() -> Generator[None, None, None]:
    """Report what DuckDB says, about the lakehouse or the query, without a traceback."""
    try:
        yield
    except duckdb.Error as exc:
        raise user_error(f"DuckDB could not run the query: {exc}") from exc


@duckdb_group.command(name="tables")
@click.option(
    "--json", "output_json", is_flag=True, help="Return the tables as a structured result."
)
def duckdb_tables(output_json: bool) -> None:
    """List the lakehouse's tables."""
    from phlo_duckdb.engine import DuckDBEngine

    engine = DuckDBEngine(read_only=True)
    with _errors_in_words(), engine.connect() as conn:
        rows = conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_catalog = current_database() ORDER BY 1, 2"
        ).fetchall()
    if output_json:
        show.raw(json.dumps({"tables": [f"{namespace}.{table}" for namespace, table in rows]}))
        return
    for namespace, table in rows:
        show.line(f"{namespace}.{table}")


@duckdb_group.command(name="portability")
@click.argument("paths", nargs=-1, type=click.Path(exists=True, path_type=Path))
@json_option
def duckdb_portability(output_json: bool, paths: tuple[Path, ...]) -> None:
    """Check SQL files run unchanged on Trino (default: compiled dbt models).

    Run `phlo dbt compile` first so dbt's Jinja is rendered.
    """
    from phlo_duckdb.portability import check_paths

    targets = list(paths)
    if not targets:
        if not DEFAULT_COMPILED.exists():
            raise user_error(
                f"{DEFAULT_COMPILED} does not exist; compile the dbt project or pass SQL paths.",
                run="phlo dbt compile",
                reason_code="compiled_sql_missing",
            )
        targets = [DEFAULT_COMPILED]
    checked, issues = check_paths(targets)
    if output_json:
        echo_json(
            {
                "checked": checked,
                "portable": not issues,
                "issues": [
                    {
                        "source": str(issue.source),
                        "statement": issue.statement,
                        "reason": issue.reason,
                        "trino_form": issue.target_reading or None,
                    }
                    for issue in issues
                ],
            }
        )
        if issues:
            show.raw(
                f"{show.count(len(issues), 'statement')} in {show.count(checked, 'file')} would not run "
                "unchanged on Trino.",
                err=True,
            )
            raise SystemExit(1)
        return
    for issue in issues:
        show.line(f"{issue.source}: statement {issue.statement}: {issue.reason}")
        if issue.target_reading:
            show.line(f"    Trino form: {issue.target_reading}")
    if issues:
        raise click.ClickException(
            f"{show.count(len(issues), 'statement')} in {show.count(checked, 'file')} would not "
            "run on Trino as it is."
        )
    show.done(f"All SQL runs on Trino as it is, in {show.count(checked, 'file')}")
