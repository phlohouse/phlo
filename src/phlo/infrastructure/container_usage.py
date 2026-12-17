"""What a project's containers use of the machine right now.

A runtime that can say how much CPU, memory, network and disk each container
uses implements :class:`ContainerUsage`. Callers ask for the capability and
say plainly when a runtime does not have it; they never guess from the
runtime's name.

Docker and Podman both answer ``stats --no-stream`` with the same Go
template fields, so one template is read for both. Network and disk are
running totals; a caller turns two samples into a rate.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

_TIMEOUT_SECONDS = 15.0
_FIELDS = ("{{.ID}}", "{{.Name}}", "{{.CPUPerc}}", "{{.MemUsage}}", "{{.NetIO}}", "{{.BlockIO}}")
_TEMPLATE = "\t".join(_FIELDS)
_SIZE = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*([a-zA-Z]*)\s*$")
_UNITS = {
    "": 1,
    "b": 1,
    "kb": 1000,
    "mb": 1000**2,
    "gb": 1000**3,
    "tb": 1000**4,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
    "tib": 1024**4,
}


@dataclass(frozen=True)
class ContainerUsageSample:
    """One container's use of the machine at one moment.

    ``cpu_percent`` is a share of one core (200 means two cores busy).
    The network and disk figures are totals since the container started.
    """

    container: str
    cpu_percent: float
    memory_bytes: int
    memory_limit_bytes: int | None
    net_rx_bytes: int
    net_tx_bytes: int
    disk_read_bytes: int
    disk_write_bytes: int


@runtime_checkable
class ContainerUsage(Protocol):
    """A runtime that can say what its containers use of the machine."""

    def container_usage(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        """One sample per named running container, or None when the runtime did not answer."""

    def runtime_capacity(self) -> RuntimeCapacity | None:
        """The CPUs and memory the runtime's containers share, or None when it did not answer."""


@dataclass(frozen=True)
class RuntimeCapacity:
    """What the runtime's containers share: the host, or the VM the runtime runs in."""

    cpus: int
    memory_bytes: int


def parse_size(text: str) -> int | None:
    """Bytes in a runtime's size text (``1.5MiB``, ``12kB``, ``0B``), or None."""
    match = _SIZE.match(text.replace(",", ""))
    if match is None:
        return None
    factor = _UNITS.get(match.group(2).lower())
    if factor is None:
        return None
    return int(float(match.group(1)) * factor)


def _pair(text: str) -> tuple[int | None, int | None]:
    first, _, second = text.partition("/")
    return parse_size(first), parse_size(second) if second else None


def _percent(text: str) -> float | None:
    try:
        return float(text.strip().rstrip("%"))
    except ValueError:
        return None


def parse_usage_line(line: str) -> ContainerUsageSample | None:
    """One line of the ``stats`` template, or None when it is not one."""
    parts = line.split("\t")
    if len(parts) != len(_FIELDS):
        return None
    _id, name, cpu, memory, network, disk = (part.strip() for part in parts)
    cpu_percent = _percent(cpu)
    used, limit = _pair(memory)
    received, sent = _pair(network)
    read, written = _pair(disk)
    if not name or cpu_percent is None or used is None:
        # A container that is starting or stopping reports "--".
        return None
    return ContainerUsageSample(
        container=name.lstrip("/"),
        cpu_percent=cpu_percent,
        memory_bytes=used,
        memory_limit_bytes=limit or None,
        net_rx_bytes=received or 0,
        net_tx_bytes=sent or 0,
        disk_read_bytes=read or 0,
        disk_write_bytes=written or 0,
    )


def read_usage(binary: str, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
    """Ask ``binary`` (docker or podman) once for what ``containers`` use."""
    if not containers:
        return []
    try:
        result = subprocess.run(
            [binary, "stats", "--no-stream", "--format", _TEMPLATE, *containers],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0 and not result.stdout.strip():
        return None
    samples = (parse_usage_line(line) for line in result.stdout.splitlines())
    return [sample for sample in samples if sample is not None]


_CAPACITY_TEMPLATES = {
    "docker": "{{.NCPU}} {{.MemTotal}}",
    "podman": "{{.Host.CPUs}} {{.Host.MemTotal}}",
}


def read_capacity(binary: str) -> RuntimeCapacity | None:
    """Ask ``binary`` how many CPUs and how much memory its containers share."""
    template = _CAPACITY_TEMPLATES.get(binary)
    if template is None:
        return None
    try:
        result = subprocess.run(
            [binary, "info", "--format", template],
            capture_output=True,
            text=True,
            check=False,
            timeout=_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    parts = result.stdout.split()
    if result.returncode != 0 or len(parts) != 2:
        return None
    try:
        cpus, memory = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    return RuntimeCapacity(cpus=cpus, memory_bytes=memory) if cpus > 0 and memory > 0 else None
