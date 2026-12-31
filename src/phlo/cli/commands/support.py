"""Offline support-status CLI command.

Compares installed phlo artifacts against the bundled release manifest
without network access. Exit codes are contractual: 0 compatible,
1 incompatible, 2 unknown (no manifest). JSON output is stable and
sorted for machine consumption.
Registered into the phlo CLI by src/phlo/cli/main.py; reads support status from
phlo.capabilities.support_status.
"""

from __future__ import annotations

import json
from typing import Any

import click

from phlo.capabilities.support_status import support_status
from phlo.cli import show


def _print(status: dict[str, Any]) -> None:
    manifest = status["manifest"]
    gates = status.get("gates") or {}
    compatible = status["compatible"]
    show.answer(
        "✓" if compatible else "!" if compatible is None else "✗",
        {
            True: "The installed packages fit this phlo",
            False: "Some packages do not fit this phlo",
        }.get(compatible, "Whether the packages fit this phlo is not known"),
        {
            "For production": "yes" if status["production_ready"] else "not yet",
            "Release checks open": ", ".join(
                sorted(name for name, state in gates.items() if state != "passed")
            )
            or None,
            "Release set": f"{manifest['source']} ({manifest['trust']}, {manifest['staleness']})",
        },
    )
    show.line()
    show.table(
        ["Package", "State", "Expected", "Installed"],
        [
            [item["name"], item["status"], item["expected"], item["installed"]]
            for item in status["items"]
        ],
    )
    show.what_next([("phlo services preflight --production", "check this project's own setup")])


@click.group("support")
def support_group() -> None:
    """Inspect the bundled, offline support contract."""


@support_group.command("status")
@click.option("--json", "output_json", is_flag=True, help="Emit stable JSON output.")
def status_cmd(output_json: bool) -> None:
    """Compare installed phlo artifacts with the bundled release set."""
    status = support_status()
    if output_json:
        show.raw(json.dumps(status, sort_keys=True))
    else:
        _print(status)
    if status["compatible"] is None:
        raise click.exceptions.Exit(2)
    if not status["compatible"]:
        raise click.exceptions.Exit(1)
