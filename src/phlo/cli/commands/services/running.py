"""The containers of the project's services: which run, which are broken, and removing them."""

from __future__ import annotations

import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import click

from phlo.cli.commands.services.common import load_compose_services, run_compose
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.runs.recorder import Asked

_LOOK_SECONDS = 30
# Some stop a few times before what they need is ready.
_RESTARTS_TOO_MANY = 5


def rendered_services(phlo_dir: Path) -> dict[str, Any]:
    """The services in the project's Compose file; none before there is one."""
    compose_file = phlo_dir / "docker-compose.yml"
    return load_compose_services(compose_file) if compose_file.is_file() else {}


def running_services(phlo_dir: Path, project_name: str) -> list[str]:
    """The services that run now; none when the container engine does not answer."""
    if not (phlo_dir / "docker-compose.yml").is_file():
        return []
    base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name)
    try:
        listed = run_compose(
            [*base, "ps", "--services", "--status", "running"], capture_output=True
        )
    except click.ClickException:
        return []
    return str(listed.stdout or "").split() if listed.returncode == 0 else []


def restart_services(phlo_dir: Path, project_name: str, services: Sequence[str]) -> None:
    """Make these running services again, with the settings a change gave them.

    Only these: a new password would otherwise restart every service that reads passwords.
    """
    if not services:
        return
    base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name)
    try:
        with Asked("restart", list(services)):
            result = run_compose([*base, "up", "-d", "--no-deps", *services], capture_output=False)
        applied = result.returncode == 0
    except click.ClickException:
        applied = False
    if not applied:
        click.echo(
            "Warning: could not apply the new settings to running services; "
            "run `phlo services start` to apply them.",
            err=True,
        )


def project_volumes(project_name: str) -> set[str] | None:
    """The data volumes the project has, or None when nobody can say."""
    engine = select_project_container_backend().name
    label = f"label=com.docker.compose.project={project_name}"
    try:
        listed = run_compose(
            [engine, "volume", "ls", "--quiet", "--filter", label], capture_output=True
        )
    except click.ClickException:
        return None
    return set(str(listed.stdout or "").split()) if listed.returncode == 0 else None


def remove_new_volumes(project_name: str, before: set[str] | None) -> None:
    """Delete the volumes that came since ``before``.

    One that a failed first start left would hold a password the project no longer has.
    """
    now = project_volumes(project_name)
    if before is None or now is None or not now - before:
        return
    engine = select_project_container_backend().name
    run_compose([engine, "volume", "rm", *sorted(now - before)], capture_output=True)


def broken_among(project_name: str, services: Sequence[str]) -> list[str]:
    """Those that stopped with an error, keep stopping, or say they are not healthy.

    A service that is only slow to start is not one of them.
    """
    backend = select_project_container_backend()
    read = getattr(backend, "project_service_statuses", None)
    if not callable(read):
        return []
    down = {
        status.service
        for status in read(project_name, deadline=time.monotonic() + _LOOK_SECONDS)
        if status.state == "dead"
        or (status.state == "exited" and status.exit_code)
        or status.health == "unhealthy"
    }
    # One that keeps stopping is up for some seconds each time, so its state says little.
    down |= {
        container.service
        for container in backend.list_project_containers(project_name)
        if container.service in services
        and _times_restarted(backend.name, container.name) >= _RESTARTS_TOO_MANY
    }
    return sorted(down & set(services))


def _times_restarted(engine: str, container: str) -> int:
    try:
        looked = run_compose(
            [engine, "inspect", "--format", "{{.RestartCount}}", container], capture_output=True
        )
    except click.ClickException:
        return 0
    count = str(looked.stdout or "").strip()
    return int(count) if looked.returncode == 0 and count.isdigit() else 0


def why_broken(services: Sequence[str]) -> str:
    """Name each broken service, with the last lines of its log."""
    from phlo.cli.commands.services.apply import stack

    parts = []
    for service in services:
        words = stack().last_words(service)
        parts.append(
            "\n".join([f"{service} did not start. The last lines of its log:", *words])
            if words
            else f"{service} did not start, and its log is empty."
        )
    return "\n".join(parts)


def _profiles(service: object) -> list[str]:
    return list(service.get("profiles") or []) if isinstance(service, dict) else []


def remove_containers(phlo_dir: Path, project_name: str, services: Sequence[str]) -> bool:
    """Stop these services and remove their containers; their data volumes stay."""
    defined = rendered_services(phlo_dir)
    services = [service for service in services if service in defined]
    if not services:
        return True
    profiles = sorted({name for service in services for name in _profiles(defined.get(service))})
    base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name, profiles=profiles)
    result = run_compose([*base, "rm", "--stop", "--force", *services], capture_output=False)
    return result.returncode == 0
