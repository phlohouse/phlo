"""How much memory, processor and disk is left, for the System health page.

There are one or two machines to look at. The computer itself always counts.
Where the containers run on another one, such as the virtual machine of Docker
on a Mac, that one can be full while the computer has plenty, so it counts too.

What cannot be read stays None. Nothing here guesses.
"""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ValidationError

from phlo.config.project import runs_without_containers
from phlo.hostjobs import store
from phlo.infrastructure.container_activity import ContainerActivity
from phlo.infrastructure.container_backend import (
    ContainerBackend,
    select_project_container_backend,
)
from phlo.infrastructure.container_machine import MachineReading, own_boot_id, read_machine
from phlo.infrastructure.container_usage import ContainerUsage
from phlo.infrastructure.utils import get_project_name
from phlo.logging import get_logger
from phlo.plugins.compose import beside_processes

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

logger = get_logger(__name__)

_FILE = "health.json"
_GB = 1024**3

HealthMark = Literal["ok", "warn", "bad", "unknown"]
MachineId = Literal["computer", "containers"]
DiskId = Literal["project", "containers"]
_WORST_FIRST: tuple[HealthMark, ...] = ("bad", "warn", "unknown", "ok")

#: All of the processor in use for this long is worth knowing.
BUSY_PERCENT = 90.0


def worst(marks: Iterable[HealthMark]) -> HealthMark:
    """The mark that needs someone most."""
    return min(marks, key=_WORST_FIRST.index, default="unknown")


@dataclass(frozen=True)
class _Room:
    """When too little is left: under this share of the whole, and under this many bytes.

    A tenth of a large disk is still plenty, so the share alone would cry wolf.
    """

    share: float
    bytes: int

    def is_short(self, free: int, total: int) -> bool:
        return free < min(self.share * total, self.bytes)


_MEMORY = (_Room(0.03, _GB), _Room(0.1, 4 * _GB))
_DISK = (_Room(0.03, 10 * _GB), _Room(0.1, 50 * _GB))


def _mark(free: int | None, total: int | None, rooms: tuple[_Room, _Room]) -> HealthMark:
    if free is None or not total:
        return "unknown"
    bad, warn = rooms
    return "bad" if bad.is_short(free, total) else "warn" if warn.is_short(free, total) else "ok"


def disk_mark(free: int, total: int) -> HealthMark:
    """Whether a disk with this much left is fine, getting full, or as good as full."""
    return _mark(free, total, _DISK)


class Memory(BaseModel):
    """Memory in use, without what the system would give back at once."""

    total_bytes: int | None = None
    used_bytes: int | None = None
    mark: HealthMark = "unknown"


class Processor(BaseModel):
    """How busy all cores together are, from 0 to 100."""

    percent: float | None = None
    mark: HealthMark = "unknown"


class Disk(BaseModel):
    """The disk with the project's folder, or the one where containers keep their data."""

    id: DiskId
    total_bytes: int | None = None
    free_bytes: int | None = None
    mark: HealthMark = "unknown"


class Machine(BaseModel):
    """One machine that the lakehouse runs on."""

    id: MachineId
    cores: int | None = None
    memory: Memory
    processor: Processor
    disks: list[Disk]

    @property
    def mark(self) -> HealthMark:
        """How its memory and disks are. A processor does not run out, it only takes longer."""
        return worst([self.memory.mark, *(disk.mark for disk in self.disks)])


class Health(BaseModel):
    """Every machine at one moment."""

    seen_at: datetime
    machines: list[Machine]


def last_health(root: Path) -> Health | None:
    """What the helper saw last."""
    with contextlib.suppress(OSError, ValidationError):
        return Health.model_validate_json((root / store.RECORDS / _FILE).read_text("utf-8"))
    return None


def keep_health(root: Path, health: Health) -> None:
    """Leave it for the page and for alerts."""
    store.write_private(root / store.RECORDS / _FILE, health.model_dump_json())


class _Busy:
    """How busy a processor was between one reading and the next."""

    def __init__(self) -> None:
        self._before: tuple[float, float] | None = None

    def since_last_time(self, ticks: float, idle: float) -> Processor:
        """Nothing the first time, or when the machine started again in between."""
        before, self._before = self._before, (ticks, idle)
        if before is None or ticks <= before[0]:
            return Processor()
        share = 1 - (idle - before[1]) / (ticks - before[0])
        return Processor(percent=round(100 * min(1.0, max(0.0, share)), 1), mark="ok")


def _memory(total: int, available: int) -> Memory:
    return Memory(
        total_bytes=total, used_bytes=total - available, mark=_mark(available, total, _MEMORY)
    )


def _disk(which: DiskId, total: int, free: int) -> Disk:
    return Disk(id=which, total_bytes=total, free_bytes=free, mark=disk_mark(free, total))


class Machines:
    """Reads the machines, again and again."""

    def __init__(self, root: Path) -> None:
        """Look at what the project at ``root`` runs on."""
        self._root = root
        self._busy: dict[MachineId, _Busy] = {"computer": _Busy(), "containers": _Busy()}
        # The container that answered last, which is asked first the next time.
        self._answers: str | None = None

    def read(self) -> list[Machine]:
        """The computer, and the machine of the containers when that is another one."""
        computer = self._computer()
        if runs_without_containers(self._root) and not beside_processes.rendered(self._root):
            return [computer]
        try:
            backend = select_project_container_backend()
            seen = self._ask_a_container(backend)
        except (OSError, subprocess.SubprocessError):
            # Its tools' containers can be stopped, and the engine with them.
            logger.warning("container_machine_unreadable", exc_info=True)
            return [computer]
        if seen is None:
            return [computer, *self._capacity_alone(backend, computer)]
        if seen.boot_id != own_boot_id():
            return [computer, self._of_containers(seen)]
        if not _same_disk(computer.disks[0], seen):
            computer.disks.append(_disk("containers", seen.disk_total, seen.disk_free))
        return [computer]

    def _computer(self) -> Machine:
        # Only the host reads the computer. Services that show it need not load this.
        import psutil

        memory, times = psutil.virtual_memory(), psutil.cpu_times()
        # Linux counts the time of guests in that of user and nice as well.
        ticks = sum(times) - getattr(times, "guest", 0.0) - getattr(times, "guest_nice", 0.0)
        idle = times.idle + getattr(times, "iowait", 0.0)
        total, _used, free = shutil.disk_usage(self._root)
        return Machine(
            id="computer",
            cores=psutil.cpu_count(),
            memory=_memory(memory.total, memory.available),
            processor=self._busy["computer"].since_last_time(ticks, idle),
            disks=[_disk("project", total, free)],
        )

    def _of_containers(self, seen: MachineReading) -> Machine:
        return Machine(
            id="containers",
            cores=seen.cores,
            memory=_memory(seen.memory_total, seen.memory_available),
            processor=self._busy["containers"].since_last_time(seen.ticks, seen.idle_ticks),
            disks=[_disk("containers", seen.disk_total, seen.disk_free)],
        )

    def _ask_a_container(self, backend: ContainerBackend) -> MachineReading | None:
        if self._answers and (seen := read_machine(backend, self._answers)):
            return seen
        self._answers = None
        if not isinstance(backend, ContainerActivity):
            return None
        for detail in backend.project_container_details(get_project_name()):
            if detail.status == "running" and (seen := read_machine(backend, detail.name)):
                self._answers = detail.name
                return seen
        return None

    @staticmethod
    def _capacity_alone(backend: ContainerBackend, computer: Machine) -> list[Machine]:
        """No container could tell: say how large their machine is, and no more than that."""
        capacity = backend.runtime_capacity() if isinstance(backend, ContainerUsage) else None
        if capacity is None or (
            sys.platform == "linux" and capacity.memory_bytes == computer.memory.total_bytes
        ):
            return []
        return [
            Machine(
                id="containers",
                cores=capacity.cpus,
                memory=Memory(total_bytes=capacity.memory_bytes),
                processor=Processor(),
                disks=[Disk(id="containers")],
            )
        ]


def _same_disk(disk: Disk, seen: MachineReading) -> bool:
    """The same size, and as good as the same left: two readings are never taken at once."""
    if disk.total_bytes is None or disk.free_bytes is None:
        return False
    # ``df`` counts in whole kilobytes.
    return (
        abs(disk.total_bytes - seen.disk_total) < 1024
        and abs(disk.free_bytes - seen.disk_free) <= disk.total_bytes / 100
    )
