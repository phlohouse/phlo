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

from phlo.capabilities.schema import CLASSIFICATION_ORDER
from phlo.capabilities.specs import NormalizedSchema
from phlo.cli import show
from phlo.cli.authorization import get_cli_adapter
from phlo.cli.authorization_wrappers import enforce_surface_mutation_authorization
from phlo.cli.output import echo_json, json_option, user_error
from phlo.config.env import resolve_project_root
from phlo.config.secrets import MissingSecretError
from phlo.logging import get_logger
from phlo.schema_migration.planning import plan_schema_migration
from phlo.schema_registry import (
    FileSchemaRegistry,
    SchemaRegistry,
    deserialize_schema,
    project_schema_registry,
)

logger = get_logger(__name__)


def _registry() -> SchemaRegistry | FileSchemaRegistry:
    """The project's registry, or what to do when its database has no password yet."""
    try:
        return project_schema_registry(resolve_project_root())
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
    registry = _registry()
    schema = _read_schema_file(Path(schema_file))
    try:
        snapshot_id = registry.snapshot_schema(table, schema, run_id=run_id, source=source)
    except Exception as exc:
        raise click.ClickException(f"Failed to snapshot schema: {exc}") from exc
    if output_json:
        echo_json({"table": table, "snapshot_id": snapshot_id})
        return
    show.done(
        f"Kept the schema of {table} as it is now",
        [("Snapshot", snapshot_id)],
        next=[(f"phlo contracts check --table {table}", "compare the last two")],
    )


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
    registry = _registry()
    try:
        snapshots = registry.get_latest_snapshots(table, limit=2)
        if not snapshots:
            if output_json:
                echo_json({"table": table, "compared": False, "snapshots": 0})
                return
            show.line(f"There is no snapshot of {table} yet.")
            show.what_next([(f"phlo contracts snapshot --table {table}", "take one")])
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
            show.raw(
                f"Schema change is {plan.classification}; --fail-on {fail_on} blocks it "
                f"({len(plan.changes)} change(s))",
                err=True,
            )
            sys.exit(1)
        return

    if not plan.changes:
        show.done(f"The schema of {plan.table_name} did not change")
    else:
        from phlo.cli.commands.schema_migrate import print_changes

        blocked = actual_idx >= fail_on_idx
        print_changes(plan.changes)
        show.line()
        show.answer(
            "✗" if blocked else "✓",
            f"The change of {plan.table_name} is {plan.classification}",
            [
                ("Refused", f"by --fail-on {fail_on}" if blocked else None),
                ("Needs", "an approval" if plan.requires_approval else None),
            ],
        )

    if actual_idx >= fail_on_idx:
        sys.exit(1)
