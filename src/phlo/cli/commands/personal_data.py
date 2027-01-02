"""``phlo authz personal-data``: which columns look like personal data, and how to hide them.

It looks where Observatory does, through the selected engine's read-only path, so
no engine is named here. Nothing is hidden until someone runs the SQL that it
suggests. Added to the ``phlo authz`` group in :mod:`phlo.cli.commands.authz`.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import click

from phlo.cli import show
from phlo.cli.commands._query_client import run_in_query_client
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope, user_error
from phlo.exceptions import PhloError

if TYPE_CHECKING:
    from phlo.application.personal_data import Suggestion


@click.command("personal-data", cls=PhloCommand)
@click.argument("tables", nargs=-1)
@click.option("--names-only", is_flag=True, help="Go by the names of the columns; read no values.")
@click.option("--env", default=None, help="Environment to read (default: the project's).")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the query engine client service."
)
def personal_data(
    tables: tuple[str, ...], names_only: bool, env: str | None, output_json: bool, local: bool
) -> None:
    """Find columns that look like personal data and are not hidden from anyone.

    TABLES are tables such as sales.customers, or schemas such as sales. Without
    them it looks at every table. It reads up to 1,000 rows of each and shows
    none of their values.

    Examples:
        phlo authz personal-data
        phlo authz personal-data sales gold.customers
    """
    if not local:
        options = [
            *(["--names-only"] if names_only else []),
            *(["--env", env] if env else []),
            *(["--json"] if output_json else []),
        ]
        status = run_in_query_client(["authz", "personal-data"], [*options, "--", *tables])
        if status is not None:
            sys.exit(status)
    try:
        engine, found, unread = asyncio.run(_look(tables, env, names_only=names_only))
    except (PhloError, RuntimeError, ValueError) as exc:
        _fail(str(exc), output_json)
    if output_json:
        show.raw(
            json_envelope(
                data={
                    "engine": engine,
                    "columns": [
                        {
                            "table": one.table,
                            "column": one.column,
                            "type": one.type,
                            "kind": one.kind,
                            "confidence": one.confidence,
                            "why": one.why,
                            "hide_sql": one.hide_sql,
                        }
                        for one in found
                    ],
                    "not_read": unread,
                }
            )
        )
        return
    _print(found, unread)


async def _look(
    tables: Sequence[str], env: str | None, *, names_only: bool
) -> tuple[str, list[Suggestion], list[str]]:
    from phlo.application.discovery import discover_capabilities
    from phlo.application.personal_data import Decided, Looked, look_at_table, suggest
    from phlo.capabilities.catalog_columns import list_columns
    from phlo.capabilities.read_only_query import (
        ReadOnlyCatalog,
        ReadOnlyQueryLimitExceeded,
        ReadOnlyQueryUnavailable,
    )
    from phlo.security.policies_now import settings_now
    from phlo.semantic.run import resolve_semantic_engine

    discover_capabilities()
    decided = Decided.of(settings_now(Path.cwd()))
    selected = resolve_semantic_engine(env)
    if not isinstance(selected.engine, ReadOnlyCatalog):
        raise ReadOnlyQueryUnavailable(
            f"The {selected.engine.display_name} query engine cannot list its tables."
        )
    held = await list_columns(selected.engine, selected.scope)
    chosen = held if not tables else _chosen(held, tables)
    looked: dict[str, Looked] = {}
    unread: list[str] = []
    for table, columns in {} if names_only else chosen.items():
        try:
            looked[table] = await look_at_table(
                selected.engine, selected.scope, table, decided.open_columns(table, columns)
            )
        except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded):
            unread.append(table)
    return selected.name, suggest(chosen, decided, looked), unread


def _chosen(held: dict[str, dict[str, str]], names: Sequence[str]) -> dict[str, dict[str, str]]:
    chosen: dict[str, dict[str, str]] = {}
    for name in names:
        wanted = name.lower().removesuffix(".*")
        found = {
            table: columns
            for table, columns in held.items()
            if table == wanted or table.partition(".")[0] == wanted
        }
        if not found:
            raise ValueError(f"There is no table or schema {name}. See phlo query --tables.")
        chosen |= found
    return chosen


def _print(found: Sequence[Suggestion], unread: Sequence[str]) -> None:
    from phlo.application.personal_data import HIDE_PERSONAL, quoted

    if not found:
        show.done("No column looks like personal data that you have not decided about")
    table = None
    for one in found:
        if one.table != table:
            if table:
                show.line()
            show.heading(one.table)
            table = one.table
        sure = "" if one.confidence == "likely" else "maybe "
        show.line(f"  {one.column}: {sure}{one.called}. {one.why}")
        show.line(
            f"    {one.label_sql};"
            if one.label_sql
            else "    phlo cannot hide it, because its name or that of its table is not plain."
        )
    if found:
        first = found[0]
        show.line()
        show.line(
            "To label a column as personal data, run its SQL with phlo authz sql. "
            "Columns that models make from it have the label too."
        )
        if not first.label_hides:
            show.line("This hides all of them, and is needed once:")
            show.line(f"    {HIDE_PERSONAL};")
        show.line("When one is no personal data, say so, and phlo leaves it out:")
        show.line(
            f"    ALTER TABLE {first.table} ALTER COLUMN {quoted(first.column)} "
            "SET NOT PERSONAL DATA;"
        )
    if unread:
        show.warning(f"Could not read values of {show.names(unread)}, so only names count there.")


def _fail(message: str, output_json: bool) -> NoReturn:
    if not output_json:
        raise user_error(message, reason_code="personal_data_failed")
    show.raw(json_envelope(errors=[message], status="error", reason_code="personal_data_failed"))
    sys.exit(1)
