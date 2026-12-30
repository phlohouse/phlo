"""The containers of the project's services: which run, which are broken, and removing them."""

from __future__ import annotations

import subprocess
import time
from typing import TYPE_CHECKING, Any

import click
import yaml

from phlo.cli.commands.services.common import load_compose_services, run_compose
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.cli.output import user_error
from phlo.infrastructure.container_activity import ContainerActivity
from phlo.logging import get_logger
from phlo.runs.recorder import Asked
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence
    from pathlib import Path

logger = get_logger(__name__)

_LOOK_SECONDS = 30
# Some stop a few times before what they need is ready.
_RESTARTS_TOO_MANY = 5


def rendered_services(phlo_dir: Path) -> dict[str, Any]:
    """The services in the project's Compose file; none before there is one."""
    compose_file = phlo_dir / "docker-compose.yml"
    return load_compose_services(compose_file) if compose_file.is_file() else {}


def require_rendered(phlo_dir: Path, names: Iterable[str]) -> None:
    """Refuse a name that is no service of this project, before Compose does in its own words."""
    known = rendered_services(phlo_dir)
    if known and (unknown := [name for name in names if name not in known]):
        raise user_error(
            f"This project has no service called {', '.join(unknown)}.",
            run="phlo services list",
            reason_code="unknown_service",
        )


def running_services(phlo_dir: Path, project_name: str) -> list[str]:
    """The services that run now; none when the container engine does not answer."""
    if not (phlo_dir / "docker-compose.yml").is_file():
        return []
    base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name, creates_containers=False)
    try:
        listed = run_compose(
            [*base, "ps", "--services", "--status", "running"], capture_output=True
        )
    except click.ClickException:
        return []
    return str(listed.stdout or "").split() if listed.returncode == 0 else []


def restart_services(
    phlo_dir: Path, project_name: str, services: Sequence[str], *, always: bool = False
) -> None:
    """Make these running services again, with the settings a change gave them.

    One whose settings are as they were goes on running, unless ``always``.

    Only these: a new password would otherwise restart every service that reads passwords.
    """
    if not services:
        return
    base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name)
    try:
        with Asked("restart", list(services)):
            up = ["up", "-d", "--no-deps", *(["--force-recreate"] if always else [])]
            result = run_compose([*base, *up, *services], capture_output=False)
        applied = result.returncode == 0
    except click.ClickException:
        applied = False
    if not applied:
        click.echo(
            "Warning: could not apply the new settings to running services; "
            "run `phlo services start` to apply them.",
            err=True,
        )


def project_volumes(project_name: str, *, engine: str | None = None) -> set[str] | None:
    """The data volumes the project has, or None when nobody can say."""
    engine = engine or select_project_container_backend().name
    label = f"label=com.docker.compose.project={project_name}"
    try:
        listed = run_compose(
            [engine, "volume", "ls", "--quiet", "--filter", label], capture_output=True
        )
    except click.ClickException:
        return None
    return set(str(listed.stdout or "").split()) if listed.returncode == 0 else None


def remove_new_volumes(
    project_name: str, before: set[str] | None, *, engine: str | None = None
) -> None:
    """Delete the volumes that came since ``before``.

    One that a failed first start left would hold a password the project no longer has.
    """
    now = project_volumes(project_name, engine=engine)
    if before is None or now is None or not now - before:
        return
    engine = engine or select_project_container_backend().name
    run_compose([engine, "volume", "rm", *sorted(now - before)], capture_output=True)


def broken_among(project_name: str, services: Sequence[str]) -> list[str]:
    """Those that stopped with an error, keep stopping, or say they are not healthy.

    A service that is only slow to start is not one of them. When the containers cannot be
    looked at in time, nobody knows, so none is named.
    """
    backend = select_project_container_backend()
    read = getattr(backend, "project_service_statuses", None)
    if not callable(read):
        return []
    try:
        statuses = read(project_name, deadline=time.monotonic() + _LOOK_SECONDS)
        containers = backend.list_project_containers(project_name)
    except (subprocess.SubprocessError, OSError):
        logger.warning("service_containers_not_inspected", project=project_name, exc_info=True)
        return []
    down = {
        status.service
        for status in statuses
        if status.state == "dead"
        or (status.state == "exited" and status.exit_code)
        or status.health == "unhealthy"
    }
    # One that keeps stopping is up for some seconds each time, so its state says little.
    down |= {
        container.service
        for container in containers
        if container.service in services
        and _times_restarted(backend.name, container.name) >= _RESTARTS_TOO_MANY
    }
    return sorted(down & set(services))


def stopped_among(project_name: str, services: Collection[str]) -> set[str]:
    """Those that someone stopped, which can end with an error of their own."""
    backend = select_project_container_backend() if services else None
    if not isinstance(backend, ContainerActivity):
        return set()
    details = backend.project_container_details(project_name)
    return {detail.service for detail in details if detail.was_stopped}.intersection(services)


def _times_restarted(engine: str, container: str) -> int:
    try:
        looked = run_compose(
            [engine, "inspect", "--format", "{{.RestartCount}}", container], capture_output=True
        )
    except click.ClickException:
        return 0
    count = str(looked.stdout or "").strip()
    return int(count) if looked.returncode == 0 and count.isdigit() else 0


def _profiles(service: object) -> list[str]:
    return list(service.get("profiles") or []) if isinstance(service, dict) else []


def remove_containers(phlo_dir: Path, project_name: str, services: Sequence[str]) -> bool:
    """Stop these services and remove their containers; their data volumes stay."""
    defined = rendered_services(phlo_dir)
    services = [service for service in services if service in defined]
    if not services:
        return True
    profiles = sorted({name for service in services for name in _profiles(defined.get(service))})
    base = compose_base_cmd(
        phlo_dir=phlo_dir, project_name=project_name, profiles=profiles, creates_containers=False
    )
    result = run_compose([*base, "rm", "--stop", "--force", *services], capture_output=False)
    return result.returncode == 0


def restart_project_runtimes(*, phlo_dir: Path, project_name: str) -> None:
    """Restart the services that load project packages, so they pick up new ones."""
    compose_file = phlo_dir / "docker-compose.yml"
    try:
        rendered = load_yaml(compose_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        rendered = {}
    # Services that install the mounted project's dependencies when they start
    # (they declare host_identity) only see a new plugin package after a restart.
    from phlo.plugins.compose.artifacts import host_identity_home

    services = [
        name
        for name, config in (rendered.get("services") or {}).items()
        if host_identity_home(config) is not None
    ]
    if not services:
        return
    click.echo(f"Restarting {', '.join(services)} to load the new packages...")
    cmd = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name)
    cmd.extend(["restart", *services])
    result = run_compose(cmd, check=False, capture_output=False)
    if result.returncode != 0:
        click.echo(
            f"Warning: could not restart {', '.join(services)}; restart them with "
            f"`phlo services restart --service {','.join(services)}`.",
            err=True,
        )
