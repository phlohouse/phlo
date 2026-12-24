"""``phlo services boot``: start the project's services when the machine starts.

A stack in containers needs nothing here: its container engine starts what ran
before. Services that run as processes are started by the scheduler of the host,
as ``phlo backup schedule`` uses it, so no administrator is needed.
"""

from __future__ import annotations

from pathlib import Path

import click

from phlo.backup.schedule import AT_BOOT, HostJob, Installed, ScheduleError
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import json_option, report, user_error

START_AT_BOOT = HostJob(
    "start-at-boot", ("services", "start"), Path(".phlo/logs/start-at-boot.log")
)
_CONTAINERS = (
    "This project's services run in containers, which restart by themselves when their engine "
    "does. Make sure that Docker (or Podman) starts with the machine."
)


def _in_containers() -> bool:
    from phlo.config.project import runs_without_containers

    return not runs_without_containers(Path.cwd())


def _moment(entry: Installed) -> str:
    return "when you sign in" if entry.scheduler == "task-scheduler" else "when the machine does"


@click.group("boot", cls=PhloGroup)
def boot_group() -> None:
    """Start the services when the machine starts."""


@boot_group.command("enable", cls=PhloCommand)
@json_option
@require_mutation_authorization("services.boot")
def enable(output_json: bool) -> None:
    """Start the services by themselves after a reboot.

    Examples:
        phlo services boot enable
    """
    from phlo.backup import schedule
    from phlo.cli.commands.services.common import load_enabled_service_names

    if _in_containers():
        report(_CONTAINERS, enabled=True, by="containers", output_json=output_json)
        return
    if not load_enabled_service_names(Path.cwd()):
        raise user_error(
            "this project has no services to start", run="phlo services add observatory"
        )
    try:
        entry = schedule.install(Path.cwd(), AT_BOOT, job=START_AT_BOOT)
    except (ScheduleError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    report(
        f"The services start {_moment(entry)}. What that start says goes to {START_AT_BOOT.log}.",
        enabled=True,
        by=entry.scheduler,
        entry=entry.entry,
        output_json=output_json,
    )


@boot_group.command("disable", cls=PhloCommand)
@json_option
@require_mutation_authorization("services.boot")
def disable(output_json: bool) -> None:
    """Leave the services stopped after a reboot.

    Examples:
        phlo services boot disable
    """
    from phlo.backup import schedule

    if _in_containers():
        report(_CONTAINERS, enabled=True, by="containers", output_json=output_json)
        return
    try:
        removed = schedule.remove(Path.cwd(), job=START_AT_BOOT)
    except (ScheduleError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    report(
        "The services stay stopped after a reboot."
        if removed
        else "The services were not set to start with the machine.",
        enabled=False,
        removed=removed,
        output_json=output_json,
    )


@boot_group.command("status", cls=PhloCommand)
@json_option
def status(output_json: bool) -> None:
    """Say whether the services start with the machine.

    Examples:
        phlo services boot status
    """
    from phlo.backup import schedule

    if _in_containers():
        report(_CONTAINERS, enabled=True, by="containers", output_json=output_json)
        return
    entry = schedule.installed(Path.cwd(), job=START_AT_BOOT)
    report(
        f"The services start {_moment(entry)}."
        if entry.entry
        else "The services do not start with the machine. Turn it on with: "
        "phlo services boot enable",
        enabled=entry.entry is not None,
        by=entry.scheduler,
        entry=entry.entry,
        output_json=output_json,
    )
