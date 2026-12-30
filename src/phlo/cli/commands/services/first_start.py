"""The first start of new containers: bring them up, wait for them, and finish their setup."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import click

from phlo.cli.commands.services.common import load_compose_service_names, run_compose
from phlo.cli.commands.services.running import broken_among, restart_services
from phlo.cli.commands.services.utils import _run_service_hooks
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.logging import get_logger
from phlo.runs.recorder import Asked
from phlo.secret_rotation import RotationStack
from phlo.upgrade.engine import subprocess_runner

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

logger = get_logger(__name__)

# A tool's first start can take minutes: Superset, say, sets up its database first.
_READY_SECONDS = 300
_LOOK_SECONDS = 30


class NotStarted(Exception):
    """A new service did not start; the text says which one and why."""


def start_new(
    *,
    phlo_dir: Path,
    project_name: str,
    profile_names: tuple[str, ...],
    service_names: list[str],
) -> None:
    """Start newly-added services, or raise NotStarted."""
    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=profile_names,
    )
    # Only these: what they need runs already or is among them. Compose would otherwise make
    # every service again that reads the project's passwords, once there is a new one.
    cmd.extend(["up", "-d", "--no-deps", *service_names])
    if not sys.stdout.isatty():
        # In a log, each step of a download would be a line.
        cmd.insert(cmd.index("up") + 1, "--quiet-pull")
    said = f"{', '.join(service_names)} did not start. This failed: {' '.join(cmd)}"
    try:
        with Asked("start", service_names):
            result = run_compose(cmd, check=False, capture_output=False)
    except click.ClickException as exc:
        logger.error("services_add_start_exception", project_name=project_name, exc_info=True)
        raise NotStarted(f"{said}\n{exc.format_message()}") from exc
    if result.returncode != 0:
        logger.warning(
            "services_add_start_failed",
            project_name=project_name,
            profile_count=len(profile_names),
            service_count=len(service_names),
            returncode=result.returncode,
        )
        raise NotStarted(said)
    logger.info(
        "services_add_start_succeeded",
        project_name=project_name,
        profile_count=len(profile_names),
        service_count=len(service_names),
    )


def finish_setup(
    *,
    phlo_dir: Path,
    project_name: str,
    started: list[str],
    restarts: Sequence[str] = (),
    restart_processes: Callable[[], None] = lambda: None,
) -> None:
    """Finish the setup of the new services, as ``phlo services start`` does.

    A service can need a step once it is ready (PostgREST is pointed at the
    published schemas, Hasura tracks their tables, Superset gets its database).

    ``restarts`` run already, and have new settings because of the new ones, such as a password
    by which to know them. They get those once nothing new has failed, and before those steps.
    ``restart_processes`` does the same for those that are processes and not containers.
    """
    compose_file = phlo_dir / "docker-compose.yml"
    rendered = load_compose_service_names(compose_file)
    names = [name for name in started if name in rendered]
    if not names:
        restart_services(phlo_dir, project_name, restarts)
        restart_processes()
        return
    if slow := _wait_until_ready(project_name, names):
        logger.warning("services_add_not_ready", services=slow)
        click.echo(
            f"Warning: {', '.join(slow)} did not answer within {_READY_SECONDS // 60} minutes, "
            "and may still be starting. Run `phlo services start` later to finish setting it up.",
            err=True,
        )
    if restarts:
        restart_services(phlo_dir, project_name, restarts)
        _stack().wait_healthy(list(restarts), _READY_SECONDS)
    restart_processes()
    _run_service_hooks(
        "post_start",
        [name for name in names if name not in slow],
        project_name=project_name,
        project_root=Path.cwd(),
    )


def _stack() -> RotationStack:
    return RotationStack(Path.cwd(), subprocess_runner)


def _wait_until_ready(project_name: str, names: list[str]) -> list[str]:
    """Wait for the new services, but no longer once one keeps failing. Returns the slow ones."""
    deadline = time.monotonic() + _READY_SECONDS
    while True:
        slow = _stack().wait_healthy(names, _LOOK_SECONDS)
        if not slow:
            return []
        if broken := broken_among(project_name, names):
            raise NotStarted(_why_broken(broken))
        if time.monotonic() >= deadline:
            return slow


def _why_broken(services: list[str]) -> str:
    """Name each broken service, with the last lines of its log."""
    parts = []
    for service in services:
        words = _stack().last_words(service)
        parts.append(
            "\n".join([f"{service} did not start. The last lines of its log:", *words])
            if words
            else f"{service} did not start, and its log is empty."
        )
    return "\n".join(parts)
