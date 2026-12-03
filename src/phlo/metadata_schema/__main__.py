"""Check or apply the metadata database migrations of every installed component.

``python -m phlo.metadata_schema --check --json`` is read-only and exits 0 when
nothing is pending, 1 when a step is pending and 2 on any other problem. Its
``state`` is ``current``, ``pending`` (only additive steps, which each store
applies itself when it first connects) or ``migration-required`` (a step that
needs writers stopped, so stores refuse to start until it runs).
``--apply --backup-confirmed`` applies every pending step, offline ones
included, in one transaction. ``phlo upgrade apply`` runs both in a one-off
container of the API image while writers are stopped and after a backup. The
database is the one ``PHLO_RUN_EVIDENCE_DB_URL`` names; the DSN is never printed.
"""

from __future__ import annotations

import json
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.config.process import get_process_settings
from phlo.metadata_schema.ledger import (
    SchemaStateError,
    apply_pending,
    discover_components,
    overall_state,
    schema_status,
)


class _Failure(click.ClickException):
    """Exit 2: a check that could not answer, as opposed to "migration pending" (1)."""

    exit_code = 2


def _connect():  # pragma: no cover - exercised against a live database
    import psycopg2

    dsn = get_process_settings().phlo_run_evidence_db_url
    if not dsn:
        raise _Failure("PHLO_RUN_EVIDENCE_DB_URL is required.")
    return psycopg2.connect(dsn, connect_timeout=10)


def _emit(payload: dict, json_output: bool) -> None:
    if json_output:
        click.echo(json.dumps(payload, sort_keys=True))
        return
    for item in payload["components"]:
        detail = f"pending {', '.join(map(str, item['pending']))}" if item["pending"] else "current"
        click.echo(f"{item['component']}: version {item['current']} of {item['head']} ({detail})")
    if payload.get("applied"):
        for name, steps in payload["applied"].items():
            for step in steps:
                click.echo(f"{name}: {step['mode']} {step['version']} {step['name']}")


@click.command()
@click.option("--check", "check_only", is_flag=True, help="Read-only status; exit 1 if pending.")
@click.option("--apply", "apply", is_flag=True, help="Apply every pending step.")
@click.option(
    "--backup-confirmed", is_flag=True, help="Confirm a verified backup and stopped writers."
)
@click.option("--json", "json_output", is_flag=True, help="Emit machine-readable state.")
@require_mutation_authorization("services.migrate", when=lambda values: bool(values.get("apply")))
def main(check_only: bool, apply: bool, backup_confirmed: bool, json_output: bool) -> None:
    """Check or apply Phlo's metadata database migrations."""
    if check_only == apply or (apply and not backup_confirmed):
        raise click.UsageError(
            "Choose --check, or --apply --backup-confirmed after a backup with writers stopped."
        )
    components = discover_components()
    connection = _connect()
    try:
        applied = apply_pending(connection, components) if apply else None
        statuses = schema_status(connection, components)
    except SchemaStateError as exc:
        if json_output:
            click.echo(json.dumps({"state": "error", "error": str(exc)}))
        raise _Failure(str(exc)) from exc
    except Exception as exc:
        raise _Failure(
            f"Metadata schema {'migration' if apply else 'check'} failed "
            f"({type(exc).__name__}); nothing was changed. Inspect the database logs."
        ) from exc
    finally:
        connection.close()
    pending = any(status.pending for status in statuses)
    payload: dict[str, Any] = {
        "state": overall_state(statuses),
        "components": [status.to_dict() for status in statuses],
    }
    if applied is not None:
        payload["applied"] = applied
    _emit(payload, json_output)
    if pending:
        raise click.exceptions.Exit(1)


if __name__ == "__main__":
    main()
