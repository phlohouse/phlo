"""``phlo retention``: preview and run the project's opt-in data retention.

``run`` executes the configured policies. By default it runs inside the active
orchestrator's service container, which holds the project's credentials and
pipeline code; ``--local`` runs it in this process. ``--dry-run`` reports what
would be deleted and changes nothing. With no retention configured it says so
and deletes nothing.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_forwarded_json, json_envelope, user_error
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.group("retention", cls=PhloGroup)
def retention_group() -> None:
    """Enforce opt-in data retention: delete rows older than a configured window."""


def _print(report: dict[str, Any]) -> None:
    dry_run = report["dry_run"]
    rows = show.count(report["rows"], "row")
    many = show.count(len(report["tables"]), "table")
    show.table(
        ["Table", "State", "Rows", "Older than", "Snapshots", "Unused files", "Note"],
        [
            [
                table["table"],
                table["status"].replace("_", " "),
                table.get("rows", 0),
                f"{table['cutoff']} on {table['column']}",
                f"{table['snapshot_status']} ({table.get('snapshots_expired', 0)} expired)"
                if table.get("snapshot_status") is not None
                else None,
                table.get("files_removed"),
                table.get("detail"),
            ]
            for table in report["tables"]
        ],
    )
    show.line()
    if any(table["status"] == "error" for table in report["tables"]):
        show.failed("Not every table could be done")
    elif dry_run:
        show.line(f"This would delete {rows} in {many}.")
        show.what_next([("phlo retention run", "delete them")])
    else:
        show.done(f"{rows} deleted in {many}", {"By": report.get("enforcer")})


def _run_in_service(dry_run: bool, output_json: bool) -> int | None:
    """Run in the orchestrator's service container; None when there is no stack to use."""
    from phlo.cli.commands.in_service import orchestrator_command

    child = ["phlo", "retention", "run", "--local"]
    if dry_run:
        child.append("--dry-run")
    if output_json:
        child.append("--json")
    command = orchestrator_command(child)
    if command is None:
        return None
    try:
        # Echo the child's output through this process, so a --json result is
        # this command's result rather than bytes written past it.
        completed = subprocess.run(
            command,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if output_json else None,
            text=True,
        )
    except FileNotFoundError:
        raise user_error("the docker program is not installed") from None
    if output_json:
        echo_forwarded_json(completed.stdout or "", completed.stderr or "")
    elif completed.stdout:
        show.raw(completed.stdout, nl=False)
    return completed.returncode


def run_local(dry_run: bool, output_json: bool) -> int:
    """Run retention in this process and print the report; return the exit status."""
    from phlo.application.discovery import discover_capabilities
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.retention.collect import collect_policies
    from phlo.retention.enforce import run_retention

    discover_capabilities()
    get_active_orchestrator().load_user_pipelines()
    policies = collect_policies()
    if not policies:
        if output_json:
            show.raw(json_envelope(data={"tables": [], "rows": 0}))
        else:
            show.line("No retention is configured, so nothing is deleted.")
        return 0
    from phlo.retention.policy import snapshot_floor_warning

    warnings = [
        f"{item.table}: {warning}"
        for item in policies
        if (warning := snapshot_floor_warning(item.policy.snapshots))
    ]
    try:
        report = run_retention(policies, dry_run=dry_run).to_dict()
    except PhloConfigError as exc:
        # A store that cannot enforce a policy fails the whole run before any
        # table is touched; report it as a configuration error, not a crash.
        if output_json:
            show.raw(
                json_envelope(
                    errors=[str(exc)],
                    warnings=warnings,
                    status="error",
                    reason_code="configuration_error",
                )
            )
        else:
            show.failed(str(exc))
        return 1
    failed = [
        f"{table['table']}: {table.get('detail') or 'its old rows could not be deleted'}"
        for table in report["tables"]
        if table["status"] == "error"
    ]
    if output_json:
        show.raw(
            json_envelope(
                data=report,
                errors=failed,
                warnings=warnings,
                status="error" if failed else "success",
            )
        )
    else:
        for warning in warnings:
            show.warning(f"{warning}")
        _print(report)
    return 1 if failed else 0


@retention_group.command("run", cls=PhloCommand)
@click.option("--dry-run", is_flag=True, help="Report what would be deleted; change nothing.")
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the orchestrator container."
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization("retention.run", when=lambda kwargs: not kwargs.get("dry_run"))
def run_cmd(dry_run: bool, local: bool, output_json: bool = False) -> None:
    """Delete rows past their retention window (or preview with --dry-run)."""
    status = None if local else _run_in_service(dry_run, output_json)
    if status is None:
        status = run_local(dry_run, output_json)
    if status:
        sys.exit(status)
