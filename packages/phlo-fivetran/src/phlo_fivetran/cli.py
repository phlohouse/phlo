"""``phlo fivetran``: look at Fivetran connections and sync one by hand.

Every command signs in with the project secrets ``FIVETRAN_API_KEY`` and
``FIVETRAN_API_SECRET`` (``phlo secrets set``), or the environment variables
of the same names. ``phlo fivetran tables`` prints the ``tables=`` list for a
pipeline and, with ``--dbt-source``, a dbt sources block whose tables point at
the Fivetran asset, so dbt models show the connection as their upstream.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import click
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import echo_json, json_option, user_error
from phlo.exceptions import PhloConfigError

from phlo_fivetran.authorization import get_adapter
from phlo_fivetran.client import FivetranError
from phlo_fivetran.decorator import DEFAULT_API_KEY, DEFAULT_API_SECRET, NAME_PATTERN


def _client() -> Any:
    from phlo_fivetran.client import FivetranClient
    from phlo_fivetran.secrets import SecretLookup

    lookup = SecretLookup()
    try:
        return FivetranClient(
            lookup.resolve(DEFAULT_API_KEY, what="phlo fivetran"),
            lookup.resolve(DEFAULT_API_SECRET, what="phlo fivetran"),
        )
    except PhloConfigError as exc:
        summary = str(exc).splitlines()[0].split(": ", 1)[-1]
        raise user_error(summary, details=list(exc.suggestions or [])) from exc


# What a Fivetran call can raise: API and sync errors, a sync that never finished,
# and configuration errors such as an unset secret.
_FAILURES = (FivetranError, PhloConfigError, TimeoutError)


def _fail(action: str, exc: Exception) -> click.ClickException:
    return user_error(f"could not {action}", details=[str(exc)])


@click.group("fivetran")
def fivetran_group() -> None:
    """Fivetran connections: list them, show their tables and status, sync one."""


@fivetran_group.command("connections")
@click.option("--group", "group_id", help="Only connections of this group (destination).")
@click.option("--json", "as_json", is_flag=True, help="Print JSON.")
def connections_command(group_id: str | None, as_json: bool) -> None:
    """List the connections the API key can see."""
    client = _client()
    try:
        items = client.list_connections(group_id)
    except _FAILURES as exc:
        raise _fail("list Fivetran connections", exc) from exc
    rows = [
        {
            "id": item.get("id"),
            "service": item.get("service"),
            "schema": item.get("schema"),
            "group_id": item.get("group_id"),
            "paused": bool(item.get("paused")),
            "sync_state": (item.get("status") or {}).get("sync_state"),
            "succeeded_at": item.get("succeeded_at"),
        }
        for item in items
    ]
    if as_json:
        show.raw(json.dumps(rows, indent=2))
        return
    if not rows:
        show.line("There are no Fivetran connections.")
        return
    show.table(
        ("Connection", "Service", "Schema", "State", "Last success"),
        [
            (
                row["id"],
                row["service"],
                row["schema"],
                "paused" if row["paused"] else row["sync_state"],
                show.minute(row["succeeded_at"]) if row["succeeded_at"] else "never",
            )
            for row in rows
        ],
    )


@fivetran_group.command("tables")
@click.argument("connection_id")
@click.option(
    "--dbt-source",
    "source_name",
    help="Print a dbt sources block that links these tables to the asset fivetran_<name>.",
)
@json_option
def tables_command(connection_id: str, source_name: str | None, output_json: bool) -> None:
    """Print the destination tables a connection lands, as schema.table."""
    if source_name is not None and not NAME_PATTERN.match(source_name):
        raise user_error("--dbt-source must be lower case letters, digits and underscores")
    client = _client()
    try:
        tables = client.enabled_tables(connection_id)
    except _FAILURES as exc:
        raise _fail(f"read the tables of {connection_id}", exc) from exc
    if output_json:
        echo_json(
            {
                "connection": connection_id,
                "tables": tables,
                **({"dbt_sources": _dbt_sources(source_name, tables)} if source_name else {}),
            }
        )
        return
    if source_name is None:
        for table in tables:
            show.line(table)
        return
    show.raw(_dbt_sources(source_name, tables))


def _dbt_sources(name: str, tables: list[str]) -> str:
    schemas: dict[str, list[str]] = {}
    for table in tables:
        schema, _, table_name = table.partition(".")
        schemas.setdefault(schema, []).append(table_name)
    lines = ["version: 2", "", "sources:"]
    for schema, names in schemas.items():
        lines += [f"  - name: {schema}", f"    schema: {schema}", "    tables:"]
        for table_name in names:
            lines += [
                f"      - name: {table_name}",
                "        meta:",
                f"          phlo_asset_key: fivetran_{name}",
            ]
    return "\n".join(lines)


def _last(moment: datetime | None) -> str:
    return show.minute(moment) if moment else "never"


@fivetran_group.command("status")
@click.argument("connection_id")
@json_option
def status_command(connection_id: str, output_json: bool) -> None:
    """Show a connection's setup, sync state and last sync times."""
    client = _client()
    try:
        connection = client.get_connection(connection_id)
    except _FAILURES as exc:
        raise _fail(f"read Fivetran connection {connection_id}", exc) from exc
    if output_json:
        echo_json(
            {
                "connection": connection.id,
                "service": connection.service,
                "setup_state": connection.setup_state,
                "sync_state": connection.sync_state,
                "paused": bool(connection.paused),
                "schedule": connection.schedule_type,
                "succeeded_at": connection.succeeded_at,
                "failed_at": connection.failed_at,
                "problems": list(connection.problems()),
                "dashboard_url": connection.dashboard_url,
            }
        )
        return
    problems = connection.problems()
    show.answer(
        "✗" if problems else "✓",
        f"{connection.id} ({connection.service}) is {connection.sync_state}",
        [
            ("Setup", connection.setup_state),
            ("Paused", "yes" if connection.paused else None),
            ("Schedule", connection.schedule_type or "unknown"),
            ("Succeeded", _last(connection.succeeded_at)),
            ("Failed", _last(connection.failed_at)),
            ("Problems", "\n".join(problems)),
            ("Dashboard", connection.dashboard_url),
        ],
    )


@fivetran_group.command("sync")
@click.argument("connection_id")
@click.option("--force", is_flag=True, help="Restart a sync that is already running.")
@click.option(
    "--timeout",
    "timeout_seconds",
    type=click.IntRange(min=1),
    default=3 * 3600,
    show_default=True,
    help="Seconds to wait for the sync to finish.",
)
@json_option
@show.while_working(lambda connection_id, **_: f"Syncing {connection_id}")
def sync_command(connection_id: str, force: bool, timeout_seconds: int, output_json: bool) -> None:
    """Start a sync, wait for it to finish, and report how it went.

    This does not record a materialization; use ``phlo run`` on the
    ``fivetran_<name>`` asset for that.
    """
    enforce_surface_mutation_authorization("fivetran.sync", get_adapter, connection_id)
    client = _client()
    try:
        evidence = client.sync(connection_id, timeout_seconds=timeout_seconds, force=force)
    except _FAILURES as exc:
        raise _fail(f"sync {connection_id}", exc) from exc
    if output_json:
        echo_json(
            {
                "connection": connection_id,
                "succeeded_at": evidence.connection.succeeded_at,
                "elapsed_seconds": evidence.elapsed_seconds,
                "joined_running_sync": bool(evidence.joined_running_sync),
            }
        )
        return
    show.done(
        f"Synced {connection_id}",
        [("Data from", show.minute(evidence.connection.succeeded_at))],
        took=evidence.elapsed_seconds,
        note="joined a sync that ran already" if evidence.joined_running_sync else None,
    )
