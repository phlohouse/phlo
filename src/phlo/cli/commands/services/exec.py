"""Run the ``phlo services exec`` command.

Runs an arbitrary command inside a running service container via the compose
backend. Treated as a mutation: the command passes through mutation
authorization before any container is touched.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import click
import yaml

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.utils import ensure_compose_project, require_container_backend
from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
from phlo.cli.infrastructure.utils import get_project_name
from phlo.logging import get_logger
from phlo.plugins.compose.secret_env import declares_secret_env, with_secret_env
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)


def _compose_service(compose_file: Path, service_name: str) -> dict:
    """Return the service's rendered Compose definition, or an empty one."""
    try:
        config = load_yaml(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    service = (config.get("services") or {}).get(service_name)
    return service if isinstance(service, dict) else {}


def _project_mount(service: dict, compose_dir: Path) -> str | None:
    """Return where the service has the project directory, if it mounts it."""
    project_dir = compose_dir.parent.resolve()
    for volume in service.get("volumes") or []:
        if isinstance(volume, dict):
            source, target = volume.get("source"), volume.get("target")
        else:
            source, _, rest = str(volume).partition(":")
            target = rest.partition(":")[0]
        if not source or not target or not str(source).startswith((".", "/")):
            continue
        if (compose_dir / str(source)).resolve() == project_dir:
            return str(target)
    return None


@click.command(
    "exec",
    context_settings={"ignore_unknown_options": True},
    help=(
        "Run a command inside a running phlo service container. It starts in the "
        "project directory when the service mounts it, as the Dagster services do."
    ),
)
@click.argument("service_name")
@click.argument("command", nargs=-1, type=click.UNPROCESSED)
@click.option("--tty/--no-tty", default=False, show_default=True, help="Allocate a TTY.")
@click.option(
    "--user",
    "exec_user",
    default=None,
    help=(
        "User to run as, e.g. root. Services that run as the host user (the Dagster "
        "services) default to it, so files the command writes stay yours."
    ),
)
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@require_mutation_authorization("services.exec")
def exec_cmd(
    service_name: str,
    command: tuple[str, ...],
    tty: bool,
    exec_user: str | None,
    backend_name: str | None,
) -> None:
    """Run a command inside a running phlo service container.

    Examples:
        phlo services exec <service> -- dbt run --select my_model
        phlo services exec trino -- trino --execute "SELECT 1"
        phlo services exec --tty postgres -- psql
    """
    if not command:
        raise click.ClickException("Provide a command after `--`.")

    require_container_backend(backend_name)
    phlo_dir = ensure_compose_project()
    project_name = get_project_name()
    logger.info(
        "services_exec_requested",
        project_name=project_name,
        service_name=service_name,
        tty=tty,
        command_name=command[0],
        arg_count=max(len(command) - 1, 0),
        backend_name=backend_name or "auto",
    )

    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        backend_name=backend_name,
        creates_containers=False,
    )
    cmd.append("exec")
    # Without a caller-side terminal, disable the compose pseudo-TTY so piped
    # stdin and captured output work instead of failing on TTY allocation.
    if not tty:
        cmd.append("-T")
    if exec_user:
        cmd.extend(["--user", exec_user])
    else:
        cmd.extend(host_identity_exec_args(service_name, backend_name=backend_name))
    service = _compose_service(phlo_dir / "docker-compose.yml", service_name)
    # Relative paths mean the same file as on the host.
    if project_mount := _project_mount(service, phlo_dir):
        cmd.extend(["--workdir", project_mount])
    cmd.append(service_name)
    # A service whose credentials arrive through secret_env keeps them out of
    # its container environment, so load them for the exec'd command too.
    if declares_secret_env(service):
        cmd.extend(with_secret_env(command))
    else:
        cmd.extend(command)

    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        raise click.ClickException(
            f"Command exited with status {result.returncode} in service {service_name}."
        )
