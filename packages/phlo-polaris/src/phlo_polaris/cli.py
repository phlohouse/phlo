"""Polaris CLI commands: status, bootstrap, and Nessie migration.

Registered on the root ``phlo`` CLI through the ``phlo.plugins.cli`` entry
point. Mutating commands require surface-mutation authorization.
"""

from __future__ import annotations

import click
import requests
from phlo.cli import show
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization

from phlo_polaris.authorization import get_polaris_cli_adapter


@click.command(name="polaris")
@click.argument("polaris_args", nargs=-1, type=click.UNPROCESSED)
@click.option(
    "--confirm",
    is_flag=True,
    help="Register the tables that migrate-from-nessie lists, instead of only listing them.",
)
@click.pass_context
def polaris_group(ctx: click.Context, polaris_args: tuple[str, ...], confirm: bool) -> None:
    """Manage the Polaris catalogue service (status, bootstrap, migration)."""
    polaris_group_impl(ctx, polaris_args, confirm=confirm)


def polaris_group_impl(ctx: click.Context, polaris_args: tuple[str, ...], *, confirm: bool) -> None:
    args = list(polaris_args)
    if not args or args[0] in {"-h", "--help", "help"}:
        show.raw(ctx.get_help())
        return
    command = args.pop(0)
    if command == "status":
        _status()
        return
    if command == "bootstrap":
        _bootstrap()
        return
    if command == "migrate-from-nessie":
        _migrate_from_nessie(confirm=confirm)
        return
    raise click.UsageError(f"There is no command {command!r} here.", ctx=ctx)


def _status() -> None:
    from phlo_polaris.resource import PolarisResource

    client = PolarisResource()
    healthy = client.health_check()
    if not healthy:
        show.answer(
            "✗", "Polaris does not answer", next=[("phlo services status", "see what runs")]
        )
        return
    try:
        catalogs = client.list_catalogs()
    except requests.RequestException as exc:
        raise click.ClickException(f"Could not list Polaris catalogues: {exc}") from exc
    names = [str(catalog.get("name", "?")) for catalog in catalogs]
    show.answer("✓", "Polaris answers", [("Catalogues", "\n".join(names) or "none yet")])


def _bootstrap() -> None:
    enforce_surface_mutation_authorization("bootstrap.run", get_polaris_cli_adapter)
    from phlo_polaris.hooks import bootstrap

    code = bootstrap()
    if code != 0:
        raise click.ClickException("Polaris bootstrap failed")
    show.done("Polaris is set up")


def _migrate_from_nessie(*, confirm: bool) -> None:
    from phlo_polaris.migration import import_tables, plan_migration

    try:
        entries = plan_migration()
    except Exception as exc:
        raise click.ClickException(f"Could not inventory the Nessie source catalog: {exc}") from exc
    if not confirm:
        for entry in entries:
            show.line(f"{entry.namespace}.{entry.table_name}")
        show.line()
        show.answer(
            "✓",
            f"{show.count(len(entries), 'table')} can move to Polaris. Nothing has changed yet.",
            [("Nessie", "Its metadata and data are never changed")],
            next=[
                ("phlo polaris migrate-from-nessie --confirm", "register these tables in Polaris")
            ],
        )
        return
    enforce_surface_mutation_authorization("migrate.import", get_polaris_cli_adapter)
    results = import_tables(entries)
    registered = sum(1 for result in results if result.get("registered"))
    failed = [result for result in results if not result.get("registered")]
    if failed:
        raise click.ClickException(
            "Not registered: "
            + "; ".join(f"{r['namespace']}.{r['table']} ({r.get('error')})" for r in failed)
        )
    show.done(f"Registered {show.count(registered, 'table')} in Polaris")


@click.command(name="polaris-status")
def polaris_status_command() -> None:
    """Show Polaris service health and registered catalogues."""
    _status()
