"""Command `phlo connections`: list and test the databases named in ``connections:``.

``list`` checks every configured connection on this machine (names, types,
secrets and settings) without connecting. ``test`` connects to one and runs a
trivial query, inside the active orchestrator's service container by default,
where pipelines run and the connection's drivers are installed; ``--local``
runs it in this process.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import sys
from typing import Any

import click

from phlo.cli import show
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_envelope


@click.group("connections", cls=PhloGroup)
def connections_group() -> None:
    """Warehouses and other databases outside the stack that pipelines read and write."""


def _emit_error(message: str, output_json: bool, reason: str = "configuration_error") -> int:
    if output_json:
        show.raw(json_envelope(errors=[message], status="error", reason_code=reason))
    else:
        show.failed(message)
    return 1


@connections_group.command("list", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def list_cmd(output_json: bool = False) -> None:
    """List configured connections and check their settings (no connection is made)."""
    from phlo.connections import ConnectionsConfigError, configured_connections, resolve_connection

    rows: list[dict[str, Any]] = []
    for name, entry in sorted(configured_connections().items()):
        row: dict[str, Any] = {"name": name, "type": entry.type}
        try:
            resolve_connection(name)
        except ConnectionsConfigError as exc:
            row.update(status="error", error=str(exc))
        else:
            row["status"] = "ok"
        rows.append(row)
    failed = any(row["status"] == "error" for row in rows)
    if output_json:
        show.raw(json_envelope(data={"connections": rows}, status="error" if failed else "success"))
    elif not rows:
        show.line("No connections are configured (connections: in phlo.yaml).")
    else:
        show.table(
            ["Connection", "Type", "State"],
            [
                [
                    row["name"],
                    row.get("type"),
                    f"{show.mark('✓')} settings are complete"
                    if row["status"] == "ok"
                    else f"{show.mark('✗')} {row['error']}",
                ]
                for row in rows
            ],
        )
        show.what_next([("phlo connections test <name>", "try to reach one")])
    if failed:
        sys.exit(1)


def _test_local(name: str, output_json: bool) -> int:
    from phlo.capabilities.connection_types import ConnectionUnavailable
    from phlo.connections import ConnectionsConfigError, probe

    try:
        detail = probe(name)
    except ConnectionsConfigError as exc:
        return _emit_error(str(exc), output_json)
    except ConnectionUnavailable as exc:
        return _emit_error(str(exc), output_json, "unreachable")
    if output_json:
        show.raw(json_envelope(data={"name": name, "detail": detail}))
    else:
        show.done(f"{name} can be reached", note=detail)
    return 0


@connections_group.command("test", cls=PhloCommand)
@click.argument("name")
@click.option(
    "--local", is_flag=True, help="Run in this process instead of the orchestrator container."
)
@click.option("--json", "output_json", is_flag=True, help="Emit a structured command result.")
def test_cmd(name: str, local: bool, output_json: bool = False) -> None:
    """Connect to one connection and run a trivial query; writes nothing."""
    from phlo.cli.commands.exports import run_in_orchestrator

    child = ["phlo", "connections", "test", name, "--local", *(["--json"] if output_json else [])]
    status = None if local else run_in_orchestrator(child)
    if status is None:
        status = _test_local(name, output_json)
    if status:
        sys.exit(status)
