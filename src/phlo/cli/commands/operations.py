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

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope
from phlo.logging import get_logger

logger = get_logger(__name__)


def _durable_journal():
    """Resolve the configured durable journal; fail closed when none is present.

    An authorized mutation must never silently fall back to an ephemeral
    in-memory journal, or the exactly-once contract disappears with the
    process. Callers that cannot resolve a durable store are refused.
    """

    from phlo.operations.journal_store import (
        FileOperationJournalStore,
        project_journal_directory,
    )

    directory = project_journal_directory()
    if directory is None:
        raise click.ClickException(
            "no durable operation journal: run this in an initialised project, or set "
            "PHLO_OPERATIONS_JOURNAL_DIR"
        )
    return FileOperationJournalStore(directory)


def _because(failure: Any) -> str | None:
    """Why the table store turned a step down, in what it says about it."""
    if isinstance(failure, dict):
        return ", ".join(str(value).replace("_", " ") for value in failure.values()) or None
    return str(failure) if failure else None


def _emit(data: Any, *, status: str | None = None, reason_code: str | None = None) -> None:
    ctx = click.get_current_context()
    if ctx.params.get("output_json"):
        show.raw(
            json_envelope(
                data=data,
                status=status or ("planned" if ctx.info_name == "plan" else None),
                reason_code=reason_code,
            )
        )
    else:
        show.raw(json.dumps(data, indent=2, sort_keys=False))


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
    help="Catalogue ref/branch to list; repeat for several.",
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def maintenance_inventory(refs: tuple[str, ...], output_json: bool = False) -> None:
    """List the tables, what stores each, and its maintenance state (read-only)."""
    from phlo.capabilities.interfaces import MaintenanceDiscovery
    from phlo.operations.maintenance import MaintenanceError, maintenance_store

    try:
        resolution = maintenance_store()
    except MaintenanceError as exc:
        raise click.ClickException(str(exc)) from exc
    store = resolution.provider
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
                except Exception as exc:  # reason: any provider failure is reported per table
                    entry["stats_unavailable"] = f"{type(exc).__name__}: {exc}"
                inventory.append(entry)

    if output_json:
        _emit({"store": resolution.name, "tables": inventory})
    else:
        show.heading(f"Tables in {resolution.name}", str(len(inventory)))
        columns = list(dict.fromkeys(key for entry in inventory for key in entry))
        show.table(
            [column.replace("_", " ") for column in columns],
            [[entry.get(column) for column in columns] for entry in inventory],
        )


@maintenance_group.command("plan", cls=PhloCommand)
@click.option(
    "--operation",
    type=click.Choice(["compact", "snapshot_expiry", "orphan_cleanup"]),
    required=True,
)
@click.option("--table", required=True, help="Fully qualified table name.")
@click.option("--ref", default="main", help="Catalogue ref/branch.")
@click.option(
    "--catalog",
    help="Catalogue identifier recorded in the plan (snapshot_expiry and orphan_cleanup execute require it).",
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
def maintenance_plan(
    operation: str,
    table: str,
    ref: str,
    catalog: str | None,
    retention_hours: int | None,
    retain_last: int | None,
    max_affected_objects: int | None,
    max_affected_bytes: int | None,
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
    if output_json:
        _emit(
            plan,
            status="planned" if valid else "error",
            reason_code=None if valid else "maintenance_plan_rejected",
        )
    elif not valid:
        show.failed(
            f"{operation} on {table} is not possible",
            [("Because", plan.get("failure"))],
            note=str(plan.get("status", "invalid")),
        )
    else:
        from phlo.capabilities.maintenance import SAFE_MIN_RETENTION_HOURS

        if (
            operation in {"snapshot_expiry", "orphan_cleanup"}
            and retention_hours is not None
            and retention_hours < SAFE_MIN_RETENTION_HOURS
        ):
            show.warning(
                f"Retention of {retention_hours}h is shorter than the recommended "
                f"{SAFE_MIN_RETENTION_HOURS}h; history and time travel are lost sooner."
            )
        show.answer(
            "✓",
            f"Planned {operation} on {table}. Nothing has changed yet.",
            [
                ("Branch", ref),
                ("Token", plan.get("plan_token")),
                ("Expires", plan.get("expires_at")),
            ],
            next=[
                (
                    "phlo maintenance plan ... --json > plan.json",
                    "make the plan again, in a file",
                ),
                (
                    "phlo maintenance apply --plan plan.json --confirmation-token TOKEN",
                    "carry it out",
                ),
            ],
        )
    if not valid:
        raise click.exceptions.Exit(1)


@maintenance_group.command("apply", cls=PhloCommand)
@click.option(
    "--plan",
    "plan_path",
    type=click.Path(exists=True),
    required=True,
    help="Path to the saved plan (the result of `plan --json`).",
)
@click.option("--confirmation-token", required=True, help="The plan token from the plan step.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization("operations.maintenance.apply")
def maintenance_apply(plan_path: str, confirmation_token: str, output_json: bool = False) -> None:
    """Apply an exact, still-current maintenance plan (authorized, fail-before-mutation)."""

    from phlo.cli.authorization import CliPrincipalResolver
    from phlo.operations.journal import (
        OperationJournalError,
        OperationJournalState,
    )
    from phlo.operations.maintenance import MaintenanceError, MaintenancePlan

    with Path(plan_path).open(encoding="utf-8") as f:
        plan_data = json.load(f)
    if isinstance(plan_data, dict) and {"data", "schema_version"} <= plan_data.keys():
        # The file is the saved result of `plan --json`: the plan is its data.
        plan_data = plan_data["data"]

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
        if output_json:
            _emit(
                result_dict,
                status="error" if rejected else "success",
                reason_code="maintenance_rejected" if rejected else None,
            )
        else:
            say = show.failed if rejected else show.done
            say(
                f"{plan.operation} on {plan.table}: {result_dict.get('status', 'unknown')}",
                [("Because", _because(result_dict.get("failure")))],
            )
        if rejected:
            raise click.exceptions.Exit(1)
    except MaintenanceError as exc:
        raise click.ClickException(str(exc)) from exc
    except OperationJournalError as exc:
        raise click.ClickException(
            f"journal error: {exc.code} ({', '.join(exc.identifiers)})"
        ) from exc
