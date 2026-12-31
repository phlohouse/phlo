"""Command `phlo exports`: list, test and deliver to the destinations in ``exports.destinations``.

``destinations`` checks every configured destination on this machine
(names, secrets, URLs and settings) without connecting. ``test`` connects to
one destination and writes nothing. ``deliver`` sends an export's current
published set again, for example when a client asks for it a second time.
``test`` and ``deliver`` run inside the active orchestrator's service
container by default, where exports run and destinations are reachable;
``--local`` runs them in this process.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_forwarded_json, json_envelope, user_error
from phlo.exceptions import PhloConfigError


@click.group("exports", cls=PhloGroup)
def exports_group() -> None:
    """Deliver export sets to named destinations: client buckets, SFTP servers, warehouses."""


def _emit_error(message: str, output_json: bool, reason: str = "configuration_error") -> int:
    if not output_json:
        raise user_error(message, reason_code=reason)
    show.raw(json_envelope(errors=[message], status="error", reason_code=reason))
    return 1


def run_in_orchestrator(child: list[str], *, orchestrator: str | None = None) -> int | None:
    """Run ``child`` in the orchestrator's service container; None when there is no stack."""
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.cli.launcher_link import terminal_exec_args
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.plugins.compose.secret_env import with_secret_env

    try:
        phlo_dir = ensure_phlo_dir()
    except (SystemExit, click.ClickException):
        return None
    service = get_active_orchestrator(orchestrator).exec_service_name()
    if not service:
        return None
    command = [
        *compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name()),
        "exec",
        "-T",
        *([] if "--json" in child else terminal_exec_args()),
        *host_identity_exec_args(service),
        service,
        *with_secret_env(child),
    ]
    as_json = "--json" in child
    try:
        # Echo the child's output through this process, so a --json result is
        # this command's result rather than bytes written past it.
        completed = subprocess.run(
            command,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if as_json else None,
            text=True,
        )
    except FileNotFoundError:
        raise user_error("docker is not installed, and the project's services run in it") from None
    if as_json:
        echo_forwarded_json(completed.stdout or "", completed.stderr or "")
    elif completed.stdout:
        show.raw(completed.stdout, nl=False)
    return completed.returncode


def reload_orchestrator() -> None:
    """Have the orchestrator use the new files for its schedules too."""
    from phlo.capabilities.interfaces import CodeReloadOrchestrator
    from phlo.orchestrators.selection import get_active_orchestrator

    orchestrator = get_active_orchestrator()
    if isinstance(orchestrator, CodeReloadOrchestrator) and run_in_orchestrator(
        list(orchestrator.reload_command())
    ):
        raise PhloConfigError(
            message="The files are written, but the orchestrator could not load them",
            suggestions=["Look at `phlo logs` for the reason"],
        )


def _own_databases_in_use() -> set[str]:
    """The project's own databases that a table under ``exports.tables`` goes to."""
    from phlo.config.project import _default_project_root, load_project_model
    from phlo.export_delivery import serving_targets

    config = load_project_model(_default_project_root()).exports
    named = {name for entry in config.tables.values() for name in entry.to} if config else set()
    return named & serving_targets().keys()


@exports_group.command("destinations", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def destinations_cmd(output_json: bool = False) -> None:
    """List configured destinations and check their settings (no connection is made)."""
    from phlo.application.discovery import discover_resources
    from phlo.export_delivery import ExportsConfigError, configured_destinations, resolve_targets

    discover_resources()
    rows: list[dict[str, Any]] = []
    layouts = dict.fromkeys(_own_databases_in_use(), "runs")
    layouts |= {name: entry.layout for name, entry in configured_destinations().items()}
    for name, layout in sorted(layouts.items()):
        row: dict[str, Any] = {"name": name, "layout": layout}
        try:
            (resolved,) = resolve_targets([name])
        except ExportsConfigError as exc:
            row.update(status="error", error=str(exc))
        else:
            row.update(status="ok", kind=resolved.destination_name, url=resolved.label)
        rows.append(row)
    failed = any(row["status"] == "error" for row in rows)
    if output_json:
        show.raw(
            json_envelope(data={"destinations": rows}, status="error" if failed else "success")
        )
    elif not rows:
        show.line("This project has no export destinations: exports.destinations in phlo.yaml.")
    else:
        show.table(
            ("Destination", "Kind", "Address", "Layout", "State"),
            [
                (row["name"], row["kind"], row["url"], row["layout"], "ok")
                if row["status"] == "ok"
                else (row["name"], None, None, None, row["error"])
                for row in rows
            ],
        )
    if failed:
        sys.exit(1)


def _test_local(name: str, output_json: bool) -> int:
    from phlo.application.discovery import discover_resources
    from phlo.capabilities.export_destinations import ExportDeliveryError
    from phlo.export_delivery import ExportsConfigError, resolve_targets

    discover_resources()
    try:
        (resolved,) = resolve_targets([name])
    except ExportsConfigError as exc:
        return _emit_error(str(exc), output_json)
    try:
        detail = resolved.destination.probe(resolved.target)
    except ExportDeliveryError as exc:
        return _emit_error(f"{name} ({resolved.label}): {exc}", output_json, "unreachable")
    data = {"name": name, "kind": resolved.destination_name, "url": resolved.label}
    if output_json:
        show.raw(json_envelope(data={**data, "detail": detail}))
    else:
        show.done(
            f"{name} can be reached",
            [("Kind", resolved.destination_name), ("Address", resolved.label), ("Found", detail)],
        )
    return 0


@exports_group.command("test", cls=PhloCommand)
@click.argument("name")
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the orchestrator container."
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def test_cmd(name: str, local: bool, output_json: bool = False) -> None:
    """Connect to one destination and confirm it can be used; writes nothing."""
    child = ["phlo", "exports", "test", name, "--local", *(["--json"] if output_json else [])]
    status = None if local else run_in_orchestrator(child)
    if status is None:
        status = _test_local(name, output_json)
    if status:
        sys.exit(status)


def _find_export(name: str) -> tuple[Path, list[str]] | None:
    from phlo.capabilities.registry import get_capability_registry

    for spec in get_capability_registry().list("asset"):
        if spec.key == name and "phlo/export_destination" in spec.metadata:
            return (
                Path(str(spec.metadata["phlo/export_destination"])),
                list(spec.metadata.get("phlo/export_deliver_to") or []),
            )
    return None


def _deliver_local(name: str, to: tuple[str, ...], output_json: bool) -> int:
    from phlo.application.discovery import discover_capabilities
    from phlo.export_delivery import (
        ExportDeliveryFailed,
        ExportsConfigError,
        build_delivery,
        deliver,
        resolve_targets,
    )
    from phlo.exports import resolve_current_export
    from phlo.orchestrators.selection import get_active_orchestrator

    discover_capabilities()
    get_active_orchestrator().load_user_pipelines()
    found = _find_export(name)
    if found is None:
        return _emit_error(f"no @phlo.export named {name!r} in this project", output_json)
    root, declared = found
    names = list(to) or declared
    if not names:
        return _emit_error(
            f"{name} has no deliver_to destinations; name one with --to", output_json
        )
    try:
        targets = resolve_targets(names)
        manifest, manifest_path = resolve_current_export(root)
    except ExportsConfigError as exc:
        return _emit_error(str(exc), output_json)
    except FileNotFoundError:
        return _emit_error(f"{name} has no published set yet; run the export first", output_json)
    delivery = build_delivery(manifest, manifest_path)
    try:
        results = deliver(delivery, targets)
    except ExportDeliveryFailed as exc:
        if output_json:
            show.raw(
                json_envelope(
                    data={"export": name, "run_id": delivery.run_id, "deliveries": exc.results},
                    errors=[str(exc)],
                    status="error",
                    reason_code="delivery_failed",
                )
            )
        else:
            raise user_error(str(exc), reason_code="delivery_failed") from exc
        return 1
    if output_json:
        show.raw(
            json_envelope(data={"export": name, "run_id": delivery.run_id, "deliveries": results})
        )
    else:
        show.done(
            f"Delivered {name}",
            [
                (
                    result["destination"],
                    result["location"]
                    + (" (already there)" if result.get("already_delivered") else ""),
                )
                for result in results
            ],
            note=f"run {delivery.run_id}",
        )
    return 0


@exports_group.command("deliver", cls=PhloCommand)
@click.argument("export_name")
@click.option(
    "--to",
    "to",
    multiple=True,
    help="Destination name (repeatable). Default: the export's deliver_to.",
)
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the orchestrator container."
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
@require_mutation_authorization("exports.deliver")
def deliver_cmd(
    export_name: str, to: tuple[str, ...], local: bool, output_json: bool = False
) -> None:
    """Send an export's current published set to its destinations again."""
    child = ["phlo", "exports", "deliver", export_name, "--local"]
    for item in to:
        child += ["--to", item]
    if output_json:
        child.append("--json")
    status = None if local else run_in_orchestrator(child)
    if status is None:
        status = _deliver_local(export_name, to, output_json)
    if status:
        sys.exit(status)
