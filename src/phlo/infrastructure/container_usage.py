"""What a project's containers use of the machine right now.

A runtime that can say how much CPU, memory, network and disk each container
uses implements :class:`ContainerUsage`. Callers ask for the capability and
say plainly when a runtime does not have it; they never guess from the
runtime's name.

Docker and Podman both answer ``stats --no-stream`` with the same Go
template fields, so one template is read for both. Network and disk are
running totals; a caller turns two samples into a rate.

A one-off ``stats --no-stream`` takes the runtime about two seconds, since it
measures CPU over an interval. A runtime that can also keep ``stats`` running
implements :class:`ContainerUsageStream`; :class:`UsageStream` reads that
command and always holds each container's latest sample, so a caller that
looks every second sees readings at most a second old.
"""

from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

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
    The network and disk figures are totals since the container started, and
    None where the runtime does not count them.
    """

    container: str
    cpu_percent: float
    memory_bytes: int
    memory_limit_bytes: int | None
    net_rx_bytes: int | None
    net_tx_bytes: int | None
    disk_read_bytes: int | None
    disk_write_bytes: int | None


@runtime_checkable
class ContainerUsage(Protocol):
    """A runtime that can say what its containers use of the machine."""

    def container_usage(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        """One sample per named running container, or None when the runtime did not answer."""

    def runtime_capacity(self) -> RuntimeCapacity | None:
        """The CPUs and memory the runtime's containers share, or None when it did not answer."""


@runtime_checkable
class ContainerUsageStream(Protocol):
    """A runtime that can keep reporting what its containers use."""

    def usage_stream_command(self) -> list[str]:
        """Command that writes one ``stats`` template line per running container, repeatedly."""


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
        net_rx_bytes=received,
        net_tx_bytes=sent,
        disk_read_bytes=read,
        disk_write_bytes=written,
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


def stream_command(binary: str, *extra: str) -> list[str]:
    """The kept-running ``stats`` command for every running container, in the shared template."""
    return [binary, "stats", "--format", _TEMPLATE, *extra]


# The cursor and erase codes a runtime writes between refreshes of ``stats``.
_TERMINAL_CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# A sample older than this is from a container the stream no longer reports.
STREAM_MAX_AGE_SECONDS = 5.0
STREAM_RESTART_SECONDS = 10.0


class UsageStream:
    """Keeps a runtime's ``stats`` running and holds each container's latest sample."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._clock = clock
        self._command = list(command)
        self._popen = popen
        self._latest: dict[str, tuple[float, ContainerUsageSample]] = {}
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._started = clock()
        self._start()

    def _start(self) -> None:
        self._started = self._clock()
        try:
            self._process = self._popen(
                self._command,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                text=True,
                errors="replace",
            )
        except OSError:
            self._process = None
            return
        threading.Thread(target=self._read, args=(self._process,), daemon=True).start()

    def revive(self) -> None:
        """Start ``stats`` again if it stopped (the runtime restarted, or was not up yet).

        Tried at most every ``STREAM_RESTART_SECONDS``, so a runtime that keeps
        refusing is not asked every second.
        """
        if self.alive or self._clock() - self._started < STREAM_RESTART_SECONDS:
            return
        self._start()

    def _read(self, process: subprocess.Popen[str]) -> None:
        if process.stdout is None:
            return
        for line in process.stdout:
            sample = parse_usage_line(_TERMINAL_CODES.sub("", line).rstrip("\n"))
            if sample is not None:
                with self._lock:
                    self._latest[sample.container] = (self._clock(), sample)

    @property
    def alive(self) -> bool:
        """Whether the runtime is still reporting."""
        return self._process is not None and self._process.poll() is None

    def latest(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        """The newest sample of each named container, or None once the stream has stopped."""
        if not self.alive:
            return None
        oldest = self._clock() - STREAM_MAX_AGE_SECONDS
        with self._lock:
            found = (self._latest.get(name) for name in containers)
            return [sample for at, sample in (f for f in found if f) if at >= oldest]

    def close(self) -> None:
        """Stop the runtime's ``stats``."""
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._process.kill()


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
