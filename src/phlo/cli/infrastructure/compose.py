"""Build docker/podman compose commands for a phlo project's selected backend.

Single seam between CLI commands and the container backend: the backend is
chosen per project (with an optional CLI override) and supplies the base
compose tokens, so callers never hardcode docker or podman.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING

from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.infrastructure.container_backend import without_creating_containers

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


def compose_base_cmd(
    *,
    phlo_dir: Path,
    project_name: str,
    profiles: Iterable[str] = (),
    backend_name: str | None = None,
    creates_containers: bool = True,
) -> list[str]:
    """Build the base compose command for a phlo project.

    The backend is selected per project unless overridden; profiles enable
    named compose profile groups. A command that creates no container
    (``creates_containers=False``) also works while the secrets cannot be read.
    """
    backend = select_project_container_backend(cli_backend=backend_name)
    with nullcontext() if creates_containers else without_creating_containers():
        return backend.compose_base_cmd(
            phlo_dir=phlo_dir,
            project_name=project_name,
            profiles=tuple(profiles),
        )


# The home a host-identity service's entrypoint prepares for the user it drops to.
RUNTIME_HOME = "/var/lib/phlo-runtime"


def _runs_as_host(service: str) -> bool:
    from phlo.plugins.discovery.services import ServiceDiscovery

    definition = ServiceDiscovery().get_service(service)
    return bool(definition is not None and definition.host_identity)


def host_identity_exec_args(service: str, *, backend_name: str | None = None) -> list[str]:
    """Exec options that run a command as the identity ``service`` itself runs as.

    Services that declare ``host_identity`` in their service.yaml start as root
    only to bootstrap, then drop to the host user so files they write in the
    mounted project stay the host's. An exec without ``--user`` runs as root
    instead, and the root-owned files it leaves (dbt ``target/``, ``/tmp/phlo-*``, ``data/``) break the next
    run as the host user (#1542). Empty for other services and off Linux.
    """
    from phlo.infrastructure.container_backend import project_container_host_identity

    identity = project_container_host_identity(cli_backend=backend_name)
    if identity is None or not _runs_as_host(service):
        return []
    uid, gid = identity
    return ["--user", f"{uid}:{gid}", "-e", f"HOME={RUNTIME_HOME}"]
