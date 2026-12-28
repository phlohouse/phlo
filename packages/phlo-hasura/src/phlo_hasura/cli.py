"""Hasura CLI commands for Phlo.

This module provides Click CLI commands for managing Hasura GraphQL metadata,
including table tracking, relationship setup, permission management, and
metadata export/import operations.

Commands:
    track: Auto-discover and track tables in Hasura.
    relationships: Auto-create relationships from foreign keys.
    permissions: Set up default permissions for tracked tables.
    auto_setup: Complete auto-configuration (tables, relationships, permissions).
    export: Export current Hasura metadata to file.
    apply: Apply Hasura metadata from file.
    status: Show Hasura tracking status.
    sync-permissions: Sync permissions from config file.

Example:
    $ phlo hasura track --schema api --verbose
    $ phlo hasura auto-setup --schema marts
    $ phlo hasura export --output metadata.json

"""

import click
from phlo.cli.output import echo_json, json_option, user_error
from phlo.logging import get_logger

from phlo_hasura.client import HasuraClient
from phlo_hasura.permissions import HasuraPermissionManager
from phlo_hasura.sync import HasuraMetadataSync
from phlo_hasura.track import HasuraTableTracker, auto_track, published_schema

logger = get_logger(__name__)


def _log_error_and_raise(exception: Exception, log_context: dict, error_msg: str) -> None:
    """Log the exception with context, then raise a ClickException carrying
    error_msg for display to the user.
    """
    logger.exception("hasura_command_failed", error=str(exception), **log_context)
    raise user_error(
        error_msg,
        details=["Check that Hasura and Postgres services are running."],
        run="phlo services status",
    ) from exception


def _fail_if_partial(what: str, results: dict) -> None:
    """Exit 1 when any item failed, so a partial run is not reported as a success."""
    failed = sum(1 for ok in results.values() if not ok)
    if failed:
        click.echo(f"{failed} of {len(results)} {what} could not be configured", err=True)
        raise SystemExit(1)


def _by_name(results: dict[tuple[str, str], bool]) -> dict[str, bool]:
    """Name each item ``table.relationship`` or ``table.role``, as JSON takes no pairs as keys."""
    return {".".join(item): ok for item, ok in results.items()}


def _echo_item_results(summary: dict, results: dict) -> None:
    """Print per-item outcomes; exit 1 naming how many failed so a partial run is not a success."""
    flat = {
        f"{kind}:{key if isinstance(key, str) else '.'.join(map(str, key))}": bool(ok)
        for kind, items in results.items()
        for key, ok in items.items()
    }
    failed = sorted(name for name, ok in flat.items() if not ok)
    echo_json({**summary, "configured": not failed, "results": flat, "failed": failed})
    if failed:
        click.echo(f"{len(failed)} of {len(flat)} items could not be configured", err=True)
        raise SystemExit(1)


@click.group()
def hasura() -> None:
    """Hasura GraphQL metadata management CLI.

    Provides commands for managing Hasura metadata including table tracking,
    relationship configuration, permission setup, and metadata export/import.

    Example:
        $ phlo hasura --help
        $ phlo hasura track
        $ phlo hasura export --output metadata.json

    """


@hasura.command()
@click.option(
    "--schema",
    default=published_schema,
    help="Schema to track tables from (default: the published schema, marts)",
)
@click.option(
    "--exclude",
    multiple=True,
    help="Tables to exclude from tracking",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Verbose output",
)
@json_option
def track(schema: str, exclude: tuple, verbose: bool, output_json: bool) -> None:
    """Auto-discover and track tables in Hasura, optionally excluding specific
    tables, and print a summary of tracked tables.

    Example:
        $ phlo hasura track
        $ phlo hasura track --schema marts --exclude staging_table --verbose

    """
    try:
        exclude_list = list(exclude) if exclude else None

        tracker = HasuraTableTracker()
        results = tracker.track_tables(
            schema,
            exclude=exclude_list,
            verbose=verbose,
        )

        tracked = sum(1 for v in results.values() if v)
        total = len(results)

        if output_json:
            echo_json({"schema": schema, "tracked": tracked, "total": total, "tables": results})
        else:
            if verbose:
                click.echo()
            click.echo(f"Tracked {tracked}/{total} tables")
        _fail_if_partial("tables", results)

    except Exception as e:
        _log_error_and_raise(
            e,
            {"schema": schema, "exclude_count": len(exclude), "verbose": verbose},
            "could not track Hasura tables",
        )


@hasura.command()
@click.option(
    "--schema",
    default=published_schema,
    help="Schema to set up relationships for (default: the published schema, marts)",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Verbose output",
)
@json_option
def relationships(schema: str, verbose: bool, output_json: bool) -> None:
    """Analyze foreign key constraints in the schema and create object
    relationships (many-to-one) in Hasura metadata.

    Example:
        $ phlo hasura relationships
        $ phlo hasura relationships --schema marts --verbose

    """
    try:
        tracker = HasuraTableTracker()
        results = tracker.setup_relationships(schema, verbose=verbose)

        successful = sum(1 for v in results.values() if v)
        total = len(results)

        if output_json:
            echo_json(
                {
                    "schema": schema,
                    "created": successful,
                    "total": total,
                    "relationships": _by_name(results),
                }
            )
        else:
            if verbose:
                click.echo()
            click.echo(f"Created {successful}/{total} relationships")
        _fail_if_partial("relationships", results)

    except Exception as e:
        _log_error_and_raise(
            e,
            {"schema": schema, "verbose": verbose},
            "could not create Hasura relationships",
        )


@hasura.command()
@click.option(
    "--schema",
    default=published_schema,
    help="Schema to set up permissions for (default: the published schema, marts)",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Verbose output",
)
@json_option
def permissions(schema: str, verbose: bool, output_json: bool) -> None:
    """Create default SELECT permissions for standard roles (anon,
    analyst) on all tracked tables in the schema.

    Example:
        $ phlo hasura permissions
        $ phlo hasura permissions --schema marts --verbose

    """
    try:
        tracker = HasuraTableTracker()
        results = tracker.setup_default_permissions(schema, verbose=verbose)

        successful = sum(1 for v in results.values() if v)
        total = len(results)

        if output_json:
            echo_json(
                {
                    "schema": schema,
                    "created": successful,
                    "total": total,
                    "permissions": _by_name(results),
                }
            )
        else:
            if verbose:
                click.echo()
            click.echo(f"Created {successful}/{total} permissions")
        _fail_if_partial("permissions", results)

    except Exception as e:
        _log_error_and_raise(
            e,
            {"schema": schema, "verbose": verbose},
            "could not create Hasura permissions",
        )


@hasura.command()
@click.option(
    "--schema",
    default=published_schema,
    help="Schema to auto-track (default: the published schema, marts)",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Verbose output",
)
@json_option
def auto_setup(schema: str, verbose: bool, output_json: bool) -> None:
    """Run track, relationships, and permissions in sequence — one-command
    setup for a new schema.

    Example:
        $ phlo hasura auto-setup
        $ phlo hasura auto-setup --schema marts --verbose

    """
    try:
        results = auto_track(schema, verbose=verbose and not output_json)
        if output_json:
            _echo_item_results({"schema": schema}, results)
        else:
            for kind, items in results.items():
                done = sum(1 for ok in items.values() if ok)
                click.echo(f"{kind.capitalize()}: {done}/{len(items)} configured in {schema}")
            for kind, items in results.items():
                _fail_if_partial(kind, items)
    except Exception as e:
        _log_error_and_raise(
            e,
            {"schema": schema, "verbose": verbose},
            "could not auto-configure Hasura",
        )


@hasura.command()
@click.option(
    "--output",
    type=click.Path(),
    required=True,
    help="Output file path for metadata",
)
@json_option
def export(output: str, output_json: bool) -> None:
    """Export the complete Hasura metadata (tracked tables, relationships,
    permissions) to a JSON file.

    Example:
        $ phlo hasura export --output hasura_metadata.json

    """
    try:
        syncer = HasuraMetadataSync()
        syncer.export_metadata(output)
        if output_json:
            echo_json({"exported_to": output})
            return
        click.echo(f"Metadata exported to {output}")
    except Exception as e:
        _log_error_and_raise(e, {"output_path": output}, "could not export Hasura metadata")


@hasura.command(name="apply")
@click.option(
    "--input",
    type=click.Path(exists=True),
    required=True,
    help="Input metadata file",
)
@json_option
def apply_meta(input: str, output_json: bool) -> None:
    """Apply Hasura metadata from a previously exported JSON file, replacing
    the current metadata.

    Example:
        $ phlo hasura apply --input hasura_metadata.json

    """
    try:
        syncer = HasuraMetadataSync()
        syncer.import_metadata(input)
        if output_json:
            echo_json({"applied_from": input})
            return
        click.echo(f"Metadata applied from {input}")
    except Exception as e:
        _log_error_and_raise(e, {"input_path": input}, "could not apply Hasura metadata")


@hasura.command()
@json_option
def status(output_json: bool) -> None:
    """Show a summary of all tracked tables organized by schema, reflecting
    the current Hasura metadata.

    Example:
        $ phlo hasura status

    """
    try:
        client = HasuraClient()
        tracked = client.get_tracked_tables()

        if output_json:
            echo_json({"tracked": {name: sorted(tables) for name, tables in tracked.items()}})
            return

        click.echo("Tracked tables by schema:")
        click.echo()

        for schema in sorted(tracked.keys()):
            tables = tracked[schema]
            click.echo(f"  {schema}: {len(tables)} tables")
            for table in sorted(tables):
                click.echo(f"    - {table}")

    except Exception as e:
        _log_error_and_raise(e, {}, "could not read Hasura status")


@hasura.command(name="sync-permissions")
@click.option(
    "--config",
    type=click.Path(exists=True),
    required=True,
    help="Permission config file (JSON/YAML)",
)
@json_option
def sync_permissions(config: str, output_json: bool) -> None:
    """Apply permission configurations from a YAML or JSON config file that
    defines tables, roles, and their SELECT/INSERT/UPDATE/DELETE grants.

    Example:
        $ phlo hasura sync-permissions --config permissions.yaml

    """
    try:
        manager = HasuraPermissionManager()
        config_dict = manager.load_config(config)
        results = manager.sync_permissions(config_dict, verbose=not output_json)
        if output_json:
            _echo_item_results({"synced_from": config}, results)
            return
        flat = {
            f"{kind} on {table} for {role}": ok
            for kind, items in results.items()
            for (table, role), ok in items.items()
        }
        for name, ok in flat.items():
            if not ok:
                click.echo(f"Not set: {name}", err=True)
        click.echo(f"Set {sum(flat.values())}/{len(flat)} permissions")
        _fail_if_partial("permissions", flat)
    except Exception as e:
        _log_error_and_raise(
            e,
            {"config_path": config},
            "could not sync Hasura permissions",
        )
