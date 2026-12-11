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
_TIMEOUT_SECONDS = 20.0

# Runtime event name -> the action phlo reports.
_ACTIONS = {
    "die": "died",
    "died": "died",
    "oom": "out_of_memory",
    "kill": "killed",
    "start": "started",
    "restart": "restarted",
}
_EVENT_FILTERS = ("die", "died", "oom", "kill", "start", "restart", "health_status")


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

    def watch_events_command(self, project_name: str) -> list[str]:
        """Command whose output is the project's container events as they happen, one JSON object per line."""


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
    )


def _event_command(binary: str, label: str, project_name: str) -> list[str]:
    command = [binary, "events", "--filter", f"label={label}={project_name}"]
    for name in _EVENT_FILTERS:
        command.extend(["--filter", f"event={name}"])
    command.extend(["--format", "{{json .}}" if binary == "docker" else "json"])
    return command


def watch_command(binary: str, project_name: str, label: str = PROJECT_LABELS[0]) -> list[str]:
    """The command that streams a project's container events."""
    return _event_command(binary, label, project_name)


def read_events(
    binary: str, project_name: str, *, since: datetime, until: datetime
) -> list[ContainerEvent]:
    """Events of a project's containers from ``binary`` (docker or podman)."""
    # The runtime waits for a moment that has not come yet, so never ask past now.
    until = min(until, datetime.now(UTC))
    found: dict[tuple[str, str, str], ContainerEvent] = {}
    for label in PROJECT_LABELS:
        command = [
            *_event_command(binary, label, project_name),
            "--since",
            str(int(since.timestamp())),
            "--until",
            f"{until.timestamp():.3f}",
        ]
        output = _run(command)
        for raw in _json_lines(output or ""):
            event = parse_event(raw)
            if event is not None:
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
    )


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
