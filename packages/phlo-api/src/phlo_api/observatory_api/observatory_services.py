"""Service read models for Observatory.

Builds service status from registry metadata plus live Docker state: the
Docker CLI is tried first, then the daemon socket over HTTP. When several
containers map to one service the highest-ranked status wins, so a healthy
replica outranks but never hides an unhealthy one. Registry loading stays
quiet: no remote fetches or logging hooks on these paths.
"""

from __future__ import annotations

import http.client
import importlib.metadata
import importlib.resources
import json
import os
import re
import shutil
import socket
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from phlo.config.env import load_project_env
from phlo.infrastructure.config import get_project_name_from_config
from phlo.infrastructure.container_activity import ended_on_request
from phlo.plugins.registry_models import RegistryPayloadError, RegistryServiceEntry, parse_registry
from phlo.yaml_reader import load_yaml

from phlo_api.observatory_api.observatory_metadata import safe_metadata
from phlo_api.observatory_api.observatory_models import (
    HealthState,
    ObservatoryExternalLink,
    ObservatoryHealth,
    ObservatoryService,
    ServiceStatus,
)
from phlo_api.observatory_api.service_payloads import (
    DockerInspectContainer,
    DockerPayloadError,
    DockerPsContainer,
    parse_docker_payload,
    ps_container,
)
from phlo_api.settings import get_process_settings

DOCKER_SOCKET = "/var/run/docker.sock"
DOCKER_PS_TIMEOUT_SECONDS = 10
DOCKER_SOCKET_TIMEOUT_SECONDS = 2
DOCKER_CLI_CANDIDATES = (
    "docker",
    "/opt/homebrew/bin/docker",
    "/usr/local/bin/docker",
)
# When several containers map to one service, the highest-ranked status wins,
# so a healthy replica outranks a stopped one but never hides an unhealthy one.
DOCKER_SERVICE_STATUS_RANK: dict[ServiceStatus, int] = {
    "running": 3,
    "unhealthy": 4,
    "starting": 2,
    "stopped": 1,
    "unknown": 0,
}
ENV_REFERENCE_RE = re.compile(r"^\$\{(?P<name>[^}:]+)(?::-(?P<default>[^}]+))?\}$")
_DOCKER_CLI_DISABLED = False


def get_registry_data() -> dict[str, Any]:
    """Return local registry data without remote fetches or plugin logging hooks."""
    try:
        return _load_registry_data_quiet()
    except json.JSONDecodeError as exc:
        raise RegistryPayloadError("Local service registry must contain JSON.") from exc


def _registry_package_entries() -> dict[str, RegistryServiceEntry]:
    """Return trusted registry entries keyed by package and friendly aliases."""
    registry = parse_registry(get_registry_data())
    entries: dict[str, RegistryServiceEntry] = {}
    for name, entry in registry.plugins.items():
        for key in {name, entry.package, entry.package.removeprefix("phlo-")}:
            if key:
                entries[key] = entry
    return entries


def _load_registry_data_quiet() -> dict[str, Any]:
    """Load registry data without invoking logging hooks or remote fetches."""
    try:
        registry_path = importlib.resources.files("phlo.plugins").joinpath("registry_data.json")
        return json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, ModuleNotFoundError):
        pass

    current = Path(__file__).resolve()
    for parent in current.parents:
        candidate = parent / "registry" / "plugins.json"
        if candidate.exists():
            return json.loads(candidate.read_text(encoding="utf-8"))
    return {}


def _registry_service_entries(
    entries: Mapping[str, RegistryServiceEntry],
) -> dict[str, RegistryServiceEntry]:
    """Return registry entries that should appear before stack discovery."""
    services: dict[str, RegistryServiceEntry] = {}
    for entry in entries.values():
        if entry.type != "service":
            continue
        name = entry.name
        if name:
            services[name] = entry
    return services


def _registry_entry_for_service(
    service_name: str,
    entries: Mapping[str, RegistryServiceEntry],
) -> RegistryServiceEntry | None:
    candidates = [service_name]
    parts = service_name.split("-")
    candidates.extend("-".join(parts[:index]) for index in range(len(parts) - 1, 0, -1))
    candidates.extend(f"phlo-{candidate}" for candidate in list(candidates))

    for candidate in candidates:
        entry = entries.get(candidate)
        if entry is not None:
            return entry
    return None


def _package_installed(package: str) -> bool:
    try:
        importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


def _registry_metadata(
    service_name: str,
    entries: Mapping[str, RegistryServiceEntry],
) -> dict[str, Any]:
    entry = _registry_entry_for_service(service_name, entries)
    if entry is None:
        return {}

    package = entry.package
    installed = _package_installed(package) if package else False
    return {
        "registry_name": entry.name or service_name,
        "package": package,
        "package_version": entry.version,
        "package_installed": installed,
        "installable": not installed,
        "verified": entry.verified,
        "description": entry.description,
        "tags": entry.tags,
    }


def _available_registry_service(
    service_name: str,
    entry: RegistryServiceEntry,
) -> ObservatoryService:
    package = entry.package
    description = entry.description
    tags = entry.tags
    return ObservatoryService(
        id=service_name,
        name=service_name,
        kind=entry.type,
        status="unknown",
        health=ObservatoryHealth(
            state="unknown",
            message="Package is available to install.",
        ),
        definition_state="available",
        runtime_state="unknown",
        in_stack=False,
        backend="registry",
        metadata=safe_metadata(
            {
                "source": "registry",
                "registry_name": service_name,
                "package": package,
                "package_version": entry.version,
                "package_installed": False,
                "installable": True,
                "verified": entry.verified,
                "description": description,
                "tags": tags,
            }
        ),
    )


def coerce_str(value: Any, default: str = "") -> str:
    """Coerce a value to a string, returning the default when it is None."""
    if value is None:
        return default
    return str(value)


def fallback_services() -> list[ObservatoryService]:
    """Return deterministic service data without package-specific imports."""
    return [
        ObservatoryService(
            id="phlo-api",
            name="phlo-api",
            kind="api",
            status="unknown",
            health=ObservatoryHealth(state="unknown", message="Runtime status unavailable"),
            definition_state="configured",
            runtime_state="unknown",
            in_stack=True,
            backend="native",
            impacts=["observatory"],
            metadata={"source": "fallback", "core": True},
        ),
        ObservatoryService(
            id="observatory",
            name="observatory",
            kind="ui",
            status="unknown",
            health=ObservatoryHealth(state="unknown", message="Runtime status unavailable"),
            definition_state="configured",
            runtime_state="unknown",
            in_stack=True,
            backend="native",
            depends_on=["phlo-api"],
            metadata={"source": "fallback", "core": True},
        ),
    ]


def docker_status_from_container(
    container: DockerPsContainer | Mapping[str, Any],
) -> tuple[ServiceStatus, ObservatoryHealth]:
    """Map a Docker container payload to a service status and health summary."""
    container = ps_container(container)
    state = container.state.lower()
    status_text = container.status
    status_lower = status_text.lower()

    if state == "running" and "(unhealthy)" in status_lower:
        return "unhealthy", ObservatoryHealth(state="error", message=status_text)
    if state == "running" and "starting" in status_lower:
        return "starting", ObservatoryHealth(state="warning", message=status_text)
    if state == "running":
        health: HealthState = "ok" if "(healthy)" in status_lower else "unknown"
        return "running", ObservatoryHealth(state=health, message=status_text or None)
    if state in {"created", "restarting"}:
        return "starting", ObservatoryHealth(state="warning", message=status_text or state)
    if state == "exited" and "exited (0)" in status_lower:
        return "stopped", ObservatoryHealth(state="ok", message=status_text or "Completed")
    if state in {"exited", "dead", "removing"}:
        return "stopped", ObservatoryHealth(state="warning", message=status_text or state)
    return "unknown", ObservatoryHealth(state="unknown", message=status_text or None)


def docker_inspect_containers(ids: Iterable[str]) -> dict[str, DockerInspectContainer]:
    """Inspect containers together; one that is gone or cannot be asked about is left out."""
    wanted = [container_id for container_id in dict.fromkeys(ids) if container_id]
    if not wanted:
        return {}
    socket_path = docker_context_socket()
    if socket_path is not None:
        found = docker_socket_inspect(socket_path, wanted)
        if found is not None:
            return found
    return _docker_cli_inspect(wanted)


def _docker_cli_inspect(wanted: Sequence[str]) -> dict[str, DockerInspectContainer]:
    """Ask with one ``docker inspect``, as each start of the program takes tens of milliseconds."""
    docker_cli = docker_cli_path()
    if docker_cli is None:
        return {}
    try:
        result = subprocess.run(
            [docker_cli, "inspect", "--type", "container", *wanted],
            capture_output=True,
            text=True,
            check=False,
            timeout=DOCKER_PS_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    # It ends with 1 when one of them is gone, and still prints the others.
    if result.returncode != 0 and not result.stdout.strip():
        return {}
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise DockerPayloadError("Docker inspect returned invalid JSON") from exc
    if not isinstance(payload, list) or len(payload) > len(wanted):
        raise DockerPayloadError("Docker inspect must return one entry for each container")
    if len(payload) < len(wanted):
        if result.returncode == 0:
            raise DockerPayloadError("Docker inspect must return one entry for each container")
        wanted = [found for found in wanted if any(_has_id(item, found) for item in payload)]
    # Docker answers in the order it was asked.
    return {
        container_id: parse_docker_payload(DockerInspectContainer, item)
        for container_id, item in zip(wanted, payload, strict=False)
    }


def _has_id(item: object, container_id: str) -> bool:
    return isinstance(item, Mapping) and str(item.get("Id") or "").startswith(container_id)


def docker_runtime_metadata_by_id(
    containers: Iterable[DockerPsContainer | Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Restarts, exits and health checks of each container, which are inspected in one go."""
    found = docker_inspect_containers(ps_container(container).id for container in containers)
    return {container_id: _runtime_metadata(inspected) for container_id, inspected in found.items()}


def _runtime_metadata(inspected: DockerInspectContainer) -> dict[str, Any]:
    state = inspected.state
    health = state.health
    recent_health_exits = [entry.exit_code for entry in health.log if entry.exit_code != 0]
    metadata = {
        "restart_count": inspected.restart_count,
        "started_at": state.started_at,
        "finished_at": state.finished_at,
        "exit_code": state.exit_code,
        "oom_killed": state.oom_killed,
        "health_status": health.status,
        "ended_on_request": ended_on_request(
            state.status, inspected.host_config.restart_policy.name, state.error
        ),
        "recent_health_exit_codes": recent_health_exits,
    }
    return safe_metadata(
        {key: value for key, value in metadata.items() if value is not None and value != ""}
    )


def health_with_runtime_evidence(
    health: ObservatoryHealth,
    metadata: Mapping[str, Any],
) -> ObservatoryHealth:
    """Downgrade container health to warning on recent kills (exit 137) or restarts."""
    restart_count = metadata.get("restart_count")
    recent_exits = metadata.get("recent_health_exit_codes")
    exit_code = metadata.get("exit_code")
    # Exit code 137 means the container was SIGKILLed -- typically OOM-killed
    # by the kernel or Docker -- even when the container has since restarted
    # and reports healthy.
    has_recent_137 = exit_code == 137 or (isinstance(recent_exits, list) and 137 in recent_exits)
    has_restarts = isinstance(restart_count, int) and restart_count > 0
    if health.state == "error":
        return health
    if has_recent_137:
        return ObservatoryHealth(
            state="warning",
            message=f"{health.message or 'Running'}; recent container kill detected.",
        )
    if has_restarts and health.state == "ok":
        return ObservatoryHealth(
            state="warning",
            message=f"{health.message or 'Running'}; restarted {restart_count} times.",
        )
    return health


# Told from a job that did all it is for, which also ends well.
STOPPED_BY_SOMEONE = ObservatoryHealth(state="ok", message="stopped")


def scoped_service_observations(
    compose_project: str, containers: Sequence[DockerPsContainer | Mapping[str, Any]]
) -> dict[str, tuple[ServiceStatus, ObservatoryHealth]]:
    """Observe only the explicitly bound project, keeping failed replicas visible."""
    observations: dict[str, tuple[ServiceStatus, ObservatoryHealth]] = {}
    ours = _of_project(containers, compose_project)
    runtime = docker_runtime_metadata_by_id(ours)
    for container in ours:
        name = container.labels.get("com.docker.compose.service")
        if not name:
            continue
        status, health = docker_status_from_container(container)
        metadata = runtime.get(container.id, {})
        health = health_with_runtime_evidence(health, metadata)
        if status == "stopped" and metadata.get("ended_on_request"):
            health = STOPPED_BY_SOMEONE
        elif status == "stopped" and (
            metadata.get("oom_killed") is True
            or metadata.get("exit_code") not in {None, 0}
            or health.state == "warning"
        ):
            health = ObservatoryHealth(state="error", message=health.message)
        current = observations.get(name)
        rank = {"unknown": 0, "ok": 1, "warning": 2, "error": 3}
        if current is None or rank[health.state] > rank[current[1].state]:
            observations[name] = (status, health)
    return observations


def _of_project(
    containers: Iterable[DockerPsContainer | Mapping[str, Any]], compose_project: str
) -> list[DockerPsContainer]:
    return [
        container
        for container in map(ps_container, containers)
        if container.labels.get("com.docker.compose.project") == compose_project
    ]


def container_labels(container: DockerPsContainer | Mapping[str, Any]) -> dict[str, str]:
    """Return validated labels, adapting legacy callers at this boundary."""
    return ps_container(container).labels


class UnixSocketHTTPConnection(http.client.HTTPConnection):
    """HTTP connection tunneled over a Unix domain socket."""

    def __init__(self, socket_path: str):
        super().__init__("localhost", timeout=DOCKER_SOCKET_TIMEOUT_SECONDS)
        self.socket_path = socket_path

    def connect(self) -> None:
        """Connect over the Unix socket instead of TCP."""
        # Kept before it connects, so that close() also closes one that nobody answered.
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(DOCKER_SOCKET_TIMEOUT_SECONDS)
        self.sock.connect(self.socket_path)


def docker_socket_candidates() -> list[str]:
    """Return Docker socket paths that exist on common local runtimes."""
    candidates: list[str] = []
    docker_host = os.environ.get("DOCKER_HOST", "")
    if docker_host.startswith("unix://"):
        candidates.append(docker_host.removeprefix("unix://"))
    home = Path.home()
    candidates.extend(
        [
            DOCKER_SOCKET,
            str(home / ".docker" / "run" / "docker.sock"),
            str(home / ".colima" / "default" / "docker.sock"),
            str(home / ".colima" / "docker.sock"),
        ]
    )
    seen: set[str] = set()
    existing: list[str] = []
    for item in candidates:
        if not item or item in seen:
            continue
        seen.add(item)
        if Path(item).exists():
            existing.append(item)
    return existing


def docker_socket_json(path: str, socket_path: str = DOCKER_SOCKET) -> Any:
    """GET a Docker Engine API path over a Unix socket, returning None on any failure."""
    connection = UnixSocketHTTPConnection(socket_path)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status >= 400:
            return None
        body = response.read().decode()
        return json.loads(body) if body else None
    except json.JSONDecodeError as exc:
        raise DockerPayloadError("Docker Engine returned invalid JSON") from exc
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def docker_context_socket() -> str | None:
    """The Unix socket that the Docker CLI itself would use here, or None when it uses another way.

    Asking the engine directly takes a few milliseconds. Starting the CLI takes many times
    that, which every page of Observatory would wait for.
    """
    docker_cli = docker_cli_path()
    if docker_cli is None:
        return None
    folder = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker")
    try:
        host = _docker_context_host(
            docker_cli,
            os.environ.get("DOCKER_HOST"),
            os.environ.get("DOCKER_CONTEXT"),
            _docker_config_state(folder),
        )
    except _NoDockerContextError:
        return None
    if not host.startswith("unix://"):
        return None
    socket_path = host.removeprefix("unix://")
    return socket_path if Path(socket_path).exists() else None


class _NoDockerContextError(Exception):
    """The CLI did not say which engine it uses, so the next caller asks again."""


def _docker_config_state(folder: Path) -> tuple[tuple[str, int], ...]:
    """The files that name the context and its engine, and when each last changed."""
    state = []
    for file in (folder / "config.json", *sorted(folder.glob("contexts/meta/*/meta.json"))):
        try:
            state.append((str(file), file.stat().st_mtime_ns))
        except OSError:
            state.append((str(file), 0))
    return tuple(state)


@lru_cache(maxsize=8)
def _docker_context_host(
    docker_cli: str,
    host: str | None,
    context: str | None,
    config_state: tuple[tuple[str, int], ...],
) -> str:
    """Ask the CLI once for as long as nothing that it goes by changes."""
    del context, config_state
    if host:  # The CLI goes by it before any context, DOCKER_CONTEXT included.
        return host
    try:
        result = subprocess.run(
            [docker_cli, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=DOCKER_PS_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return ""  # Kept: waiting for it again would hold up every page.
    except OSError as exc:
        raise _NoDockerContextError from exc
    if result.returncode != 0 or not result.stdout.strip():
        raise _NoDockerContextError
    return result.stdout.strip()


def docker_socket_inspect(
    socket_path: str, wanted: Iterable[str]
) -> dict[str, DockerInspectContainer] | None:
    """Inspect over one connection; None when the engine does not answer there."""
    found: dict[str, DockerInspectContainer] = {}
    connection = UnixSocketHTTPConnection(socket_path)
    try:
        for container_id in wanted:
            connection.request("GET", f"/containers/{quote(container_id, safe='')}/json")
            response = connection.getresponse()
            body = response.read()
            if response.status == 404:
                continue
            if response.status >= 400:
                return None
            found[container_id] = parse_docker_payload(DockerInspectContainer, json.loads(body))
    except json.JSONDecodeError as exc:
        raise DockerPayloadError("Docker Engine returned invalid JSON") from exc
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()
    return found


def normalize_docker_api_container(container: object) -> DockerPsContainer:
    """Normalize a Docker Engine API container payload to the CLI ps field names."""
    return parse_docker_payload(DockerPsContainer, container)


def parse_docker_ps_output(output: str) -> list[DockerPsContainer]:
    """Parse CLI records once; malformed records must not disappear from evidence."""
    containers: list[DockerPsContainer] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DockerPayloadError("Docker ps returned invalid JSON") from exc
        containers.append(parse_docker_payload(DockerPsContainer, parsed))
    return containers


def docker_cli_path() -> str | None:
    """Return the path to a usable Docker CLI binary, or None when absent."""
    for candidate in DOCKER_CLI_CANDIDATES:
        if candidate == "docker":
            resolved = shutil.which(candidate)
            if resolved:
                return resolved
            continue
        if Path(candidate).exists():
            return candidate
    return None


def docker_ps_containers(*filters: str) -> list[DockerPsContainer] | None:
    """List containers via docker ps, returning None when the CLI is unusable or times out."""
    global _DOCKER_CLI_DISABLED
    # One CLI timeout marks the CLI path dead for the lifetime of the process;
    # later calls go straight to the Unix-socket fallback instead of paying the
    # timeout on every request.
    if _DOCKER_CLI_DISABLED:
        return None
    docker_cli = docker_cli_path()
    if docker_cli is None:
        return None
    command = [docker_cli, "ps", "-a"]
    for filter_value in filters:
        command.extend(["--filter", filter_value])
    command.extend(["--format", "{{json .}}"])
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=DOCKER_PS_TIMEOUT_SECONDS,
        )
    except OSError:
        return None
    except subprocess.TimeoutExpired:
        _DOCKER_CLI_DISABLED = True
        return None

    if result.returncode != 0:
        return None
    return parse_docker_ps_output(result.stdout)


def load_docker_containers(compose_project: str | None = None) -> list[DockerPsContainer]:
    """Load all containers, from the engine that the Docker CLI would ask if there is one.

    With ``compose_project`` only that project's: the engine needs time for each one it lists.
    """
    label = f"com.docker.compose.project={compose_project}" if compose_project else None
    path = "/containers/json?all=1"
    if label:
        path += f"&filters={quote(json.dumps({'label': [label]}))}"
    socket_path = docker_context_socket()
    if socket_path is not None:
        payload = docker_socket_json(path, socket_path=socket_path)
        if isinstance(payload, list):
            return [normalize_docker_api_container(container) for container in payload]

    containers = docker_ps_containers(*([f"label={label}"] if label else []))
    if containers is not None:
        return containers

    for socket_path in docker_socket_candidates():
        payload = docker_socket_json(path, socket_path=socket_path)
        if payload is not None:
            if not isinstance(payload, list):
                raise DockerPayloadError("Docker container list must be an array")
            return [normalize_docker_api_container(container) for container in payload]
    return []


def load_project_docker_containers(project_root: Path | None) -> list[DockerPsContainer]:
    """Load containers belonging to the project's compose project, empty when unknown."""
    compose_project = project_compose_name(project_root)
    if compose_project:
        return load_docker_containers(compose_project)
    return []


def project_compose_name(project_root: Path | None) -> str | None:
    """Resolve the compose project name for a Phlo project root."""
    configured = get_process_settings().phlo_compose_project or os.environ.get(
        "COMPOSE_PROJECT_NAME"
    )
    if configured:
        return configured
    if project_root is None:
        return None

    compose_file = project_root / ".phlo" / "docker-compose.yml"
    if not compose_file.exists():
        return None

    name = get_project_name_from_config(project_root)
    if name and name.strip():
        return name.strip()

    return project_root.name


def configured_compose_services(project_root: Path) -> set[str]:
    """Return service names declared in the generated project compose file."""
    compose_file = project_root / ".phlo" / "docker-compose.yml"
    if not compose_file.exists():
        return set()
    try:
        payload = load_yaml(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return set()
    if not isinstance(payload, Mapping):
        return set()
    services = payload.get("services")
    if not isinstance(services, Mapping):
        return set()
    return {str(name) for name in services}


def current_compose_project(
    containers: Sequence[DockerPsContainer | Mapping[str, Any]],
    project_root: Path | None = None,
) -> str | None:
    """Resolve the active compose project name from env, project config, or running containers."""
    configured = get_process_settings().phlo_compose_project or os.environ.get(
        "COMPOSE_PROJECT_NAME"
    )
    if configured:
        return configured
    if project_root is not None:
        project_name = project_compose_name(project_root)
        if project_name:
            return project_name

    hostname = os.environ.get("HOSTNAME", "")
    if not hostname:
        return None
    # Inside a container, HOSTNAME is that container's id; matching it against
    # the container list identifies which compose project this process runs in.

    for container in containers:
        container_id = ps_container(container).id
        if container_id and container_id.startswith(hostname):
            labels = container_labels(container)
            project = labels.get("com.docker.compose.project")
            if project:
                return project

    inspected = docker_socket_json(f"/containers/{hostname}/json")
    if inspected is not None:
        container = parse_docker_payload(DockerInspectContainer, inspected)
        return container.config.labels.get("com.docker.compose.project")
    return None


def compose_service_name(container: DockerPsContainer | Mapping[str, Any]) -> str | None:
    """Derive the compose service name from container labels or Docker's default naming."""
    labels = container_labels(container)
    service_name = labels.get("com.docker.compose.service")
    if service_name:
        return service_name
    name = ps_container(container).name
    # Containers without compose labels still follow Docker's default
    # <project>-<service>-<ordinal> naming; peel off the suffix parts.
    if name.endswith("-1") and "-" in name:
        return name.rsplit("-", 2)[-2]
    return None


def service_name_from_container(name: str, service_ids: set[str]) -> str | None:
    """Match a container name to a known service id, preferring the longest id."""
    ordered_service_ids = list(service_ids)
    ordered_service_ids.sort(key=lambda value: len(value), reverse=True)
    for service_id in ordered_service_ids:
        if name == service_id or name.endswith(f"-{service_id}-1"):
            return service_id
    return None


def load_docker_service_statuses(
    service_ids: set[str],
    containers: Sequence[DockerPsContainer | Mapping[str, Any]] | None = None,
    project_root: Path | None = None,
) -> dict[str, tuple[ServiceStatus, ObservatoryHealth]]:
    """Map known service ids to status and health from the project's containers."""
    if not service_ids:
        return {}

    statuses: dict[str, tuple[ServiceStatus, ObservatoryHealth]] = {}
    containers = (
        containers if containers is not None else load_project_docker_containers(project_root)
    )
    compose_project = current_compose_project(containers, project_root)
    if not compose_project:
        return statuses

    ours = _of_project(containers, compose_project)
    runtime = docker_runtime_metadata_by_id(ours)
    for container in ours:
        name = container.name
        service_id = compose_service_name(container) or service_name_from_container(
            name, service_ids
        )
        if service_id not in service_ids:
            service_id = service_name_from_container(name, service_ids)
        if service_id is None:
            continue
        status, health = docker_status_from_container(container)
        runtime_metadata = runtime.get(container.id, {})
        health = health_with_runtime_evidence(health, runtime_metadata)
        current = statuses.get(service_id)
        if (
            current is None
            or DOCKER_SERVICE_STATUS_RANK[status] > DOCKER_SERVICE_STATUS_RANK[current[0]]
        ):
            statuses[service_id] = (status, health)
    return statuses


def load_docker_service_metadata(
    service_ids: set[str],
    containers: Sequence[DockerPsContainer | Mapping[str, Any]] | None = None,
    project_root: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Map known service ids to runtime metadata from the project's containers."""
    if not service_ids:
        return {}

    metadata_by_service: dict[str, dict[str, Any]] = {}
    containers = (
        containers if containers is not None else load_project_docker_containers(project_root)
    )
    compose_project = current_compose_project(containers, project_root)
    if not compose_project:
        return metadata_by_service

    ours = _of_project(containers, compose_project)
    runtime = docker_runtime_metadata_by_id(ours)
    for container in ours:
        name = container.name
        service_id = compose_service_name(container) or service_name_from_container(
            name, service_ids
        )
        if service_id not in service_ids:
            service_id = service_name_from_container(name, service_ids)
        if service_id is None:
            continue
        metadata_by_service[service_id] = runtime.get(container.id, {})
    return metadata_by_service


def runtime_services_from_containers(
    containers: Sequence[DockerPsContainer | Mapping[str, Any]],
    known_ids: set[str],
    project_root: Path | None = None,
) -> list[ObservatoryService]:
    """Build service entries for running containers that are not in the known set."""
    compose_project = current_compose_project(containers, project_root)
    if not compose_project:
        return []

    services: list[ObservatoryService] = []
    ours = [
        container
        for container in _of_project(containers, compose_project)
        if compose_service_name(container) not in known_ids
    ]
    runtime = docker_runtime_metadata_by_id(ours)
    for container in ours:
        labels = container.labels
        service_id = compose_service_name(container)
        if not service_id or service_id in known_ids:
            continue
        status, health = docker_status_from_container(container)
        runtime_metadata = runtime.get(container.id, {})
        health = health_with_runtime_evidence(health, runtime_metadata)
        services.append(
            ObservatoryService(
                id=service_id,
                name=service_id,
                kind=labels.get("phlo.service.category", "service"),
                status=status,
                health=health,
                definition_state="configured",
                runtime_state=status,
                in_stack=True,
                backend="docker",
                metadata=safe_metadata(
                    {
                        "source": "docker",
                        "compose_project": compose_project,
                        **runtime_metadata,
                    }
                ),
            )
        )
        known_ids.add(service_id)
    return services


def service_links_from_definition(service: Any) -> list[ObservatoryExternalLink]:
    """Extract external links from a service definition's Traefik rules and published ports."""
    compose = getattr(service, "compose", {}) if service is not None else {}
    labels = compose.get("labels") if isinstance(compose, Mapping) else {}
    ports = compose.get("ports") if isinstance(compose, Mapping) else []
    links: list[ObservatoryExternalLink] = []

    if isinstance(labels, Mapping):
        for key, value in labels.items():
            if str(key).endswith(".rule") and "Host(`" in str(value):
                host = str(value).split("Host(`", 1)[1].split("`)", 1)[0]
                if host and "$" not in host:
                    links.append(
                        ObservatoryExternalLink(label="Open", url=f"http://{host}", kind="app")
                    )

    for port in ports if isinstance(ports, list) else []:
        if not isinstance(port, str) or ":" not in port:
            continue
        published = resolve_env_default(port.rsplit(":", 1)[0])
        if published.isdigit():
            links.append(
                ObservatoryExternalLink(
                    label=f":{published}",
                    url=f"http://localhost:{published}",
                    kind="port",
                )
            )

    return links[:4]


def service_links_from_compose(
    project_root: Path, service_name: str
) -> list[ObservatoryExternalLink]:
    """Extract port links for a service from the generated compose file."""
    compose_file = project_root / ".phlo" / "docker-compose.yml"
    try:
        payload = load_yaml(compose_file.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return []
    services = payload.get("services") if isinstance(payload, Mapping) else {}
    service = services.get(service_name) if isinstance(services, Mapping) else None
    if not isinstance(service, Mapping):
        return []
    ports = service.get("ports")
    links: list[ObservatoryExternalLink] = []
    for port in ports if isinstance(ports, list) else []:
        if not isinstance(port, str) or ":" not in port:
            continue
        published = resolve_env_default(port.rsplit(":", 1)[0])
        if published.isdigit():
            links.append(
                ObservatoryExternalLink(
                    label=f":{published}",
                    url=f"http://localhost:{published}",
                    kind="port",
                )
            )
    return links[:4]


def merge_service_links(
    *groups: Iterable[ObservatoryExternalLink],
) -> list[ObservatoryExternalLink]:
    """Merge link groups in order, dropping duplicates and capping at four links."""
    links: list[ObservatoryExternalLink] = []
    seen: set[tuple[str, str]] = set()
    for group in groups:
        for link in group:
            key = (link.label, link.url)
            if key in seen:
                continue
            seen.add(key)
            links.append(link)
    return links[:4]


def resolve_env_default(value: str) -> str:
    """Resolve ``${VAR:-default}`` references in a value using the project env file."""
    match = ENV_REFERENCE_RE.match(value)
    if match is not None:
        env_value = load_project_env().get(match.group("name"))
        if env_value:
            return env_value
        default = match.group("default")
        if default is not None:
            return default
    return value


def _local_port_status(port: str | int | None) -> tuple[ServiceStatus, ObservatoryHealth] | None:
    if port is None:
        return None
    try:
        numeric_port = int(port)
    except (TypeError, ValueError):
        return None

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        result = sock.connect_ex(("127.0.0.1", numeric_port))

    if result == 0:
        return (
            "running",
            ObservatoryHealth(state="ok", message=f"Listening on localhost:{numeric_port}"),
        )
    return (
        "stopped",
        ObservatoryHealth(state="warning", message=f"Not listening on localhost:{numeric_port}"),
    )


def native_service_override(
    service_name: str,
    status: ServiceStatus,
    health: ObservatoryHealth,
) -> tuple[ServiceStatus, ObservatoryHealth, str | None]:
    """Probe native ports for core services, overriding status when a port listens locally."""
    env = load_project_env()
    candidates: list[tuple[str, str]] = []
    if service_name == "phlo-api":
        candidates.append(("PHLO_API_PORT", env.get("PHLO_API_PORT", "4000")))
    elif service_name == "observatory":
        configured = env.get("OBSERVATORY_PORT", "3001")
        candidates.append(("OBSERVATORY_PORT", configured))
        if configured != "3000":
            candidates.append(("OBSERVATORY_DEV_PORT", "3000"))

    first_stopped: tuple[ServiceStatus, ObservatoryHealth, str | None] | None = None
    for _env_name, port in candidates:
        local_status = _local_port_status(port)
        if local_status is None:
            continue
        local_runtime_status, local_health = local_status
        if local_runtime_status == "running":
            return local_runtime_status, local_health, str(port)
        if first_stopped is None:
            first_stopped = (local_runtime_status, local_health, str(port))

    if first_stopped is not None and status == "unknown":
        return first_stopped
    return status, health, None


def load_services(
    project_root: Path,
    containers: Sequence[DockerPsContainer | Mapping[str, Any]] | None = None,
) -> list[ObservatoryService]:
    """Load services through core discovery, falling back deterministically."""
    try:
        from phlo.plugins.discovery import ServiceDiscovery

        discovered = ServiceDiscovery().discover().values()
    except Exception:
        discovered = []

    services: list[ObservatoryService] = []
    containers = (
        [ps_container(item) for item in containers]
        if containers is not None
        else load_docker_containers()
    )
    discovered = list(discovered)
    registry_entries = _registry_package_entries()
    registry_services = _registry_service_entries(registry_entries)
    configured_services = configured_compose_services(project_root)
    runtime_statuses = load_docker_service_statuses(
        {service.name for service in discovered} | set(registry_services),
        containers,
        project_root,
    )
    runtime_metadata_by_service = load_docker_service_metadata(
        {service.name for service in discovered} | set(registry_services),
        containers,
        project_root,
    )
    for service in discovered:
        in_stack = service.name in runtime_statuses
        configured = in_stack or service.name in configured_services
        status, health = runtime_statuses.get(
            service.name,
            ("unknown", ObservatoryHealth(state="unknown", message="Runtime status unavailable")),
        )
        status, health, native_port = native_service_override(service.name, status, health)
        native_running = native_port is not None and status == "running" and not in_stack
        services.append(
            ObservatoryService(
                id=service.name,
                name=service.name,
                kind=service.category or "service",
                status=status,
                health=health,
                definition_state="configured" if configured else "available",
                runtime_state=status,
                in_stack=in_stack or native_running,
                disabled=bool(getattr(service, "disabled", False)),
                profile=coerce_str(service.profile, "") or None,
                backend="docker" if in_stack else ("native" if native_running else "unknown"),
                depends_on=list(service.depends_on or []),
                impacts=[],
                links=merge_service_links(
                    [
                        ObservatoryExternalLink(
                            label=f":{native_port}",
                            url=f"http://localhost:{native_port}",
                            kind="port",
                        )
                    ]
                    if native_port is not None
                    else [],
                    service_links_from_definition(service),
                    service_links_from_compose(project_root, service.name),
                ),
                metadata=safe_metadata(
                    {
                        "default": bool(service.default),
                        "profile": service.profile,
                        "core": bool(getattr(service, "core", False)),
                        "description": getattr(service, "description", None),
                        **_registry_metadata(service.name, registry_entries),
                        **runtime_metadata_by_service.get(service.name, {}),
                    }
                ),
            )
        )

    discovered_names = {service.id for service in services}
    for service_name, entry in registry_services.items():
        if service_name in discovered_names:
            continue
        service = _available_registry_service(service_name, entry)
        status, health = runtime_statuses.get(
            service_name,
            ("unknown", ObservatoryHealth(state="unknown", message="Runtime status unavailable")),
        )
        status, health, native_port = native_service_override(service_name, status, health)
        native_running = native_port is not None and status == "running"
        if service_name in runtime_statuses:
            service = service.model_copy(
                update={
                    "status": status,
                    "health": health,
                    "definition_state": "configured",
                    "runtime_state": status,
                    "in_stack": True,
                    "backend": "docker",
                    "links": merge_service_links(
                        service.links,
                        service_links_from_compose(project_root, service_name),
                    ),
                    "metadata": safe_metadata(
                        {
                            **service.metadata,
                            **runtime_metadata_by_service.get(service_name, {}),
                        }
                    ),
                }
            )
        elif native_port is not None:
            service = service.model_copy(
                update={
                    "status": status,
                    "health": health,
                    "definition_state": "configured",
                    "runtime_state": status,
                    "in_stack": native_running,
                    "backend": "native" if native_running else service.backend,
                    "links": merge_service_links(
                        [
                            ObservatoryExternalLink(
                                label=f":{native_port}",
                                url=f"http://localhost:{native_port}",
                                kind="port",
                            )
                        ],
                        service.links,
                        service_links_from_compose(project_root, service_name),
                    ),
                }
            )
        services.append(service)

    services.extend(
        runtime_services_from_containers(
            containers, {service.id for service in services}, project_root
        )
    )

    return sorted(services, key=lambda item: item.id) if services else fallback_services()
