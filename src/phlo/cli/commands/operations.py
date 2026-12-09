"""Guarded plan-first operations (ADR 0049, Plan 010).

`phlo operations maintenance inventory|plan|apply` — inventory is read-only,
plan is mutation-free and returns a JSON envelope, apply is authorized and
bound to the exact plan token. Orphan deletion is always rejected.

Whole-lakehouse backup and restore are `phlo backup` and `phlo restore`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope
from phlo.config.process import get_process_settings
from phlo.logging import get_logger

logger = get_logger(__name__)


def _durable_journal():
    """Resolve the configured durable journal; fail closed when none is present.

    An authorized mutation must never silently fall back to an ephemeral
    in-memory journal, or the exactly-once contract disappears with the
    process. Callers that cannot resolve a durable store are refused.
    """

    from phlo.operations.journal_store import FileOperationJournalStore

    directory = get_process_settings().phlo_operations_journal_dir
    if not directory:
        raise click.ClickException(
            "no durable operation journal configured: set PHLO_OPERATIONS_JOURNAL_DIR "
            "before running an authorized mutation"
        )
    return FileOperationJournalStore(directory)


def _emit(data: Any, *, status: str | None = None, reason_code: str | None = None) -> None:
    ctx = click.get_current_context()
    if ctx.params.get("output_json"):
        click.echo(
            json_envelope(
                data=data,
                status=status or ("planned" if ctx.info_name == "plan" else None),
                reason_code=reason_code,
            )
        )
    else:
        click.echo(json.dumps(data, indent=2, sort_keys=False))


def _read_json(path: str) -> Any:

    try:
        with Path(path).open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise click.UsageError(f"could not read plan file {path}: {exc}") from exc


@click.group("operations", cls=PhloGroup)
def operations_group() -> None:
    """Guarded plan-first operations (table maintenance)."""


@operations_group.group("maintenance", cls=PhloGroup)
def maintenance_group() -> None:
    """Plan and apply v1 table maintenance (compaction, snapshot expiry)."""


@maintenance_group.command("inventory", cls=PhloCommand)
@click.option(
    "--ref",
    "refs",
    multiple=True,
    default=("main",),
    show_default=True,
    help="Catalog ref/branch to list; repeat for several.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@click.option("--format", "output_format", type=click.Choice(["json", "table"]), default="table")
def maintenance_inventory(
    refs: tuple[str, ...], output_format: str, output_json: bool = False
) -> None:
    """List v1 tables with their provider and maintenance state (read-only)."""
    from phlo.capabilities.interfaces import MaintenanceDiscovery
    from phlo.operations.maintenance import MaintenanceError, maintenance_store

    try:
        store = maintenance_store()
    except MaintenanceError as exc:
        raise click.ClickException(str(exc)) from exc
    if not isinstance(store, MaintenanceDiscovery):
        raise click.ClickException(
            "the resolved maintenance store does not implement the discovery contract"
        )

    inventory: list[dict[str, Any]] = []
    for ref in dict.fromkeys(refs):
        for namespace in store.list_namespaces(ref=ref):
            for table_name in store.list_tables(namespace=namespace, ref=ref):
                entry: dict[str, Any] = {"table": table_name, "ref": ref}
                # Unreadable statistics are reported, never silently dropped.
                try:
                    entry["stats"] = store.get_table_stats(table_name=table_name, ref=ref)
                except Exception as exc:  # noqa: BLE001  # reason: any provider failure is reported per table
                    entry["stats_unavailable"] = f"{type(exc).__name__}: {exc}"
                inventory.append(entry)

    if output_json or output_format == "json":
        _emit({"store": "iceberg", "tables": inventory})
    else:
        click.echo("Store: iceberg")
        for entry in inventory:
            click.echo(f"  {entry}")


@maintenance_group.command("plan", cls=PhloCommand)
@click.option(
    "--operation",
    type=click.Choice(["compact", "snapshot_expiry", "orphan_cleanup"]),
    required=True,
)
@click.option("--table", required=True, help="Fully qualified table name.")
@click.option("--ref", default="main", help="Catalog ref/branch.")
@click.option(
    "--catalog",
    help="Catalog identifier recorded in the plan (snapshot_expiry and orphan_cleanup execute require it).",
)
@click.option("--retention-hours", type=int, help="Retention window recorded in the expiry plan.")
@click.option(
    "--retain-last", type=int, help="Snapshot count retention recorded in the expiry plan."
)
@click.option(
    "--max-affected-objects",
    type=int,
    help="Safety limit recorded in the plan (snapshot_expiry and orphan_cleanup execute require it).",
)
@click.option(
    "--max-affected-bytes",
    type=int,
    help="Safety limit recorded in the plan (snapshot_expiry and orphan_cleanup execute require it).",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@click.option("--format", "output_format", type=click.Choice(["json", "table"]), default="table")
def maintenance_plan(
    operation: str,
    table: str,
    ref: str,
    catalog: str | None,
    retention_hours: int | None,
    retain_last: int | None,
    max_affected_objects: int | None,
    max_affected_bytes: int | None,
    output_format: str,
    output_json: bool = False,
) -> None:
    """Create a deterministic maintenance plan (read-only, no mutation)."""
    from phlo.operations.maintenance import MaintenanceError, plan_maintenance

    options: dict[str, Any] = {
        "catalog": catalog,
        "retention_hours": retention_hours,
        "retain_last": retain_last,
        "max_affected_objects": max_affected_objects,
        "max_affected_bytes": max_affected_bytes,
    }
    try:
        plan = plan_maintenance(
            operation=operation,
            table=table,
            ref=ref,
            **{key: value for key, value in options.items() if value is not None},
        )
    except MaintenanceError as exc:
        raise click.ClickException(str(exc)) from exc
    rejected = plan.get("accepted") is False or plan.get("status") in {"blocked", "failed"}
    valid = not rejected and bool(plan.get("plan_token"))
    if output_json or output_format == "json":
        _emit(
            plan,
            status="planned" if valid else "error",
            reason_code=None if valid else "maintenance_plan_rejected",
        )
    elif not valid:
        click.echo(f"Maintenance plan for {table}: {plan.get('status', 'invalid')}")
        if plan.get("failure"):
            click.echo(f"  {plan['failure']}")
    else:
        from phlo.capabilities.maintenance import SAFE_MIN_RETENTION_HOURS

        if (
            operation in {"snapshot_expiry", "orphan_cleanup"}
            and retention_hours is not None
            and retention_hours < SAFE_MIN_RETENTION_HOURS
        ):
            click.echo(
                f"Warning: retention of {retention_hours}h is shorter than the recommended "
                f"{SAFE_MIN_RETENTION_HOURS}h; history and time travel are lost sooner.",
                err=True,
            )
        click.echo(f"Maintenance plan: {operation} on {table} (ref {ref})")
        click.echo(f"Confirmation token: {plan.get('plan_token', '(unavailable)')}")
        click.echo(f"Expires at: {plan.get('expires_at', '(unavailable)')}")
        click.echo("No changes applied. Save the plan with --format json before applying it.")
    if not valid:
        raise click.exceptions.Exit(1)


@maintenance_group.command("apply", cls=PhloCommand)
@click.option(
    "--plan",
    "plan_path",
    type=click.Path(exists=True),
    required=True,
    help="Path to the JSON plan file.",
)
@click.option("--confirmation-token", required=True, help="The plan token from the plan step.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@click.option("--format", "output_format", type=click.Choice(["json", "table"]), default="table")
@require_mutation_authorization("operations.maintenance.apply")
def maintenance_apply(
    plan_path: str, confirmation_token: str, output_format: str, output_json: bool = False
) -> None:
    """Apply an exact, still-current maintenance plan (authorized, fail-before-mutation)."""

    from phlo.cli.authorization import CliPrincipalResolver
    from phlo.operations.journal import (
        OperationJournalError,
        OperationJournalState,
    )
    from phlo.operations.maintenance import MaintenanceError, MaintenancePlan

    with Path(plan_path).open(encoding="utf-8") as f:
        plan_data = json.load(f)

    try:
        plan = MaintenancePlan.from_dict(plan_data, confirmation_token=confirmation_token)
    except MaintenanceError as exc:
        if exc.code == "token_mismatch":
            raise click.ClickException("confirmation token does not match the plan token") from exc
        raise click.ClickException(str(exc)) from exc

    try:
        outcome = plan.apply(_durable_journal(), subject=CliPrincipalResolver.resolve().subject)
        result_dict = outcome.result or {}
        rejected = outcome.state is not OperationJournalState.SUCCEEDED
        if output_json or output_format == "json":
            _emit(
                result_dict,
                status="error" if rejected else "success",
                reason_code="maintenance_rejected" if rejected else None,
            )
        else:
            click.echo(
                f"Maintenance {plan.operation} on {plan.table}: {result_dict.get('status', 'unknown')}"
            )
        if rejected:
            raise click.exceptions.Exit(1)
    except MaintenanceError as exc:
        raise click.ClickException(str(exc)) from exc
    except OperationJournalError as exc:
        raise click.ClickException(
            f"journal error: {exc.code} ({', '.join(exc.identifiers)})"
        ) from exc
