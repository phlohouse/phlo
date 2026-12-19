"""``phlo retention``: preview and run the project's opt-in data retention.

``run`` executes the configured policies. By default it runs inside the active
orchestrator's service container, which holds the project's credentials and
workflow code; ``--local`` runs it in this process. ``--dry-run`` reports what
would be deleted and changes nothing. With no retention configured it says so
and deletes nothing.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_forwarded_json, json_envelope
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.group("retention", cls=PhloGroup)
def retention_group() -> None:
    """Enforce opt-in data retention: delete rows older than a configured window."""


def _render(report: dict[str, Any]) -> str:
    verb = "would delete" if report["dry_run"] else "deleted"
    lines = [
        f"Retention {'dry run' if report['dry_run'] else 'run'} "
        f"({report.get('enforcer') or 'no table store used'}): "
        f"{verb} {report['rows']} row(s) across {len(report['tables'])} table(s)"
    ]
    for table in report["tables"]:
        line = (
            f"  {table['table']}: {table['status']}, {table.get('rows', 0)} row(s) "
            f"older than {table['cutoff']} on {table['column']}"
        )
        if table.get("snapshot_status") is not None:
            line += (
                f"; snapshots {table['snapshot_status']} "
                f"({table.get('snapshots_expired', 0)} expired"
            )
            if table.get("files_removed") is not None:
                verb = "to remove" if report["dry_run"] else "removed"
                line += f", {table['files_removed']} unreferenced file(s) {verb}"
            line += ")"
        if table.get("detail"):
            line += f" [{table['detail']}]"
        lines.append(line)
    return "\n".join(lines)


def _run_in_service(dry_run: bool, output_json: bool) -> int | None:
    """Run in the orchestrator's service container; None when there is no stack to use."""
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.plugins.compose.secret_env import with_secret_env

    try:
        phlo_dir = ensure_phlo_dir()
    except (SystemExit, click.ClickException):
        return None
    service = get_active_orchestrator().exec_service_name()
    if not service:
        return None
    child = ["phlo", "retention", "run", "--local"]
    if dry_run:
        child.append("--dry-run")
    if output_json:
        child.append("--json")
    command = [
        *compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name()),
        "exec",
        "-T",
        *host_identity_exec_args(service),
        service,
        *with_secret_env(child),
    ]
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
        click.echo("Error: docker command not found", err=True)
        return 1
    if output_json:
        echo_forwarded_json(completed.stdout or "", completed.stderr or "")
    elif completed.stdout:
        click.echo(completed.stdout, nl=False)
    return completed.returncode


def run_local(dry_run: bool, output_json: bool) -> int:
    """Run retention in this process and print the report; return the exit status."""
    from phlo.application.discovery import discover_capabilities
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.retention.collect import collect_policies
    from phlo.retention.enforce import run_retention

    discover_capabilities()
    get_active_orchestrator().load_user_workflows()
    policies = collect_policies()
    if not policies:
        message = "No retention is configured, so nothing is deleted."
        click.echo(json_envelope(data={"tables": [], "rows": 0}) if output_json else message)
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
            click.echo(
                json_envelope(
                    errors=[str(exc)],
                    warnings=warnings,
                    status="error",
                    reason_code="configuration_error",
                )
            )
        else:
            click.echo(f"Error: {exc}", err=True)
        return 1
    failed = any(table["status"] == "error" for table in report["tables"])
    if output_json:
        click.echo(
            json_envelope(data=report, warnings=warnings, status="error" if failed else "success")
        )
    else:
        for warning in warnings:
            click.echo(f"Warning: {warning}", err=True)
        click.echo(_render(report))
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
