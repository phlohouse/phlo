"""Container backend detection and control for Docker and Podman.

Both backends implement a common protocol over their compose tooling. Backend
selection follows CLI override, then environment, then phlo.yaml infrastructure
config; an unsupported choice is an error, never a fallback.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import time
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from time import monotonic as _monotonic
from typing import Literal, Protocol, cast

import click

from phlo.config.layout import env_defaults_path, project_env_paths
from phlo.config.process import get_process_settings
from phlo.config.project_secrets import (
    BACKUP_KEYS_PREFIX,
    SecretsUnavailableError,
    encrypted_secrets_path,
    forget_provider_values,
    is_managed,
    project_env_layers,
    read_project_secrets,
    render_runtime_secrets,
    secrets_form,
    service_secrets,
)
from phlo.hostjobs import steps
from phlo.infrastructure.container_activity import (
    ContainerDetail,
    ContainerEvent,
    ContainerLine,
    read_details,
    read_events,
    read_output,
    watch_command,
)
from phlo.infrastructure.container_disk import DiskUse, read_disk_use
from phlo.infrastructure.container_usage import (
    ContainerUsageSample,
    RuntimeCapacity,
    read_capacity,
    read_usage,
    stream_command,
)
from phlo.logging_context import get_logger
from phlo.plugins.compose.secret_env import PROJECT_SECRETS_VARIABLE, SECRETS_REVISION_VARIABLE
from phlo.security.mode import requires_http_authorization

logger = get_logger(__name__)

BackendName = Literal["docker", "podman", "auto"]


class ContainerRuntimeUnavailable(OSError):
    """The container runtime did not answer, so project status is unknown."""


def _runtime_unavailable(runtime: str, stderr: str) -> ContainerRuntimeUnavailable:
    detail = next((line.strip() for line in stderr.splitlines() if line.strip()), "")
    start = (
        "Start Docker (Docker Desktop, Colima or the Docker daemon)"
        if runtime == "Docker"
        else "Start Podman (podman machine start)"
    )
    message = (
        f"{runtime} isn't reachable, so phlo can't see the project's containers. "
        f"{start} and try again."
    )
    if detail:
        message += f" ({runtime} said: {detail})"
    return ContainerRuntimeUnavailable(message)


@dataclass(frozen=True)
class ContainerInfo:
    """Describe one container in a compose project."""

    service: str
    name: str
    state: str
    labels: dict[str, str]
    ports: str


@dataclass(frozen=True)
class ServiceStatus:
    """Runtime state used to decide whether a compose service is ready.

    ``health`` is populated only when the backend reports a container health
    check. ``exit_code`` is populated from an inspected container state when
    available, allowing callers to distinguish successful one-shot services
    from failed ones.
    """

    service: str
    state: str
    health: str | None
    exit_code: int | None = None


class ContainerBackend(Protocol):
    """Contract shared by the Docker and Podman backends."""

    name: str

    def compose_base_cmd(
        self,
        *,
        phlo_dir: Path,
        project_name: str,
        profiles: tuple[str, ...] = (),
    ) -> list[str]:
        """Return base compose command tokens."""

    def check_available(self) -> tuple[bool, str | None]:
        """Return availability and remediation message."""

    def list_project_containers(self, project_name: str) -> list[ContainerInfo]:
        """Return project containers; raise OSError when runtime status is unavailable."""

    def project_service_statuses(
        self, project_name: str, *, deadline: float
    ) -> list[ServiceStatus]:
        """Return running and stopped compose service states for readiness checks."""

    def container_exec_cmd(
        self,
        *,
        container_name: str,
        command: list[str],
        env: dict[str, str] | None = None,
        workdir: str | None = None,
        user: str | None = None,
        interactive: bool = False,
    ) -> list[str]:
        """Return command tokens for executing a process inside a running container.

        ``interactive`` keeps the caller's standard input attached to the process.
        """

    def compose_logging(self, max_size: str, max_files: int) -> dict[str, object]:
        """Return the Compose ``logging:`` block that rotates a service's logs."""


ALLOW_COMPOSE_LAYERS_ENV = "PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS"
_TRUTHY = {"1", "true", "yes", "on"}
_layers_warned = False


def _project_yaml_env(phlo_dir: Path) -> dict[str, str]:
    """Return the ``env:`` mapping of the project's phlo.yaml (empty when unreadable)."""
    from phlo.config.project_file import settings_or_empty

    env = settings_or_empty(phlo_dir.parent).get("env")
    return {str(k): str(v) for k, v in env.items()} if isinstance(env, dict) else {}


def _warn(text: str) -> None:
    """Warn on standard error, as ``phlo.cli.show`` does, which this layer may not import."""
    click.echo(f"{click.style('!', fg='yellow')} {text}", err=True)  # noqa: TID251  # reason: infrastructure is below the CLI


def validate_development_compose_layers(phlo_dir: Path) -> None:
    """Refuse shared layers in production unless the user explicitly allows them.

    Existing production checks inspect the generated base, not merged layers,
    so by default every source is checked conservatively and a layer is
    refused. ``PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS=true`` (environment,
    phlo.yaml ``env:`` or the env files; ``phlo services start
    --allow-compose-layers`` sets it for one run) is the explicit opt-out: the
    layers are used and a warning says production checks do not see them.
    """
    sources = [
        *(values for _, values in project_env_layers(phlo_dir)),
        os.environ,
    ]
    protected = requires_http_authorization() or any(
        source.get("PHLO_ENVIRONMENT", "").strip().lower()
        in {"prod", "production", "staging", "regulated"}
        # The removed PHLO_REGULATED_MODE still protects, so a stale value fails closed.
        or any(
            source.get(key, "").strip().lower() in _TRUTHY
            for key in ("PHLO_REGULATED", "PHLO_REGULATED_MODE")
        )
        for source in sources
    )
    if not protected:
        return
    allowed = any(
        source.get(ALLOW_COMPOSE_LAYERS_ENV, "").strip().lower() in _TRUTHY
        for source in (*sources, _project_yaml_env(phlo_dir))
    )
    if not allowed:
        raise click.ClickException(
            "Compose override layers are supported only for development. "
            "Remove the layers and use phlo.yaml for production configuration, or pass "
            f"--allow-compose-layers ({ALLOW_COMPOSE_LAYERS_ENV}=true) to use them anyway."
        )
    global _layers_warned
    if not _layers_warned:
        _layers_warned = True
        logger.warning("production_compose_layers_allowed", phlo_dir=str(phlo_dir))
        _warn(
            f"Using Compose override layers in a protected environment "
            f"({ALLOW_COMPOSE_LAYERS_ENV} is set). Production readiness checks inspect only "
            "the generated base, so they do not see what the layers change."
        )


def project_compose_paths(phlo_dir: Path) -> tuple[Path, ...]:
    """Return ordered layer candidates, including absent optional inputs."""
    platform_name = {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(
        platform.system()
    )
    paths = [phlo_dir / "docker-compose.yml", phlo_dir / "compose.shared.yaml"]
    if platform_name:
        paths.append(phlo_dir / f"compose.{platform_name}.yaml")
    return (
        *paths,
        phlo_dir / "overrides" / "compose.host.yaml",
        phlo_dir / "overrides" / "compose.yaml",
        phlo_dir / "compose.local.yaml",
    )


def _compose_base_cmd(
    *,
    binary: str,
    phlo_dir: Path,
    project_name: str,
    profiles: tuple[str, ...] = (),
) -> list[str]:
    compose_file = phlo_dir / "docker-compose.yml"
    env_file = env_defaults_path(phlo_dir)
    env_files = [path for path in project_env_paths(phlo_dir) if path.is_file()]
    if env_file not in env_files:
        env_files.insert(0, env_file)
    cmd = [binary]
    if binary != "docker-compose":
        cmd.append("compose")
    cmd.extend(
        [
            "-p",
            project_name,
            "-f",
            str(compose_file),
            "--env-file",
            str(env_files[0]),
        ]
    )
    # All layers live under .phlo and resolve relative paths against the shared
    # base. Personal and generated host overrides remain ignored by Git.
    overrides = [override for override in project_compose_paths(phlo_dir)[1:] if override.is_file()]
    if overrides and _creates_containers.get():
        validate_development_compose_layers(phlo_dir)
    for override in overrides:
        cmd.extend(["-f", str(override)])
    # The local overrides file is appended last on purpose: compose resolves
    # conflicting keys in favor of the later --env-file.
    for extra_env in env_files[1:]:
        cmd.extend(["--env-file", str(extra_env)])
    for profile in profiles:
        cmd.extend(["--profile", profile])
    encrypted = encrypted_secrets_path(phlo_dir)
    if _creates_containers.get():
        # `phlo services init`, run by this process, can have made new ones since.
        forget_provider_values()
    try:
        rendered = _export_project_secrets(phlo_dir)
    except SecretsUnavailableError:
        if _creates_containers.get():
            raise
        _stand_in_for_required_values(phlo_dir)
        return cmd
    # Secrets held by a secret manager have no file to digest: digest the values.
    held = rendered.encode() if secrets_form(phlo_dir) == "provider" else b""
    _export_secrets_revision([*env_files, *([encrypted] if encrypted.is_file() else [])], held)
    return cmd


# Values this process exported for Compose, so a later call can replace them
# without overriding a variable the user set in the shell.
_exported_secrets: dict[str, str] = {}


def environment_of_the_shell() -> dict[str, str]:
    """This process's environment, without the project secrets it exported for Compose."""
    return {
        name: value
        for name, value in os.environ.items()
        if _exported_secrets.get(name) != value and name != PROJECT_SECRETS_VARIABLE
    }


_creates_containers: ContextVar[bool] = ContextVar("creates_containers", default=True)


@contextmanager
def without_creating_containers() -> Generator[None]:
    """Build a Compose command that only looks at, stops or enters containers.

    Such a command must also work while the secrets cannot be read, because the
    secret manager is down or this machine has no key: no container receives them.
    """
    token = _creates_containers.set(False)
    try:
        yield
    finally:
        _creates_containers.reset(token)


_REQUIRED_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?\?")


def required_variables(compose: str) -> set[str]:
    """The names that the text of a Compose file requires a value for."""
    return set(_REQUIRED_VARIABLE.findall(compose))


def _stand_in_for_required_values(phlo_dir: Path) -> None:
    """Fill what the Compose files require, which Compose checks for every command."""
    for path in project_compose_paths(phlo_dir):
        if not path.is_file():
            continue
        for name in required_variables(path.read_text(encoding="utf-8")):
            if name not in os.environ:
                os.environ[name] = _exported_secrets[name] = "unavailable"


def _export_project_secrets(phlo_dir: Path) -> str:
    """Give Compose the project's secrets without writing them to disk.

    Compose interpolates ``${NAME}`` from the process environment before any
    ``--env-file``, so decrypted secrets exported here behave as the secrets
    file did: above the other layers, below a variable set in the shell. The
    whole set is also exported as one dotenv-formatted variable, which Compose
    copies into services that run project code.
    """
    values = service_secrets(read_project_secrets(phlo_dir))
    # Plaintext secrets reach Compose through --env-file as before.
    exports = values if is_managed(secrets_form(phlo_dir)) else {}
    for name in list(_exported_secrets):
        if name not in exports:
            if os.environ.get(name) == _exported_secrets[name]:
                os.environ.pop(name, None)
            del _exported_secrets[name]
    for name, value in exports.items():
        current = os.environ.get(name)
        if current is not None and _exported_secrets.get(name) != current:
            continue  # set in the shell: it wins, as it did over the file
        os.environ[name] = value
        _exported_secrets[name] = value
    rendered = render_runtime_secrets(values)
    os.environ[PROJECT_SECRETS_VARIABLE] = rendered
    return rendered


def _export_secrets_revision(env_files: list[Path], held: bytes = b"") -> None:
    """Expose a digest of the project's environment files to Compose.

    Compose copies secret and config files into a container only when it
    creates the container, and a changed value alone does not recreate it.
    Services that receive files carry this digest in a label, so `phlo services
    start` recreates them after a credential changes. The digest reveals nothing
    about the values. The keys to the backups' bucket never reach a service, so
    they do not count.
    """
    digest = hashlib.sha256()
    for path in env_files:
        digest.update(path.name.encode())
        try:
            digest.update(
                b"".join(
                    line
                    for line in path.read_bytes().splitlines(keepends=True)
                    if not line.startswith(BACKUP_KEYS_PREFIX.encode())
                )
            )
        except OSError:
            continue
    if held:
        digest.update(b"secret-manager")
        digest.update(held)
    os.environ[SECRETS_REVISION_VARIABLE] = digest.hexdigest()[:16]


def _parse_docker_labels(labels: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in labels.split(","):
        if "=" in item:
            key, value = item.split("=", 1)
            parsed[key] = value
    return parsed


def _coerce_podman_name(value: object) -> str:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value or "")


def _format_podman_ports(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return str(value)

    formatted: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        port_info = cast("dict[str, object]", item)
        host_port = port_info.get("host_port")
        container_port = port_info.get("container_port")
        if host_port in (None, "") or container_port in (None, ""):
            continue
        host_ip = str(port_info.get("host_ip") or "0.0.0.0")
        protocol = str(port_info.get("protocol") or "tcp")
        formatted.append(f"{host_ip}:{host_port}->{container_port}/{protocol}")
    return ", ".join(formatted)


def _podman_service_label(labels: dict[str, str]) -> str:
    return labels.get("com.docker.compose.service") or labels.get("io.podman.compose.service") or ""


def _remaining_timeout(deadline: float) -> float | None:
    """Return a subprocess timeout that cannot outlive the readiness deadline."""
    remaining = deadline - _monotonic()
    return remaining if remaining > 0 else None


# The health of a container that could not be inspected in time. Not the same as a
# container without a health check, which is ready as soon as it runs.
_NOT_INSPECTED = "unknown"


def _inspect_container_states(
    binary: str, names: list[str], *, deadline: float
) -> dict[str, tuple[str, str | None, int | None]]:
    """Return normalized state, optional health, and exit code from inspection.

    Both Docker and Podman expose a compatible ``State`` object in their
    inspection JSON.  A failed inspection deliberately leaves health unknown:
    the caller will keep polling or report the observable state rather than
    treating the service as ready.
    """
    timeout = _remaining_timeout(deadline)
    if not names or timeout is None:
        return {}
    try:
        result = subprocess.run(
            [binary, "inspect", "--format", "{{json .State}}", *names],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0 or not result.stdout.strip():
        return {}
    states: dict[str, tuple[str, str | None, int | None]] = {}
    for name, line in zip(names, result.stdout.splitlines(), strict=False):
        try:
            state = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(state, dict):
            continue
        health_data = state.get("Health") or state.get("Healthcheck")
        health = health_data.get("Status") if isinstance(health_data, dict) else None
        raw_exit_code = state.get("ExitCode")
        exit_code = (
            raw_exit_code
            if isinstance(raw_exit_code, int) and not isinstance(raw_exit_code, bool)
            else None
        )
        states[name] = (
            str(state.get("Status") or ""),
            str(health) if health else None,
            exit_code,
        )
    return states


class DockerBackend:
    """Manage containers through the docker CLI and Docker Compose."""

    name = "docker"

    def compose_logging(self, max_size: str, max_files: int) -> dict[str, object]:
        """Rotate json-file logs, the driver ``docker logs`` and log shippers read."""
        from phlo.plugins.compose.limits import docker_logging

        return docker_logging(max_size, max_files)

    @staticmethod
    def _compose_binary() -> str | None:
        if shutil.which("docker") is not None:
            return "docker"
        if shutil.which("docker-compose") is not None:
            return "docker-compose"
        return None

    def compose_base_cmd(
        self,
        *,
        phlo_dir: Path,
        project_name: str,
        profiles: tuple[str, ...] = (),
    ) -> list[str]:
        """Return base compose tokens using the best available docker compose entrypoint."""
        binary = self._compose_binary() or self.name
        return _compose_base_cmd(
            binary=binary,
            phlo_dir=phlo_dir,
            project_name=project_name,
            profiles=profiles,
        )

    def check_available(self) -> tuple[bool, str | None]:
        """Report whether Docker and a Compose command are installed."""
        if shutil.which("docker") is None:
            return False, "Install Docker Desktop or ensure docker is on PATH."
        if self._compose_binary() is None:
            return False, "Install Docker Compose v2 or update Docker Desktop."
        return True, None

    def list_project_containers(self, project_name: str) -> list[ContainerInfo]:
        """List project containers by filtering docker ps on the compose project label.

        An unavailable daemon is not an empty project. Callers must be able to
        distinguish unknown status from a successful query with no containers.
        """
        result = subprocess.run(
            [
                "docker",
                "ps",
                "--filter",
                f"label=com.docker.compose.project={project_name}",
                "--format",
                "{{json .}}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise _runtime_unavailable("Docker", result.stderr or "")
        if not result.stdout.strip():
            return []

        containers: list[ContainerInfo] = []
        for line in result.stdout.strip().splitlines():
            info = json.loads(line)
            labels = _parse_docker_labels(info.get("Labels", ""))
            service = labels.get("com.docker.compose.service", "")
            if not service:
                continue
            containers.append(
                ContainerInfo(
                    service=service,
                    name=info.get("Names", ""),
                    state=info.get("State", ""),
                    labels=labels,
                    ports=info.get("Ports", ""),
                )
            )
        return containers

    def project_service_statuses(
        self, project_name: str, *, deadline: float
    ) -> list[ServiceStatus]:
        """Inspect every Docker Compose container, including stopped ones."""
        timeout = _remaining_timeout(deadline)
        if timeout is None:
            return []
        result = subprocess.run(
            [
                "docker",
                "ps",
                "--all",
                "--filter",
                f"label=com.docker.compose.project={project_name}",
                "--format",
                "{{json .}}",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []

        records: list[tuple[str, str, str]] = []
        for line in result.stdout.strip().splitlines():
            info = json.loads(line)
            labels = _parse_docker_labels(info.get("Labels", ""))
            service = labels.get("com.docker.compose.service", "")
            if not service:
                continue
            name = info.get("Names", "")
            if name:
                records.append((service, name, info.get("State", "")))
        inspected = _inspect_container_states(
            "docker", [record[1] for record in records], deadline=deadline
        )
        statuses: list[ServiceStatus] = []
        for service, name, listed_state in records:
            state, health, exit_code = inspected.get(name, (listed_state, _NOT_INSPECTED, None))
            statuses.append(
                ServiceStatus(
                    service=service,
                    state=state or listed_state,
                    health=health,
                    exit_code=exit_code,
                )
            )
        return statuses

    def container_exec_cmd(
        self,
        *,
        container_name: str,
        command: list[str],
        env: dict[str, str] | None = None,
        workdir: str | None = None,
        user: str | None = None,
        interactive: bool = False,
    ) -> list[str]:
        """Build docker exec argv, optionally setting user, environment, and workdir."""
        cmd = ["docker", "exec"]
        if interactive:
            cmd.append("-i")
        if user:
            cmd.extend(["--user", user])
        for key, value in (env or {}).items():
            cmd.extend(["-e", f"{key}={value}"])
        if workdir:
            cmd.extend(["-w", workdir])
        cmd.append(container_name)
        cmd.extend(command)
        return cmd

    def project_events(
        self, project_name: str, *, since: datetime, until: datetime
    ) -> list[ContainerEvent]:
        """Container starts, exits, kills and memory kills between two moments."""
        return read_events("docker", project_name, since=since, until=until)

    def project_container_details(self, project_name: str) -> list[ContainerDetail]:
        """The present state and limits of every project container."""
        return read_details("docker", project_name)

    def container_usage(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        """What each named running container uses of the machine now."""
        return read_usage("docker", containers)

    def usage_stream_command(self) -> list[str]:
        """Docker's kept-running ``docker stats``; it refreshes about once a second."""
        return stream_command("docker")

    def runtime_capacity(self) -> RuntimeCapacity | None:
        """The CPUs and memory this runtime's containers share."""
        return read_capacity("docker")

    def disk_use(self, project_name: str) -> DiskUse | None:
        """What this runtime keeps on disk."""
        return read_disk_use("docker", project_name, sizes_volumes=True)

    def container_output(
        self, container: str, *, since: datetime, until: datetime, limit: int
    ) -> list[ContainerLine]:
        """The last ``limit`` lines a container wrote between two moments."""
        return read_output("docker", container, since=since, until=until, limit=limit)

    def watch_events_command(self) -> list[str]:
        """Command that streams container events, one JSON object per line."""
        return watch_command("docker")


def _uses_docker_compose_provider(version: subprocess.CompletedProcess[str]) -> bool:
    """True when `podman compose` delegates to docker-compose rather than podman-compose."""
    output = f"{version.stdout or ''}\n{version.stderr or ''}"
    return "docker-compose" in output or "Docker Compose" in output


def _podman_api_socket_exists() -> bool:
    """True when the Podman API socket that docker-compose talks to is being served."""
    result = subprocess.run(
        ["podman", "info", "--format", "{{.Host.RemoteSocket.Exists}}"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


class PodmanBackend:
    """Manage containers through the podman CLI and its compose provider."""

    name = "podman"

    def compose_logging(self, max_size: str, max_files: int) -> dict[str, object]:
        """Cap k8s-file logs; Podman truncates at max-size and keeps no rotated files."""
        del max_files
        return {"driver": "k8s-file", "options": {"max-size": max_size}}

    def compose_base_cmd(
        self,
        *,
        phlo_dir: Path,
        project_name: str,
        profiles: tuple[str, ...] = (),
    ) -> list[str]:
        """Return base podman compose command tokens."""
        return _compose_base_cmd(
            binary=self.name,
            phlo_dir=phlo_dir,
            project_name=project_name,
            profiles=profiles,
        )

    def check_available(self) -> tuple[bool, str | None]:
        """Check that podman is installed, its machine runs, and compose works."""
        if shutil.which("podman") is None:
            return False, "Install Podman Desktop or ensure podman is on PATH."
        info = subprocess.run(
            ["podman", "info"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if info.returncode != 0:
            return False, "Start Podman with `podman machine start`, then retry."
        compose = subprocess.run(
            ["podman", "compose", "version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if compose.returncode != 0:
            return False, "Install or configure a Podman compose provider."
        if _uses_docker_compose_provider(compose) and not _podman_api_socket_exists():
            # `podman compose` hands docker-compose the Podman API socket. On
            # Linux nothing serves it until the user enables the socket unit, and
            # docker-compose then fails with an opaque Docker API error.
            return False, (
                "docker-compose is Podman's compose provider and needs the Podman API "
                "socket. Start it with `systemctl --user enable --now podman.socket` "
                "(or `podman machine start` on macOS and Windows), then retry."
            )
        return True, None

    def list_project_containers(self, project_name: str) -> list[ContainerInfo]:
        """List project containers under either compose label scheme, deduplicating by name."""
        # Containers may carry either docker-compose or podman-compose project
        # labels, so both filters run and deduplicate by container name.
        containers_by_name: dict[str, ContainerInfo] = {}
        for label in (
            "com.docker.compose.project",
            "io.podman.compose.project",
        ):
            result = subprocess.run(
                [
                    "podman",
                    "ps",
                    "--filter",
                    f"label={label}={project_name}",
                    "--format",
                    "json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                raise _runtime_unavailable("Podman", result.stderr or "")
            if not result.stdout.strip():
                continue

            payload = json.loads(result.stdout)

            for info in payload:
                container = self._container_info_from_ps(info)
                if container is None:
                    continue
                containers_by_name[container.name] = container
        return list(containers_by_name.values())

    def project_service_statuses(
        self, project_name: str, *, deadline: float
    ) -> list[ServiceStatus]:
        """Inspect every Podman Compose container, including stopped ones."""
        statuses_by_name: dict[str, ServiceStatus] = {}
        for label in ("com.docker.compose.project", "io.podman.compose.project"):
            timeout = _remaining_timeout(deadline)
            if timeout is None:
                return list(statuses_by_name.values())
            result = subprocess.run(
                [
                    "podman",
                    "ps",
                    "--all",
                    "--filter",
                    f"label={label}={project_name}",
                    "--format",
                    "json",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
            )
            if result.returncode != 0 or not result.stdout.strip():
                continue
            try:
                payload = json.loads(result.stdout)
            except json.JSONDecodeError:
                continue
            records: list[tuple[str, str, str]] = []
            for info in payload:
                labels = {
                    str(key): str(value) for key, value in (info.get("Labels", {}) or {}).items()
                }
                service = _podman_service_label(labels)
                name = _coerce_podman_name(info.get("Names"))
                if not service or not name:
                    continue
                records.append((service, name, str(info.get("State", ""))))
            inspected = _inspect_container_states(
                "podman", [record[1] for record in records], deadline=deadline
            )
            for service, name, listed_state in records:
                state, health, exit_code = inspected.get(name, (listed_state, _NOT_INSPECTED, None))
                statuses_by_name[name] = ServiceStatus(
                    service=service,
                    state=state or listed_state,
                    health=health,
                    exit_code=exit_code,
                )
        return list(statuses_by_name.values())

    def _container_info_from_ps(self, info: dict) -> ContainerInfo | None:
        raw_labels = info.get("Labels", {}) or {}
        labels = {str(key): str(value) for key, value in raw_labels.items()}
        service = _podman_service_label(labels)
        if not service:
            return None
        return ContainerInfo(
            service=service,
            name=_coerce_podman_name(info.get("Names")),
            state=str(info.get("State", "")),
            labels=labels,
            ports=_format_podman_ports(info.get("Ports")),
        )

    def container_exec_cmd(
        self,
        *,
        container_name: str,
        command: list[str],
        env: dict[str, str] | None = None,
        workdir: str | None = None,
        user: str | None = None,
        interactive: bool = False,
    ) -> list[str]:
        """Build podman exec argv, optionally setting user, environment, and workdir."""
        cmd = ["podman", "exec"]
        if interactive:
            cmd.append("-i")
        if user:
            cmd.extend(["--user", user])
        for key, value in (env or {}).items():
            cmd.extend(["-e", f"{key}={value}"])
        if workdir:
            cmd.extend(["-w", workdir])
        cmd.append(container_name)
        cmd.extend(command)
        return cmd

    def project_events(
        self, project_name: str, *, since: datetime, until: datetime
    ) -> list[ContainerEvent]:
        """Container starts, exits, kills and memory kills between two moments."""
        return read_events("podman", project_name, since=since, until=until)

    def project_container_details(self, project_name: str) -> list[ContainerDetail]:
        """The present state and limits of every project container."""
        return read_details("podman", project_name)

    def container_usage(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        """What each named running container uses of the machine now."""
        return read_usage("podman", containers)

    def usage_stream_command(self) -> list[str]:
        """Podman's kept-running ``podman stats``, refreshed every second."""
        return stream_command("podman", "--interval", "1")

    def runtime_capacity(self) -> RuntimeCapacity | None:
        """The CPUs and memory this runtime's containers share."""
        return read_capacity("podman")

    def disk_use(self, project_name: str) -> DiskUse | None:
        """What this runtime keeps on disk; Podman does not size single volumes."""
        return read_disk_use("podman", project_name, sizes_volumes=False)

    def container_output(
        self, container: str, *, since: datetime, until: datetime, limit: int
    ) -> list[ContainerLine]:
        """The last ``limit`` lines a container wrote between two moments."""
        return read_output("podman", container, since=since, until=until, limit=limit)

    def watch_events_command(self) -> list[str]:
        """Command that streams container events, one JSON object per line."""
        return watch_command("podman")


def select_container_backend(
    *,
    cli_backend: str | None,
    config_backend: str | None,
) -> ContainerBackend:
    """Resolve the backend from CLI flag, PHLO_CONTAINER_BACKEND, config, or auto-detection.

    Raises ValueError when the resolved backend is unsupported.
    """
    selected = (
        cli_backend or get_process_settings().phlo_container_backend or config_backend or "docker"
    ).strip()
    if selected == "auto":
        selected = "docker" if shutil.which("docker") else "podman"
    if selected == "docker":
        return DockerBackend()
    if selected == "podman":
        return PodmanBackend()
    if selected == "none":
        raise ContainerRuntimeUnavailable(
            "This project runs without containers (infrastructure.container_backend is none in "
            "phlo.yaml), and this needs one. Set it to docker, podman or auto to use containers."
        )
    raise ValueError(f"Unsupported container backend: {selected}")


def select_project_container_backend(*, cli_backend: str | None = None) -> ContainerBackend:
    """Select backend using CLI override, environment, then phlo.yaml infrastructure config.

    A project whose own services run without containers can still have a tool in one. It has a
    Compose file once it does, and then takes whichever engine this machine has.
    """
    config_backend = None
    try:
        from phlo.config.project import load_infrastructure_config

        config_backend = load_infrastructure_config(Path.cwd()).container_backend
    except Exception:
        config_backend = None
    if config_backend == "none" and (Path.cwd() / ".phlo" / "docker-compose.yml").is_file():
        config_backend = "auto"
    return select_container_backend(cli_backend=cli_backend, config_backend=config_backend)


_ROOTLESS_PROBES = {
    "docker": ["docker", "info", "--format", "{{json .SecurityOptions}}"],
    "podman": ["podman", "info", "--format", "{{.Host.Security.Rootless}}"],
}


def wait_for_healthy_services(
    backend: ContainerBackend, project_name: str, services: Sequence[str], timeout: float
) -> list[str]:
    """Wait until ``services`` run and are healthy; return those that are not in time.

    A service without a health check counts once it runs, a setup job once it
    exited successfully.
    """
    deadline = _monotonic() + timeout
    said: set[str] = set()
    while True:
        statuses = backend.project_service_statuses(project_name, deadline=_monotonic() + 30)
        finished = {
            status.service
            for status in statuses
            if status.state == "exited" and status.exit_code == 0
        }
        ready = finished | {
            status.service
            for status in statuses
            if status.state == "running" and status.health in (None, "", "healthy")
        }
        pending = set(services) - ready
        for name in sorted(set(services) & ready - said):
            steps.service(name, "finished" if name in finished else "ready")
        said |= ready
        if not pending or _monotonic() >= deadline:
            return sorted(pending)
        time.sleep(3)


@cache
def container_host_identity(backend_name: str) -> tuple[int, int]:
    """Return the in-container user and group that own host project files.

    Rootless Docker and Podman map the invoking host user to container root, so
    inside the container the host's own UID is an unrelated subordinate user
    that cannot read owner-only project files. Rootful engines keep the host
    UID. When the engine cannot be queried, this warns and keeps the host UID.
    """
    command = _ROOTLESS_PROBES[backend_name]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        completed = None
    if completed is None or completed.returncode != 0:
        _warn(
            f"Could not tell whether {backend_name} runs rootless; "
            "containers that read project files will use the host UID."
        )
        return os.getuid(), os.getgid()
    output = completed.stdout
    rootless = "name=rootless" in output if backend_name == "docker" else output.strip() == "true"
    return (0, 0) if rootless else (os.getuid(), os.getgid())


def project_compose_logging(*, cli_backend: str | None = None):
    """Return the project's container backend renderer for Compose log rotation."""
    return select_project_container_backend(cli_backend=cli_backend).compose_logging


def project_container_host_identity(*, cli_backend: str | None = None) -> tuple[int, int] | None:
    """Return the host identity for the project's container backend, or None off Linux."""
    if platform.system() != "Linux":
        return None
    return container_host_identity(select_project_container_backend(cli_backend=cli_backend).name)
