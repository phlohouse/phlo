"""Airbyte CLI commands: status, connections, and manual sync.

Every command signs in with the project secrets ``AIRBYTE_CLIENT_ID`` and
``AIRBYTE_CLIENT_SECRET`` and calls the Airbyte at ``AIRBYTE_API_URL``.
"""

from __future__ import annotations

import click
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization

from phlo_airbyte.authorization import get_adapter


@click.command(name="airbyte")
@click.argument("airbyte_args", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def airbyte_group(ctx: click.Context, airbyte_args: tuple[str, ...]) -> None:
    """Check your Airbyte, list its connections, or run one sync.

    \b
    phlo airbyte status            reach and sign in to Airbyte
    phlo airbyte connections       list connections (id, name, status)
    phlo airbyte sync ID           run one sync and wait for it
    """
    args = list(airbyte_args)
    if not args or args[0] in {"-h", "--help", "help"}:
        show.raw(ctx.get_help())
        return
    command = args.pop(0)
    if command == "status":
        _status()
        return
    if command == "connections":
        _connections()
        return
    if command == "sync":
        if not args:
            raise click.ClickException("sync requires a connection id")
        _sync(args[0])
        return
    raise click.UsageError(f"There is no command {command!r} here.", ctx=ctx)


def _client():
    from phlo_airbyte.assets import client_from_references

    return client_from_references()


def _status() -> None:
    client = _client()
    url = client.settings.api_base()
    if not client.health_check():
        raise click.ClickException(f"Airbyte at {url} is unreachable")
    try:
        client.check_access()
    except Exception as exc:
        raise click.ClickException(
            f"Airbyte at {url} answers but refused to sign in: {exc}"
        ) from exc
    show.answer("✓", "Airbyte answers, and phlo can sign in", [("Address", url)])


def _connections() -> None:
    try:
        connections = _client().list_connections()
    except Exception as exc:
        raise click.ClickException(f"Could not list Airbyte connections: {exc}") from exc
    show.table(
        ("Connection", "Name", "State"),
        [
            (item.get("connectionId", "?"), item.get("name"), item.get("status", "unknown"))
            for item in connections
        ],
        empty="Airbyte has no connections yet.",
    )


def _sync(connection_id: str) -> None:
    enforce_surface_mutation_authorization("airbyte.sync", get_adapter, connection_id)
    try:
        evidence = _client().run_sync(connection_id)
    except Exception as exc:
        raise click.ClickException(f"Airbyte sync failed: {exc}") from exc
    show.done(
        f"Synced {connection_id}",
        [
            ("Rows", evidence.get("rows_synced")),
            ("State", evidence["status"]),
            ("Job", evidence["job_id"]),
        ],
    )
