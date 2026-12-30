"""The machine that containers run on, as one of its containers sees it.

On Linux that is the computer itself. On a Mac or on Windows it is a virtual
machine with memory and a disk of its own, and ``docker info`` says how large
those are but not how full. The kernel tells every container, so this asks a
container that runs already. It starts nothing and changes nothing.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from phlo.infrastructure.container_backend import ContainerBackend

_TIMEOUT_SECONDS = 15.0
_BOOT_ID = "/proc/sys/kernel/random/boot_id"
# What a container has at / is on the disk where the runtime keeps images and volumes.
_SCRIPT = f"cat {_BOOT_ID} /proc/meminfo /proc/stat && df -Pk /"
# user, nice, system, idle, iowait, irq, softirq, steal. The rest is counted in these.
_COUNTED = 8
_IDLE = (3, 4)


@dataclass(frozen=True)
class MachineReading:
    """A machine at one moment."""

    #: Differs between machines, and between two starts of the same one.
    boot_id: str
    cores: int
    memory_total: int
    memory_available: int
    #: Processor time since it started, of all cores, and how much of it was idle.
    ticks: float
    idle_ticks: float
    disk_total: int
    disk_free: int


def own_boot_id() -> str | None:
    """This computer's own, or None where there is none, as on a Mac."""
    try:
        return Path(_BOOT_ID).read_text("utf-8").strip()
    except OSError:
        return None


def parse_machine(text: str) -> MachineReading | None:
    """What the script wrote, or None when a part of it is missing."""
    lines = text.splitlines()
    named = {words[0]: words[1:] for line in lines if (words := line.split())}
    try:
        ticks = [float(value) for value in named["cpu"][:_COUNTED]]
        _filesystem, blocks, _used, available, *_ = lines[-1].split()
        return MachineReading(
            boot_id=lines[0].strip(),
            cores=sum(name.startswith("cpu") and name != "cpu" for name in named),
            memory_total=int(named["MemTotal:"][0]) * 1024,
            memory_available=int(named["MemAvailable:"][0]) * 1024,
            ticks=sum(ticks),
            idle_ticks=sum(ticks[index] for index in _IDLE),
            disk_total=int(blocks) * 1024,
            disk_free=int(available) * 1024,
        )
    except (IndexError, KeyError, ValueError):
        return None


def read_machine(backend: ContainerBackend, container: str) -> MachineReading | None:
    """Ask one running container. None when it has no shell to ask, or is gone."""
    command = backend.container_exec_cmd(container_name=container, command=["sh", "-c", _SCRIPT])
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_machine(result.stdout) if result.returncode == 0 else None
