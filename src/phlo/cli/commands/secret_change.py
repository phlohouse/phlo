"""``phlo secrets set --apply``: give a new value to the services that read it, or put it back."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import click

from phlo import secret_rotation as rotation
from phlo.cli.output import user_error
from phlo.config import project_secrets as store
from phlo.config.project import runs_without_containers
from phlo.config.secret_ages import secret_ages, set_secret_ages

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

# Every secret is in the environment of the programs phlo starts. These would decide how
# such a program runs, which is no secret's business.
_STEERS_PROGRAMS = re.compile(
    r"PATH|HOME|SHELL|USER|IFS|ENV|TMPDIR|NODE_OPTIONS|(HTTPS?|ALL|NO)_PROXY|PYTHON[A-Z]*"
    r"|DOCKER_(HOST|CONFIG|CONTEXT|CERT_PATH|TLS.*|BUILDKIT|API_VERSION|CLI_.*|DEFAULT_.*)"
    r"|GIT_(ASKPASS|CONFIG.*|DIR|EDITOR|EXEC_PATH|EXTERNAL_.*|PAGER|PROXY_COMMAND|SSH.*|TEMPLATE.*)"
    r"|(BASH|BUILDKIT|BUILDX|COMPOSE|CONTAINER|CONTAINERS|DYLD|LD|PODMAN|SSL|UV|XDG)_.*",
    re.IGNORECASE,
)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")


def refused_name(name: str) -> str | None:
    """Why a secret of one's own cannot have this name."""
    if not _NAME.fullmatch(name):
        return f"{name!r} is not a name: use letters, digits and _, and do not start with a digit."
    if _STEERS_PROGRAMS.fullmatch(name):
        return f"{name} decides how programs run, so a secret cannot have that name."
    return None


def apply_change(
    root: Path, name: str, value: str | None, *, report: Callable[[str], None]
) -> list[str]:
    """Store ``value`` (None removes it), then restart what reads it. Returns those services.

    A service that worked before and does not start with the new value gets the old one back.
    """
    if problem := refused_name(name):
        raise click.ClickException(problem)
    phlo_dir = root / ".phlo"
    stack, reached, broken, made_by_phlo = reached_by(root, [name])
    if name in made_by_phlo:
        raise user_error(
            f"phlo made {name}, and changes it itself.", run=f"phlo secrets rotate {name}"
        )
    before = store.read_project_secrets(phlo_dir).get(name)
    age = secret_ages(phlo_dir).get(name)
    if before == value:
        return []
    store.update_project_secrets(phlo_dir, {name: value})
    if not reached:
        report("Nothing that reads it runs now. It gets the value when it starts.")
        return []
    try:
        _restart(stack, reached, broken, report)
    except rotation.RotationError as failure:
        report("Putting the old value back...")
        store.update_project_secrets(phlo_dir, {name: before})
        set_secret_ages(phlo_dir, {name: age})
        try:
            _restart(stack, reached, broken, report)
        except rotation.RotationError as exc:
            raise user_error(
                f"{failure}\nThe old value is back, but {exc}.", run="phlo services start"
            ) from failure
        raise click.ClickException(f"{failure}\nThe old value is back.") from failure
    return reached


def reached_by(
    root: Path, names: Iterable[str]
) -> tuple[rotation.RunningServices, list[str], list[str], set[str]]:
    """What runs the services, those that read ``names``, the broken ones, and phlo's own secrets."""
    from phlo.secret_readers import readers_of_containers
    from phlo.upgrade.engine import subprocess_runner

    if runs_without_containers(root):
        from phlo.cli.commands.services.containerless import ProcessStack, rotated_services

        processes = ProcessStack(root)
        made = {secret for service in rotated_services(root) for secret in service.rotations}
        return processes, processes.running_services(), [], made
    containers = rotation.RotationStack(root, subprocess_runner)
    services = rotation.installed_services(root)
    reads = readers_of_containers(root, services).of_any(names)
    running = containers.running_services()
    up = sorted({*running, *containers.restarting_services()} & reads) if running else []
    broken = containers.wait_healthy(up, 0) if up else []
    return containers, up, broken, {name for service in services for name in service.rotations}


def _restart(
    stack: rotation.RunningServices,
    services: list[str],
    broken: list[str],
    report: Callable[[str], None],
) -> None:
    report(f"Restarting {', '.join(services)}...")
    stack.recreate(services)
    worked = [service for service in services if service not in broken]
    if unhealthy := stack.wait_healthy(worked, rotation.HEALTH_TIMEOUT_SECONDS):
        raise rotation.RotationError(f"{', '.join(unhealthy)} did not become healthy")
