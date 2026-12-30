"""Run a phlo command inside the orchestrator's container.

That container holds the project's credentials, its pipeline code and the way
to its services, so a command that reads or changes tables runs there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import click

if TYPE_CHECKING:
    from collections.abc import Sequence


def orchestrator_command(child: Sequence[str]) -> list[str] | None:
    """How to run ``child`` there; None when the project's work runs in this process."""
    from phlo.cli.commands.as_process import command_as, runs_as_process
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.config.project import runs_without_containers
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.plugins.compose.secret_env import with_secret_env

    if runs_without_containers():
        return None
    try:
        phlo_dir = ensure_phlo_dir()
    except (SystemExit, click.ClickException):
        return None
    service = get_active_orchestrator().exec_service_name()
    if not service:
        return None
    if runs_as_process(phlo_dir.parent, service):
        return command_as(service, child)
    return [
        *compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name()),
        "exec",
        "-T",
        *host_identity_exec_args(service),
        service,
        *with_secret_env([*child]),
    ]


def not_running_hint(errors: str) -> str:
    """What to do when the container that a command runs in is not there, or nothing."""
    if "is not running" not in errors:
        return ""
    return "This command runs in that service. Start the project first: phlo services start\n"
