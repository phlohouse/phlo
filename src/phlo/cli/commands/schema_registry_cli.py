"""Schema registry CLI commands.

Implements the ``contracts`` group: snapshot a JSON schema into the
registry and check a table's schema compatibility against its previous
snapshot, exiting non-zero when compatibility fails.
Imported by the phlo CLI main entry point, which mounts the contracts command group.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from phlo.capabilities.schema import CLASSIFICATION_ORDER
from phlo.capabilities.specs import NormalizedSchema
from phlo.cli.authorization import get_cli_adapter
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import echo_json, json_option, user_error
from phlo.config.project_database import project_database_url
from phlo.config.secrets import MissingSecretError
from phlo.logging import get_logger
from phlo.schema_migration.planning import plan_schema_migration
from phlo.schema_registry import (
    SchemaRegistry,
    deserialize_schema,
    resolve_registry_db_url,
)

console = Console()
logger = get_logger(__name__)


def _require_registry_db_url() -> str:
    """Return the registry database: the configured one, else the project's own PostgreSQL."""
    db_url = resolve_registry_db_url()
    if db_url:
        return db_url

    try:
        return project_database_url()
    except MissingSecretError as exc:
        raise user_error(
            "No registry database",
            details=[
                "The project has no PostgreSQL password, so its database cannot be used. "
                "Generate it, or set PHLO_REGISTRY_DB_URL to use another database."
            ],
            run="phlo services init",
            reason_code="registry_db_missing",
        ) from exc


def _read_schema_file(path: Path) -> NormalizedSchema:
    """Read a schema, or a contract that ``phlo migrate schema export-contract`` wrote."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        schema = document.get("normalized_schema", document)
        return deserialize_schema(json.dumps(schema))
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
        raise user_error(
            f"{path} is not a schema or contract JSON file",
            details=[
                'Expected {"fields": [{"name": ..., "dtype": ...}]}, or an exported contract.'
            ],
            run="phlo migrate schema export-contract <table> --output contract.json",
            reason_code="invalid_schema_file",
        ) from exc


@click.group("contracts")
def contracts() -> None:
    """Schema registry and data contract management."""


@contracts.command("snapshot")
@click.option("--table", required=True, help="Fully-qualified table name")
@click.option(
    "--schema-file",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Schema JSON file, such as one from `phlo migrate schema export-contract`",
)
@click.option("--run-id", default=None, help="Pipeline run ID")
@click.option("--source", default="cli", help="Snapshot source label")
@json_option
def snapshot(
    table: str, schema_file: str, run_id: str | None, source: str, output_json: bool
) -> None:
    """Snapshot a schema from a JSON file into the registry."""
    enforce_surface_mutation_authorization("contracts.snapshot", get_cli_adapter, resource_id=table)
    db_url = _require_registry_db_url()

    schema = _read_schema_file(Path(schema_file))

    registry = SchemaRegistry(db_url)
    try:
        snapshot_id = registry.snapshot_schema(table, schema, run_id=run_id, source=source)
    except Exception as exc:
        raise click.ClickException(f"Failed to snapshot schema: {exc}") from exc
    if output_json:
        echo_json({"table": table, "snapshot_id": snapshot_id})
        return
    console.print(f"[green]Snapshot:[/green] {snapshot_id}")


@contracts.command("check")
@click.option("--table", required=True, help="Fully-qualified table name")
@click.option(
    "--fail-on",
    type=click.Choice(["breaking", "warning"]),
    default="breaking",
    help="Exit non-zero when worst classification meets or exceeds this level",
)
@json_option
def check(table: str, fail_on: str, output_json: bool) -> None:
    """Check a table's latest snapshot against the different schema before it.

    Snapshots of a schema that did not change count as one.

    Exits with status 1 when the change classification ranks at or beyond
    ``--fail-on`` (safe < warning < breaking), so it can gate CI.
    """
    db_url = _require_registry_db_url()

    registry = SchemaRegistry(db_url)
    try:
        snapshots = registry.get_latest_snapshots(table, limit=2)
        if not snapshots:
            if output_json:
                echo_json({"table": table, "compared": False, "snapshots": 0})
                return
            console.print(f"[yellow]No snapshots of {table}; nothing to compare.[/yellow]")
            return

        # The registry keeps each schema once, so a lone one never changed.
        current = deserialize_schema(snapshots[0].schema_json)
        previous = deserialize_schema(snapshots[-1].schema_json)
        plan = plan_schema_migration(table_name=table, current=previous, desired=current)
    except Exception as exc:
        raise click.ClickException(f"Failed to check schema compatibility: {exc}") from exc

    fail_on_idx = CLASSIFICATION_ORDER.index(fail_on)
    actual_idx = CLASSIFICATION_ORDER.index(plan.classification)
    if output_json:
        echo_json(
            {
                "table": plan.table_name,
                "compared": True,
                "classification": plan.classification,
                "requires_approval": bool(plan.requires_approval),
                "changes": [
                    {
                        "field": change.field_name,
                        "change": change.change_type,
                        "old": change.old_value,
                        "new": change.new_value,
                        "classification": change.classification,
                    }
                    for change in plan.changes
                ],
            }
        )
        if actual_idx >= fail_on_idx:
            click.echo(
                f"Schema change is {plan.classification}; --fail-on {fail_on} blocks it "
                f"({len(plan.changes)} change(s))",
                err=True,
            )
            sys.exit(1)
        return

    classification_colors = {"safe": "green", "warning": "yellow", "breaking": "red"}
    color = classification_colors.get(plan.classification, "white")

    console.print(f"\n[bold]Compatibility Check: {plan.table_name}[/bold]")
    console.print(f"Classification: [{color}]{plan.classification}[/{color}]")
    console.print(f"Requires approval: {'Yes' if plan.requires_approval else 'No'}\n")

    if plan.changes:
        tbl = Table()
        tbl.add_column("Field", style="cyan")
        tbl.add_column("Change", style="magenta")
        tbl.add_column("Old", style="dim")
        tbl.add_column("New", style="dim")
        tbl.add_column("Classification")

        for change in plan.changes:
            c_color = classification_colors.get(change.classification, "white")
            tbl.add_row(
                change.field_name,
                change.change_type,
                change.old_value or "",
                change.new_value or "",
                f"[{c_color}]{change.classification}[/{c_color}]",
            )
        console.print(tbl)
    else:
        console.print("[green]No changes detected.[/green]")

    if actual_idx >= fail_on_idx:
        sys.exit(1)
