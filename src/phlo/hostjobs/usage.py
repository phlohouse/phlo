"""How long each service has been up and how much memory it uses, for the Services page.

Only the host can see this, and asking costs it a second or two of work. So the
API leaves a mark when someone looks, and the helper reads the services for as
long as someone does.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ValidationError

from phlo.config.project import runs_without_containers
from phlo.hostjobs import store
from phlo.infrastructure.container_activity import ContainerActivity
from phlo.infrastructure.container_backend import select_project_container_backend
from phlo.infrastructure.container_usage import ContainerUsage
from phlo.infrastructure.utils import get_project_name
from phlo.logging import get_logger
from phlo.plugins.compose.native import read_native_state
from phlo.plugins.discovery.services import ServiceDiscovery

logger = get_logger(__name__)

_MARK = store.REQUESTS / "watching"
_FILE = "services.json"
_LOOKED_WITHIN = 90.0
_READ_EVERY = 10.0


class ServiceUsage(BaseModel):
    """One service as the host sees it."""

    service: str
    running: bool
    # What it is for, in a few words.
    about: str | None = None
    since: datetime | None = None
    memory_bytes: int | None = None
    memory_limit_bytes: int | None = None


class Usage(BaseModel):
    """Every service at one moment."""

    seen_at: datetime
    services: list[ServiceUsage]


def someone_looks(root: Path) -> None:
    """Leave the mark that has the helper read the services."""
    mark = root / _MARK
    mark.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mark.touch(mode=0o600)


def last_seen(root: Path) -> Usage | None:
    """What the helper saw last."""
    with contextlib.suppress(OSError, ValidationError):
        return Usage.model_validate_json((root / store.RECORDS / _FILE).read_text("utf-8"))
    return None


class Watch:
    """Reads the services while someone looks."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._read_at = 0.0
        self._reader: Callable[[], list[ServiceUsage]] | None = None

    def look(self) -> None:
        """Read them, when someone looked lately and the last reading is old."""
        try:
            looked = time.time() - (self._root / _MARK).lstat().st_mtime
        except OSError:
            return
        if looked > _LOOKED_WITHIN or time.monotonic() - self._read_at < _READ_EVERY:
            return
        try:
            self._reader = self._reader or _reader(self._root)
            services = self._reader()
            known = ServiceDiscovery().discover()
            for service in services:
                if definition := known.get(service.service):
                    service.about = definition.description or None
            usage = Usage(seen_at=datetime.now(UTC), services=services)
            store.write_private(self._root / store.RECORDS / _FILE, usage.model_dump_json())
        except Exception:  # noqa: BLE001  # reason: a reading that fails must not end the helper
            logger.warning("service_usage_unreadable", exc_info=True)
        self._read_at = time.monotonic()


def _reader(root: Path) -> Callable[[], list[ServiceUsage]]:
    if runs_without_containers(root):
        return lambda: _processes(root)
    backend = select_project_container_backend()
    project = get_project_name()

    def containers() -> list[ServiceUsage]:
        if not isinstance(backend, ContainerActivity):
            return []
        details = backend.project_container_details(project)
        running = [detail.name for detail in details if detail.status == "running"]
        samples = (
            backend.container_usage(running)
            if running and isinstance(backend, ContainerUsage)
            else None
        )
        used = {sample.container: sample for sample in samples or []}
        return [
            ServiceUsage(
                service=detail.service,
                running=detail.name in running,
                since=_moment(detail.started_at) if detail.name in running else None,
                memory_bytes=sample.memory_bytes if (sample := used.get(detail.name)) else None,
                memory_limit_bytes=detail.memory_limit
                or (sample.memory_limit_bytes if sample else None),
            )
            for detail in details
        ]

    return containers


def _moment(text: str) -> datetime | None:
    # Docker writes nanoseconds, Podman its own zone names after the seconds.
    with contextlib.suppress(ValueError):
        return datetime.fromisoformat(text[:19]).replace(tzinfo=UTC)
    return None


def service_processes(root: Path) -> dict[str, bool]:
    """The services that were started as processes here, and whether each still runs."""
    return {
        name: isinstance(pid := entry.get("pid"), int) and _alive(pid)
        for name, entry in sorted(read_native_state(root).items())
    }


def _processes(root: Path) -> list[ServiceUsage]:
    """Each service is a process with a group of its own; the group's memory is its memory."""
    memory = _memory_of_groups()
    services = []
    state = read_native_state(root)
    for name, running in service_processes(root).items():
        entry = state.get(name, {})
        pid, started = entry.get("pid"), entry.get("started_at")
        services.append(
            ServiceUsage(
                service=name,
                running=running,
                since=datetime.fromtimestamp(started, UTC) if running and started else None,
                memory_bytes=memory.get(pid) if running and isinstance(pid, int) else None,
            )
        )
    return services


def _alive(pid: int) -> bool:
    if os.name == "nt":
        return True  # Signal 0 would end the process on Windows.
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _memory_of_groups() -> Counter[int]:
    total: Counter[int] = Counter()
    if os.name == "nt":
        return total
    listed = subprocess.run(
        ["ps", "-A", "-o", "pgid=,rss="], capture_output=True, text=True, check=False, timeout=10
    )
    for line in listed.stdout.splitlines():
        with contextlib.suppress(ValueError):
            group, kilobytes = map(int, line.split())
            total[group] += kilobytes * 1024
    return total
