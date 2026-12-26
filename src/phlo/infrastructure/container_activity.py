"""What a project's containers did over a period: events, state and output.

A container runtime that can answer these questions implements
:class:`ContainerActivity`. Callers ask for the capability and say plainly
when a runtime does not have it; they never guess from the runtime's name.

Docker and Podman print the same facts in slightly different JSON, so both
shapes are read here and turned into one vocabulary of actions:
``died``, ``out_of_memory``, ``killed``, ``started``, ``restarted`` and
``unhealthy``.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

PROJECT_LABELS = ("com.docker.compose.project", "io.podman.compose.project")
SERVICE_LABELS = ("com.docker.compose.service", "io.podman.compose.service")
_THIS_COMPUTER = ("127.0.0.1", "::1")
_TIMEOUT_SECONDS = 20.0
_ALWAYS_UP = ("always", "unless-stopped")

# Runtime event name -> the action phlo reports.
_ACTIONS = {
    "die": "died",
    "died": "died",
    "oom": "out_of_memory",
    "kill": "killed",
    "start": "started",
    "restart": "restarted",
}
# Each runtime rejects, or silently matches nothing for, a name it does not know.
_EVENT_FILTERS = {
    "docker": ("die", "oom", "kill", "start", "restart", "health_status"),
    "podman": ("died", "kill", "start", "restart", "health_status"),
}


def ended_on_request(status: str, restart_policy: str, start_error: str) -> bool:
    """Whether a container that is down was stopped by someone, whatever its exit code.

    The runtime starts one with such a policy again after every other end, a crash too, so
    it stays down only when someone stopped it or when it cannot be started at all.
    """
    return status == "exited" and restart_policy in _ALWAYS_UP and not start_error


@dataclass(frozen=True)
class ContainerEvent:
    """One thing a container did, as the runtime reported it."""

    service: str
    container: str
    container_id: str
    action: str
    at: str
    exit_code: int | None = None
    signal: str | None = None
    project: str = ""


@dataclass(frozen=True)
class ContainerDetail:
    """A container's present state and limits."""

    service: str
    name: str
    container_id: str
    hostname: str
    status: str
    started_at: str
    finished_at: str
    exit_code: int | None
    out_of_memory: bool
    restart_count: int
    memory_limit: int | None
    health: str | None = None
    ports: tuple[str, ...] = ()
    # Whether it takes connections from other computers.
    open_to_others: bool = False
    # When the runtime starts it again by itself, such as ``unless-stopped``.
    restart_policy: str = ""
    # Why the runtime could not start it.
    start_error: str = ""

    @property
    def was_stopped(self) -> bool:
        """Whether it is down because someone stopped it."""
        return ended_on_request(self.status, self.restart_policy, self.start_error)


@dataclass(frozen=True)
class ContainerLine:
    """One line a container wrote."""

    at: str
    text: str


@runtime_checkable
class ContainerActivity(Protocol):
    """A runtime that can say what a project's containers did."""

    def project_events(
        self, project_name: str, *, since: datetime, until: datetime
    ) -> list[ContainerEvent]:
        """Container starts, exits, kills and memory kills between two moments."""

    def project_container_details(self, project_name: str) -> list[ContainerDetail]:
        """The present state and limits of every project container, stopped ones too."""

    def container_output(
        self, container: str, *, since: datetime, until: datetime, limit: int
    ) -> list[ContainerLine]:
        """The last ``limit`` lines a container wrote between two moments."""

    def watch_events_command(self) -> list[str]:
        """Command that prints container events as they happen, one JSON object per line.

        Events of every project may be printed; each carries its project.
        """


def _run(command: Sequence[str]) -> str | None:
    """A command's output, or None when the runtime did not answer."""
    try:
        result = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    # Container output arrives on both streams; everything else on stdout.
    return result.stdout + (result.stderr if command[1:2] == ["logs"] else "")


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json_lines(text: str) -> list[dict[str, Any]]:
    """Objects from output that is one JSON document or one object per line."""
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        try:
            payload = json.loads(stripped)
        except ValueError:
            return []
        return [item for item in payload if isinstance(item, dict)]
    found = []
    for line in stripped.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _first(labels: Mapping[str, Any], names: Sequence[str]) -> str:
    return next((str(labels[name]) for name in names if labels.get(name)), "")


def _event_time(raw: Mapping[str, Any]) -> str:
    nanos = raw.get("timeNano")
    if isinstance(nanos, int) and nanos > 0:
        return _iso(datetime.fromtimestamp(nanos / 1e9, tz=UTC))
    seconds = raw.get("time")
    if isinstance(seconds, int) and seconds > 0:
        return _iso(datetime.fromtimestamp(seconds, tz=UTC))
    text = str(raw.get("Time") or "")
    try:
        return _iso(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError:
        return ""


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_event(raw: Mapping[str, Any]) -> ContainerEvent | None:
    """One runtime event in phlo's vocabulary, or None when it says nothing here."""
    actor = raw.get("Actor")
    if isinstance(actor, Mapping):  # Docker
        labels = _mapping(actor.get("Attributes"))
        name = str(raw.get("Action") or raw.get("status") or "")
        container_id = str(actor.get("ID") or "")
        container = str(labels.get("name") or "")
        exit_code = _int(labels.get("exitCode"))
        signal = labels.get("signal")
    else:  # Podman
        labels = _mapping(raw.get("Attributes"))
        name = str(raw.get("Status") or "")
        container_id = str(raw.get("ID") or "")
        container = str(raw.get("Name") or "")
        exit_code = _int(raw.get("ContainerExitCode"))
        signal = None
        if name == "health_status":
            name = f"health_status: {raw.get('HealthStatus') or ''}"
    if name.startswith("health_status"):
        if "unhealthy" not in name:
            return None
        action = "unhealthy"
    else:
        action = _ACTIONS.get(name, "")
    service = _first(labels, SERVICE_LABELS)
    moment = _event_time(raw)
    if not action or not service or not moment:
        return None
    return ContainerEvent(
        service=service,
        container=container,
        container_id=container_id,
        action=action,
        at=moment,
        exit_code=exit_code if action == "died" else None,
        signal=str(signal) if signal else None,
        project=_first(labels, PROJECT_LABELS),
    )


def _event_command(binary: str) -> list[str]:
    command = [binary, "events"]
    for name in _EVENT_FILTERS.get(binary, _EVENT_FILTERS["docker"]):
        command.extend(["--filter", f"event={name}"])
    command.extend(["--format", "{{json .}}" if binary == "docker" else "json"])
    return command


def watch_command(binary: str) -> list[str]:
    """The command that streams container events, one JSON object per line.

    It is not narrowed to a project: a project's containers carry one of two
    labels, and a runtime treats two label filters as "both". The reader
    keeps the events whose ``project`` is its own.
    """
    return _event_command(binary)


def read_events(
    binary: str, project_name: str, *, since: datetime, until: datetime
) -> list[ContainerEvent]:
    """Events of a project's containers from ``binary`` (docker or podman)."""
    now = datetime.now(UTC)
    if binary == "podman":
        # Podman returns nothing for a moment already past, so it is asked
        # for a second from now and waits that second out.
        asked = f"{int(now.timestamp()) + 1}"
    else:
        # Docker waits for a moment that has not come yet, so never ask past now.
        asked = f"{min(until, now).timestamp():.3f}"
    command = [*_event_command(binary), "--since", str(int(since.timestamp())), "--until", asked]
    first, last = _iso(since), _iso(until)
    found: dict[tuple[str, str, str], ContainerEvent] = {}
    for raw in _json_lines(_run(command) or ""):
        event = parse_event(raw)
        if event is not None and event.project == project_name and first <= event.at <= last:
            found[(event.container_id, event.action, event.at)] = event
    return sorted(found.values(), key=lambda event: event.at)


def _clean_time(value: Any) -> str:
    """A runtime timestamp, or nothing for the zero time of 'never'."""
    text = str(value or "")
    return "" if text.startswith("0001-") else text


def parse_detail(raw: Mapping[str, Any]) -> ContainerDetail | None:
    """One ``inspect`` document as a :class:`ContainerDetail`."""
    config = _mapping(raw.get("Config"))
    state = _mapping(raw.get("State"))
    host = _mapping(raw.get("HostConfig"))
    labels = _mapping(config.get("Labels"))
    service = _first(labels, SERVICE_LABELS)
    if not service:
        return None
    limit = _int(host.get("Memory"))
    health = _mapping(state.get("Health")).get("Status")
    return ContainerDetail(
        service=service,
        name=str(raw.get("Name") or "").lstrip("/"),
        container_id=str(raw.get("Id") or ""),
        hostname=str(config.get("Hostname") or ""),
        status=str(state.get("Status") or ""),
        started_at=_clean_time(state.get("StartedAt")),
        finished_at=_clean_time(state.get("FinishedAt")),
        exit_code=_int(state.get("ExitCode")),
        out_of_memory=bool(state.get("OOMKilled")),
        restart_count=_int(raw.get("RestartCount")) or 0,
        memory_limit=limit if limit and limit > 0 else None,
        health=str(health) if health else None,
        ports=_published_ports(_mapping(raw.get("NetworkSettings")).get("Ports")),
        open_to_others=_is_open_to_others(raw),
        restart_policy=str(_mapping(host.get("RestartPolicy")).get("Name") or ""),
        start_error=str(state.get("Error") or ""),
    )


def _is_open_to_others(raw: Mapping[str, Any]) -> bool:
    """Whether a port is published beyond this computer, or all of them on its own network."""
    if _mapping(raw.get("HostConfig")).get("NetworkMode") == "host":
        return True
    ports = _mapping(_mapping(raw.get("NetworkSettings")).get("Ports"))
    return any(
        _mapping(binding).get("HostIp") not in _THIS_COMPUTER
        for bindings in ports.values()
        for binding in bindings or []
    )


def _published_ports(ports: Any) -> tuple[str, ...]:
    """``host:port->container/proto`` for each port published on the host."""
    found: list[str] = []
    for target, bindings in sorted(_mapping(ports).items()):
        for binding in bindings if isinstance(bindings, list) else []:
            host_port = _mapping(binding).get("HostPort")
            if host_port:
                text = f"{host_port}->{target}"
                if text not in found:
                    found.append(text)
    return tuple(found)


def read_details(binary: str, project_name: str) -> list[ContainerDetail]:
    """Inspect every container of a project, running or not."""
    ids: list[str] = []
    for label in PROJECT_LABELS:
        output = _run(
            [binary, "ps", "--all", "--quiet", "--filter", f"label={label}={project_name}"]
        )
        ids.extend(line for line in (output or "").split() if line not in ids)
    if not ids:
        return []
    output = _run([binary, "inspect", *ids])
    details = (parse_detail(raw) for raw in _json_lines(output or ""))
    return [detail for detail in details if detail is not None]


def read_output(
    binary: str, container: str, *, since: datetime, until: datetime, limit: int
) -> list[ContainerLine]:
    """The last ``limit`` lines a container wrote between two moments."""
    output = _run(
        [
            binary,
            "logs",
            "--timestamps",
            "--since",
            _iso(since),
            "--until",
            _iso(until),
            "--tail",
            str(limit),
            container,
        ]
    )
    lines = []
    for raw in (output or "").splitlines():
        stamp, _, text = raw.partition(" ")
        if text.strip() and stamp[:2] == "20":
            lines.append(ContainerLine(at=stamp, text=text.rstrip()))
    lines.sort(key=lambda line: line.at)
    return lines[-limit:]
