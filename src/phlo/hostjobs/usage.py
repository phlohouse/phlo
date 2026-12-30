"""How each service and the computer are doing, now and over the last day, for their pages.

Only the host can see this, and asking costs it a second or two of work. So the
API leaves a mark when someone looks, and the helper reads them every few seconds
for as long as someone does. Otherwise it reads them every five minutes, so that
the pages can show how the last day went, and alerts can say when little is left.
"""

from __future__ import annotations

import contextlib
import subprocess
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.config.project import runs_without_containers
from phlo.connect.context import load_context
from phlo.connect.web_pages import web_addresses
from phlo.hostjobs import health, pages, store
from phlo.hostjobs.processes import Process, list_processes, service_processes
from phlo.hostjobs.reach import UNKNOWN, why_others_can
from phlo.infrastructure.container_activity import ContainerActivity
from phlo.infrastructure.container_backend import select_project_container_backend
from phlo.infrastructure.container_usage import ContainerUsage
from phlo.infrastructure.service_states import State, service_states
from phlo.infrastructure.utils import get_project_name
from phlo.logging import get_logger
from phlo.plugins.compose import beside_processes
from phlo.plugins.compose.native import read_native_state, stopped_processes
from phlo.plugins.discovery.services import ServiceDiscovery

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

logger = get_logger(__name__)

_MARK = store.REQUESTS / "watching"
_FILE = "services.json"
_LOOKED_WITHIN = 90.0
_READ_EVERY = 10.0
# How old a reading may be where a password depends on it: some readings take seconds.
_FRESH = timedelta(seconds=30)
_WAIT_FOR_ONE = 6.0
_HISTORY = "services-history.jsonl"
_KEEP_EVERY = 300.0
_KEPT = timedelta(hours=25)
#: How long one point of the history stands for.
SLOT = timedelta(minutes=30)
_CLOSE_TO_LIMIT = 0.9
#: A processor that is this long at work is not just busy with a load.
_BUSY_FOR = timedelta(minutes=30)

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


class ServicePage(BaseModel):
    """The web page of a service, as :class:`phlo.connect.web_pages.WebAddress` has it."""

    model_config = ConfigDict(from_attributes=True)

    title: str
    port: int
    path: str
    scheme: Literal["http", "https"]
    open_to_others: bool
    public_url: str | None
    first: str | None
    password: str | None
    inside: bool
    own: bool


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
    # Someone stopped it, so nothing is wrong with it. A job that is done was not stopped.
    stopped: bool = False
    # It runs, or keeps trying to, and a page may stop it.
    can_stop: bool = False
    # These pages need it, so a page does not stop it.
    carries_pages: bool = False
    # Its web page, for one that has one.
    page: ServicePage | None = None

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
    # The name of the stack that they are in.
    project: str | None = None
    # Why someone at another computer may be able to open it, or None when nobody can.
    others_can: str | None = UNKNOWN


class ServicePoint(BaseModel):
    """One service over half an hour: its worst state and the most it used."""

    at: datetime
    mark: ServiceMark
    memory_bytes: int | None = None
    cpu_percent: float | None = None


class MachinePoint(BaseModel):
    """One machine over half an hour: the most it used, and the least that was left."""

    at: datetime
    memory_bytes: int | None = None
    cpu_percent: float | None = None
    # By disk.
    free_bytes: dict[str, int] = Field(default_factory=dict)


class _Kept(BaseModel):
    """What is kept of one reading, by service and by machine."""

    at: datetime
    services: dict[str, tuple[ServiceMark, int | None, float | None]] = Field(default_factory=dict)
    machines: dict[str, MachinePoint] = Field(default_factory=dict)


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


def seen_now(root: Path) -> Usage | None:
    """What the helper sees at present, or None when it does not say so in time.

    It reads on while this is asked, so only the first to ask waits for a reading.
    """
    someone_looks(root)
    until = time.monotonic() + _WAIT_FOR_ONE
    while True:
        seen = last_seen(root)
        if seen and abs(datetime.now(UTC) - seen.seen_at) <= _FRESH:
            return seen
        helper = store.helper_state(root)
        if not (helper and helper.is_there) or time.monotonic() >= until:
            return None
        time.sleep(0.25)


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


def machines_last_day(root: Path) -> dict[str, list[MachinePoint]]:
    """How each machine did over the last 24 hours. A half hour nobody read is left out."""
    since = datetime.now(UTC) - timedelta(hours=24)
    slots: dict[str, dict[int, MachinePoint]] = defaultdict(dict)
    width = SLOT.total_seconds()
    for reading in _kept(root):
        if reading.at < since:
            continue
        slot = int(reading.at.timestamp() // width)
        for machine, seen in reading.machines.items():
            point = slots[machine].setdefault(
                slot, MachinePoint(at=datetime.fromtimestamp(slot * width, UTC))
            )
            point.memory_bytes = _most(point.memory_bytes, seen.memory_bytes)
            point.cpu_percent = _most(point.cpu_percent, seen.cpu_percent)
            for disk, free in seen.free_bytes.items():
                point.free_bytes[disk] = min(free, point.free_bytes.get(disk, free))
    return {machine: [found[slot] for slot in sorted(found)] for machine, found in slots.items()}


def _most[N: (int, float)](one: N | None, other: N | None) -> N | None:
    return other if one is None else one if other is None else max(one, other)


class Watch:
    """Reads services and machines often while someone looks, and now and then for the history."""

    def __init__(self, root: Path) -> None:
        self._root = root
        # Never, on any clock: a machine that has just started counts from nought.
        self._read_at = self._kept_at = float("-inf")
        self._reader: Callable[[], list[ServiceUsage]] | None = None
        self._machines = health.Machines(root)

    def look(self) -> None:
        """Read them, when someone looked lately or the history has a gap coming."""
        now = time.monotonic()
        keeps = now - self._kept_at >= _KEEP_EVERY
        if not keeps and (now - self._read_at < _READ_EVERY or not self._someone_looked()):
            return
        self._read(keeps)

    def look_again(self) -> None:
        """Read them now, whoever looks: something changed the services.

        That can take longer than a page counts as looking, and it reads the answer after.
        """
        self._read(keeps=False)

    def _read(self, keeps: bool) -> None:
        # Apart, so that a container runtime that is down does not hide how the computer is.
        kept = _Kept(at=datetime.now(UTC))
        try:
            kept.services = self._look_at_services()
        except Exception:  # noqa: BLE001  # reason: a reading that fails must not end the helper
            logger.warning("service_usage_unreadable", exc_info=True)
        try:
            kept.machines = self._look_at_machines()
        except Exception:  # noqa: BLE001  # reason: a reading that fails must not end the helper
            logger.warning("computer_health_unreadable", exc_info=True)
        self._read_at = time.monotonic()
        if keeps:
            self._keep(kept)
            self._kept_at = self._read_at

    def _someone_looked(self) -> bool:
        try:
            return time.time() - (self._root / _MARK).lstat().st_mtime <= _LOOKED_WITHIN
        except OSError:
            return False

    def _look_at_services(self) -> dict[str, tuple[ServiceMark, int | None, float | None]]:
        self._reader = self._reader or _reader(self._root)
        services = self._reader()
        _describe(services, pages.needs_in_containers(self._root))
        _add_pages(services, self._root)
        usage = Usage(
            seen_at=datetime.now(UTC),
            services=services,
            project=get_project_name(),
            others_can=why_others_can(self._root),
        )
        store.write_private(self._root / store.RECORDS / _FILE, usage.model_dump_json())
        return {item.service: (item.mark, item.memory_bytes, item.cpu_percent) for item in services}

    def _look_at_machines(self) -> dict[str, MachinePoint]:
        now, machines = datetime.now(UTC), self._machines.read()
        for machine in machines:
            if self._is_busy_for_long(machine, now):
                machine.processor.mark = "warn"
        health.keep_health(self._root, health.Health(seen_at=now, machines=machines))
        return {
            machine.id: MachinePoint(
                at=now,
                memory_bytes=machine.memory.used_bytes,
                cpu_percent=machine.processor.percent,
                free_bytes={
                    disk.id: disk.free_bytes
                    for disk in machine.disks
                    if disk.free_bytes is not None
                },
            )
            for machine in machines
        }

    def _is_busy_for_long(self, machine: health.Machine, now: datetime) -> bool:
        """Whether every reading of the last half hour, and this one, had it at work."""
        if (machine.processor.percent or 0.0) < health.BUSY_PERCENT:
            return False
        lately = [
            (point.cpu_percent or 0.0) >= health.BUSY_PERCENT
            for reading in _kept(self._root)
            if now - reading.at <= _BUSY_FOR and (point := reading.machines.get(machine.id))
        ]
        return len(lately) >= _BUSY_FOR.total_seconds() // _KEEP_EVERY - 1 and all(lately)

    def _keep(self, reading: _Kept) -> None:
        if not reading.services and not reading.machines:
            return
        lines = [item.model_dump_json() for item in (*_kept(self._root), reading)]
        store.write_private(self._root / store.RECORDS / _HISTORY, "\n".join(lines) + "\n")


def _add_pages(services: list[ServiceUsage], root: Path) -> None:
    """Say where the browser finds each service that has a web page."""
    addresses = web_addresses(
        load_context(root), ServiceDiscovery().discover(), service_processes(root)
    )
    for service in services:
        if address := addresses.get(service.service):
            service.page = ServicePage.model_validate(address)


def _describe(services: list[ServiceUsage], in_containers: Mapping[str, set[str]]) -> None:
    """Add what is known of each service without looking at it."""
    known = ServiceDiscovery().discover()
    here = {service.service for service in services}
    carriers = pages.carriers(known, in_containers)
    for service in services:
        service.carries_pages = service.service in carriers
        service.can_stop = service.can_stop and not service.carries_pages
        if definition := known.get(service.service):
            service.about = definition.description or None
            needs = in_containers.get(service.service, set()).union(definition.depends_on)
            service.needs = sorted(here & needs)
        if service.mark == "ok" and service.close_to_limit:
            service.mark = "warn"


def _reader(root: Path) -> Callable[[], list[ServiceUsage]]:
    if runs_without_containers(root):
        processors = Processors()
        return lambda: [
            *service_usage(root, processors, list_processes()),
            *_tools_beside(root),
        ]
    processors = Processors()
    return lambda: _with_processes(root, processors)


def _with_processes(root: Path, processors: Processors) -> list[ServiceUsage]:
    """A project in containers, of which ``phlo services start --native`` runs some as processes."""
    found = {item.service: item for item in _containers()}
    for process in service_usage(root, processors, list_processes()):
        container = found.get(process.service)
        # A stopped container is left from before; a running one took over from the process.
        if process.running or container is None or not container.running:
            found[process.service] = process
    return list(found.values())


def _tools_beside(root: Path) -> list[ServiceUsage]:
    """The tools in containers of a project whose own services are processes."""
    if not (tools := beside_processes.names(root)):
        return []
    try:
        seen = {item.service: item for item in _containers()}
    except (OSError, subprocess.SubprocessError):
        logger.warning("tool_usage_unreadable", exc_info=True)
        seen = {}
    lasting, stopped = beside_processes.lasting(root), stopped_processes(root)
    return [
        # A job that prepared a tool and ended well is nothing to show.
        *(
            seen[name]
            for name in tools
            if name in seen and (name in lasting or not _done(seen[name]))
        ),
        # One that no container engine knows does not run now.
        *(
            ServiceUsage(
                service=name,
                running=False,
                mark="off" if name in stopped else "bad",
                stopped=name in stopped,
            )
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
    states = {state.service: state.state for state in service_states(details)}
    return [
        ServiceUsage(
            service=detail.service,
            running=detail.name in running,
            mark=_MARKS[states[detail.service]],
            stopped=states[detail.service] == "stopped",
            can_stop=detail.status in {"running", "restarting"},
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
                can_stop=running,
                since=datetime.fromtimestamp(started, UTC) if running and started else None,
                memory_bytes=memory.get(pid) if running and isinstance(pid, int) else None,
                cpu_percent=cpu.get(pid) if running and isinstance(pid, int) else None,
            )
        )
    known = {item.service for item in services}.union(beside_processes.names(root))
    return services + [
        ServiceUsage(service=name, running=False, mark="off", stopped=True)
        for name in stopped_processes(root)
        if name not in known
    ]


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
