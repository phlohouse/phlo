"""Alert when a service of this stack turns unhealthy, and when it recovers.

Docker already runs every service's health check; this source reads the
results through the read-only ``alerts-docker`` proxy that phlo adds beside
the stack when ``phlo.yaml`` has an ``alerts:`` key. The proxy passes only
the container list (no inspection, logs or changes), so the reader sees
names, labels and states, never a container's environment.

A service counts as unhealthy when its health check fails, it is
restarting, it is dead, or it exited with a non-zero code (a one-shot setup
job that finished cleanly exits 0 and is fine). If the proxy cannot be
reached at all, that is reported once too: silence must not look like health.
"""

from __future__ import annotations

import json
import re
import socket
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import requests
from phlo.capabilities.alerts import AlertEvent
from phlo.logging_context import get_logger
from phlo.orchestrators.selection import runs_in_container

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = get_logger(__name__)

PROXY_URL = "http://alerts-docker:2375"
_PROJECT_LABEL = "com.docker.compose.project"
_SERVICE_LABEL = "com.docker.compose.service"
_EXIT_CODE = re.compile(r"^Exited \((-?\d+)\)")
# 143 is the end that a stop command asks for (SIGTERM); some programs report it.
_STOPPED = frozenset({0, 143})
_UNAVAILABLE = "service-health"
# How long ago a command may have stopped a service that is first seen down now.
_ASKED_BEFORE = timedelta(minutes=10)


def _problem(container: Mapping[str, Any]) -> str | None:
    """Why a container is unhealthy, or None when it is fine."""
    state = str(container.get("State") or "").lower()
    status = str(container.get("Status") or "")
    if state == "running":
        return "its health check is failing" if "(unhealthy)" in status else None
    if state == "restarting":
        return "it keeps restarting"
    if state == "paused":
        return "it is paused"
    if state == "dead":
        return "it is dead"
    if state == "exited":
        match = _EXIT_CODE.match(status)
        code = int(match.group(1)) if match else None
        return (
            None if code in _STOPPED else f"it exited with code {code if code is not None else '?'}"
        )
    return None


def _asked_to_stop() -> tuple[set[str], bool]:
    """The services a phlo command stopped just now, and whether one stopped them all."""
    from phlo.runs import journal, recorder

    root = journal.journal_root()
    if root is None:
        return set(), False
    now = datetime.now(UTC)
    requests_ = [names for _, _, names in recorder.asked(root, now - _ASKED_BEFORE, now)]
    return {name for names in requests_ for name in names}, any(not names for names in requests_)


class ContainerHealthSource:
    """An ``alert_source`` reading container health from the alerts Docker proxy."""

    def __init__(self, proxy_url: str | None = None) -> None:
        self.proxy_url = (proxy_url or PROXY_URL).rstrip("/")

    def _containers(self) -> list[dict[str, Any]]:
        response = requests.get(
            f"{self.proxy_url}/containers/json",
            params={"all": "1"},
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("Docker returned an unexpected container list")
        return [item for item in payload if isinstance(item, dict)]

    @staticmethod
    def _project(containers: list[dict[str, Any]]) -> str | None:
        """The Compose project this process runs in, from its own container."""
        hostname = socket.gethostname()
        for container in containers:
            if str(container.get("Id") or "").startswith(hostname):
                return (container.get("Labels") or {}).get(_PROJECT_LABEL)
        from phlo.config.project import _default_project_root, load_project_model
        from phlo.infrastructure.utils import compose_project_name

        name = load_project_model(_default_project_root()).name
        return compose_project_name(name) if name else None

    def collect(self, state: Mapping[str, Any]) -> tuple[list[AlertEvent], dict[str, Any]]:
        if not runs_in_container():
            # Alerts are checked on the machine itself: there is no stack to watch.
            return [], {}
        previous: dict[str, str] = dict(state.get("unhealthy") or {})
        try:
            containers = self._containers()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("alerts_service_health_unavailable", error=type(exc).__name__)
            current = {_UNAVAILABLE: "the alerts Docker proxy cannot be reached"}
            # Keep the services already known to be down; only add the outage.
            current.update({k: v for k, v in previous.items() if k != _UNAVAILABLE})
            stopped = list(state.get("stopped") or [])
            return self._changes(previous, current), {"unhealthy": current, "stopped": stopped}
        project = self._project(containers)
        current: dict[str, str] = {}
        down: set[str] = set()
        ended: set[str] = set()
        for container in containers:
            labels = container.get("Labels") or {}
            if project is None or labels.get(_PROJECT_LABEL) != project:
                continue
            service = labels.get(_SERVICE_LABEL)
            if not service:
                continue
            exited = str(container.get("State") or "").lower() == "exited"
            if exited:
                ended.add(service)
            if reason := _problem(container):
                current[service] = reason
                if exited:
                    down.add(service)
        # A service that somebody stopped is not unhealthy, also when it had to be
        # killed for it; it counts again once it has run.
        stopped = ended & set(state.get("stopped") or [])
        if new := (down | ended & set(previous)) - stopped:
            names, everything = _asked_to_stop()
            stopped |= new if everything else new & names
        for service in stopped:
            if service in previous:
                # Stopping it did not make it healthy, so that is not said until it runs.
                current[service] = previous[service]
            else:
                current.pop(service, None)
        return self._changes(previous, current), {"unhealthy": current, "stopped": sorted(stopped)}

    @staticmethod
    def _changes(previous: Mapping[str, str], current: Mapping[str, str]) -> list[AlertEvent]:
        events: list[AlertEvent] = []
        for service in sorted(set(current) - set(previous)):
            unavailable = service == _UNAVAILABLE
            events.append(
                AlertEvent(
                    kind="service_unhealthy",
                    key=f"service:{service}:{json.dumps(current[service])}",
                    title=(
                        "Service health cannot be checked"
                        if unavailable
                        else f"Service unhealthy: {service}"
                    ),
                    message=(
                        "phlo cannot read container health: "
                        f"{current[service]}. Run `phlo services status`."
                        if unavailable
                        else f"{service} is unhealthy: {current[service]}. "
                        f"Run `phlo services status` and `phlo services logs {quote(service)}`."
                    ),
                    severity="warning" if unavailable else "critical",
                    subject=service,
                    details={"incident_key": f"service:{service}"},
                )
            )
        for service in sorted(set(previous) - set(current)):
            events.append(
                AlertEvent(
                    kind="service_recovered",
                    key=f"service-recovered:{service}",
                    title=(
                        "Service health can be checked again"
                        if service == _UNAVAILABLE
                        else f"Service recovered: {service}"
                    ),
                    message=(
                        "phlo can read container health again."
                        if service == _UNAVAILABLE
                        else f"{service} is healthy again."
                    ),
                    severity="info",
                    subject=service,
                    details={"incident_key": f"service:{service}"},
                )
            )
        return events
