"""How each service is and what it uses, now and over the last day, for the Services page.

Only the host can see this, and asking costs it a second or two of work. So the
API leaves a mark when someone looks, and the helper reads the services every few
seconds for as long as someone does. Otherwise it reads them every five minutes,
so that the page can show how the last day went.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from phlo.config.project import runs_without_containers
from phlo.hostjobs import store
from phlo.infrastructure.container_activity import ContainerActivity
from phlo.infrastructure.container_backend import select_project_container_backend
from phlo.infrastructure.container_usage import ContainerUsage
from phlo.infrastructure.service_states import State, service_states
from phlo.infrastructure.utils import get_project_name
from phlo.logging import get_logger
from phlo.plugins.compose import beside_processes
from phlo.plugins.compose.native import read_native_state
from phlo.plugins.discovery.services import ServiceDiscovery

logger = get_logger(__name__)

_MARK = store.REQUESTS / "watching"
_FILE = "services.json"
_LOOKED_WITHIN = 90.0
_READ_EVERY = 10.0
_HISTORY = "services-history.jsonl"
_KEEP_EVERY = 300.0
_KEPT = timedelta(hours=25)
#: How long one point of the history stands for.
SLOT = timedelta(minutes=30)
_CLOSE_TO_LIMIT = 0.9

ServiceMark = Literal["ok", "warn", "bad", "off"]
_WORST_FIRST: tuple[ServiceMark, ...] = ("bad", "warn", "ok", "off")
_MARKS: Mapping[State, ServiceMark] = {
    "healthy": "ok",
    "starting": "warn",
    "restarting": "bad",
    "unhealthy": "bad",
    "failed": "bad",
    "stopped": "off",
    "completed": "off",
}


class ServiceUsage(BaseModel):
    """One service as the host sees it."""

    service: str
    running: bool
    mark: ServiceMark
    # What it is for, in a few words.
    about: str | None = None
    since: datetime | None = None
    memory_bytes: int | None = None
    memory_limit_bytes: int | None = None
    # Of one processor core, so two busy cores are 200.
    cpu_percent: float | None = None
    # The services here that it cannot work without.
    needs: list[str] = Field(default_factory=list)

    @property
    def close_to_limit(self) -> bool:
        """Whether little of the memory it may use is left."""
        return bool(
            self.memory_bytes
            and self.memory_limit_bytes
            and self.memory_bytes >= _CLOSE_TO_LIMIT * self.memory_limit_bytes
        )


class Usage(BaseModel):
    """Every service at one moment."""

    seen_at: datetime
    services: list[ServiceUsage]


class ServicePoint(BaseModel):
    """One service over half an hour: its worst state and the most it used."""

    at: datetime
    mark: ServiceMark
    memory_bytes: int | None = None
    cpu_percent: float | None = None


class _Kept(BaseModel):
    """What is kept of one reading, by service."""

    at: datetime
    services: dict[str, tuple[ServiceMark, int | None, float | None]]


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


def _kept(root: Path) -> list[_Kept]:
    """The readings of the last day, oldest first."""
    oldest = datetime.now(UTC) - _KEPT
    found = []
    with contextlib.suppress(OSError):
        for line in (root / store.RECORDS / _HISTORY).read_text("utf-8").splitlines():
            with contextlib.suppress(ValidationError):
                reading = _Kept.model_validate_json(line)
                if reading.at >= oldest:
                    found.append(reading)
    return found


def last_day(root: Path) -> dict[str, list[ServicePoint]]:
    """How each service did over the last 24 hours. A half hour nobody read is left out."""
    since = datetime.now(UTC) - timedelta(hours=24)
    slots: dict[str, dict[int, ServicePoint]] = defaultdict(dict)
    width = SLOT.total_seconds()
    for reading in _kept(root):
        if reading.at < since:
            continue
        slot = int(reading.at.timestamp() // width)
        for service, (mark, memory, cpu) in reading.services.items():
            point = slots[service].setdefault(
                slot, ServicePoint(at=datetime.fromtimestamp(slot * width, UTC), mark=mark)
            )
            point.mark = min(point.mark, mark, key=_WORST_FIRST.index)
            point.memory_bytes = _most(point.memory_bytes, memory)
            point.cpu_percent = _most(point.cpu_percent, cpu)
    return {service: [found[slot] for slot in sorted(found)] for service, found in slots.items()}


def _most[N: (int, float)](one: N | None, other: N | None) -> N | None:
    return other if one is None else one if other is None else max(one, other)


class Watch:
    """Reads the services often while someone looks, and now and then for the history."""

    def __init__(self, root: Path) -> None:
        self._root = root
        # Never, on any clock: a machine that has just started counts from nought.
        self._read_at = self._kept_at = float("-inf")
        self._reader: Callable[[], list[ServiceUsage]] | None = None

    def look(self) -> None:
        """Read them, when someone looked lately or the history has a gap coming."""
        now = time.monotonic()
        keeps = now - self._kept_at >= _KEEP_EVERY
        if not keeps and (now - self._read_at < _READ_EVERY or not self._someone_looked()):
            return
        try:
            self._reader = self._reader or _reader(self._root)
            services = self._reader()
            _describe(services)
            usage = Usage(seen_at=datetime.now(UTC), services=services)
            store.write_private(self._root / store.RECORDS / _FILE, usage.model_dump_json())
            if keeps:
                self._keep(usage)
        except Exception:  # noqa: BLE001  # reason: a reading that fails must not end the helper
            logger.warning("service_usage_unreadable", exc_info=True)
        self._read_at = time.monotonic()
        if keeps:
            self._kept_at = self._read_at

    def _someone_looked(self) -> bool:
        try:
            return time.time() - (self._root / _MARK).lstat().st_mtime <= _LOOKED_WITHIN
        except OSError:
            return False

    def _keep(self, usage: Usage) -> None:
        reading = _Kept(
            at=usage.seen_at,
            services={
                item.service: (item.mark, item.memory_bytes, item.cpu_percent)
                for item in usage.services
            },
        )
        lines = [item.model_dump_json() for item in (*_kept(self._root), reading)]
        store.write_private(self._root / store.RECORDS / _HISTORY, "\n".join(lines) + "\n")


def _describe(services: list[ServiceUsage]) -> None:
    """Add what is known of each service without looking at it."""
    known = ServiceDiscovery().discover()
    here = {service.service for service in services}
    for service in services:
        if definition := known.get(service.service):
            service.about = definition.description or None
            service.needs = sorted(here.intersection(definition.depends_on))
        if service.mark == "ok" and service.close_to_limit:
            service.mark = "warn"


def _reader(root: Path) -> Callable[[], list[ServiceUsage]]:
    if runs_without_containers(root):
        processors = Processors()
        return lambda: [
            *service_usage(root, processors, list_processes()),
            *_tools_beside(root),
        ]
    return _containers


def _tools_beside(root: Path) -> list[ServiceUsage]:
    """The tools in containers of a project whose own services are processes."""
    if not (tools := beside_processes.names(root)):
        return []
    try:
        seen = {item.service: item for item in _containers()}
    except (OSError, subprocess.SubprocessError):
        logger.warning("tool_usage_unreadable", exc_info=True)
        seen = {}
    lasting = beside_processes.lasting(root)
    return [
        # A job that prepared a tool and ended well is nothing to show.
        *(
            seen[name]
            for name in tools
            if name in seen and (name in lasting or not _done(seen[name]))
        ),
        # One that no container engine knows does not run now.
        *(
            ServiceUsage(service=name, running=False, mark="bad")
            for name in lasting
            if name not in seen
        ),
    ]


def _done(job: ServiceUsage) -> bool:
    return not job.running and job.mark == "off"


def _containers() -> list[ServiceUsage]:
    backend = select_project_container_backend()
    if not isinstance(backend, ContainerActivity):
        return []
    details = backend.project_container_details(get_project_name())
    running = [detail.name for detail in details if detail.status == "running"]
    samples = (
        backend.container_usage(running)
        if running and isinstance(backend, ContainerUsage)
        else None
    )
    used = {sample.container: sample for sample in samples or []}
    marks = {state.service: _MARKS[state.state] for state in service_states(details)}
    return [
        ServiceUsage(
            service=detail.service,
            running=detail.name in running,
            mark=marks[detail.service],
            since=_moment(detail.started_at) if detail.name in running else None,
            memory_bytes=sample.memory_bytes if (sample := used.get(detail.name)) else None,
            memory_limit_bytes=detail.memory_limit
            or (sample.memory_limit_bytes if sample else None),
            cpu_percent=sample.cpu_percent if sample else None,
        )
        for detail in details
    ]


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


def service_usage(root: Path, processors: Processors, listed: list[Process]) -> list[ServiceUsage]:
    """Each service is a process with a group of its own; what the group uses, it uses."""
    memory, cpu = Counter[int](), processors.since_last_time(listed)
    for process in listed:
        memory[process.group] += process.memory_bytes
    services = []
    state = read_native_state(root)
    for name, running in service_processes(root).items():
        entry = state.get(name, {})
        pid, started = entry.get("pid"), entry.get("started_at")
        services.append(
            ServiceUsage(
                service=name,
                running=running,
                mark="ok" if running else "bad",
                since=datetime.fromtimestamp(started, UTC) if running and started else None,
                memory_bytes=memory.get(pid) if running and isinstance(pid, int) else None,
                cpu_percent=cpu.get(pid) if running and isinstance(pid, int) else None,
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


@dataclass(frozen=True)
class Process:
    """One process, and the group it belongs to."""

    pid: int
    group: int
    memory_bytes: int
    #: Processor time since it started.
    seconds: float


def list_processes() -> list[Process]:
    """Every process of this computer."""
    if os.name == "nt":
        return []
    listed = subprocess.run(
        ["ps", "-A", "-o", "pid=,pgid=,rss=,time="],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    processes = []
    for line in listed.stdout.splitlines():
        with contextlib.suppress(ValueError):
            pid, group, kilobytes, spent = line.split()
            processes.append(
                Process(int(pid), int(group), int(kilobytes) * 1024, _spent(int(pid), spent))
            )
    return processes


def _spent(pid: int, spent: str) -> float:
    """Processor seconds. Linux's ``ps`` rounds to a whole one, so ask the kernel there."""
    with contextlib.suppress(OSError, ValueError, IndexError):
        # The name, in brackets, can hold spaces and brackets of its own.
        counts = Path(f"/proc/{pid}/stat").read_text("utf-8").rpartition(")")[2].split()
        return (int(counts[11]) + int(counts[12])) / os.sysconf("SC_CLK_TCK")
    days, _, clock = spent.rpartition("-")
    seconds = 0.0
    for part in clock.split(":"):
        seconds = seconds * 60 + float(part)
    return int(days or 0) * 86_400 + seconds


class Processors:
    """How busy each group of processes was between one reading and the next."""

    def __init__(self) -> None:
        """Start with no reading."""
        self._before: dict[int, float] = {}
        self._at: float | None = None

    def since_last_time(self, processes: list[Process]) -> dict[int, float]:
        """A share of one core by group, like a container's. Nothing the first time."""
        now, shares = time.monotonic(), defaultdict[int, float](float)
        if self._at is not None and now > self._at:
            for process in processes:
                # A new process has spent it all since; a reused id cannot spend less than none.
                spent = max(0.0, process.seconds - self._before.get(process.pid, 0.0))
                shares[process.group] += 100 * spent / (now - self._at)
        self._before = {process.pid: process.seconds for process in processes}
        self._at = now
        return dict(shares)
