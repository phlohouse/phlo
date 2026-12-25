"""The services of a stack without containers, for the monitor.

Each service is a process with a group of its own. This answers the questions
that :class:`~phlo.monitor.services.ServiceMonitor` asks a container runtime.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from phlo.hostjobs.processes import Process, list_processes, service_processes
from phlo.hostjobs.usage import Processors, ServiceUsage, service_usage
from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.container_usage import ContainerUsageSample, RuntimeCapacity
from phlo.plugins.compose.native import read_native_state

_LOGS = Path(".phlo") / "native-logs"
_READ_FROM_THE_END = 256 * 1024


class ProcessRuntime:
    """What the project's processes are and what they use."""

    def __init__(self, root: Path) -> None:
        """Watch the processes of the project at ``root``."""
        self._root = root
        self._processors = Processors()

    def project_container_details(self, _project_name: str) -> list[ContainerDetail]:
        """Every service that was started, also one that is gone since."""
        state = read_native_state(self._root)
        return [
            ContainerDetail(
                service=service,
                name=service,
                container_id=str(state.get(service, {}).get("pid") or ""),
                hostname="",
                status="running" if running else "exited",
                started_at=_started(state.get(service, {}).get("started_at")),
                finished_at="",
                exit_code=None,
                out_of_memory=False,
                restart_count=0,
                memory_limit=None,
            )
            for service, running in service_processes(self._root).items()
        ]

    def container_usage(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        """What each service's group of processes uses. Nobody counts the network by process."""
        listed = list_processes()
        used = {one.service: one for one in service_usage(self._root, self._processors, listed)}
        state = read_native_state(self._root)
        return [
            self._sample(used[name], state.get(name, {}).get("pid"), listed)
            for name in containers
            if name in used
        ]

    @staticmethod
    def _sample(one: ServiceUsage, group: object, listed: list[Process]) -> ContainerUsageSample:
        disk = [_disk(process.pid) for process in listed if process.group == group]
        known = [item for item in disk if item is not None]
        return ContainerUsageSample(
            container=one.service,
            cpu_percent=one.cpu_percent or 0.0,
            memory_bytes=one.memory_bytes or 0,
            memory_limit_bytes=None,
            net_rx_bytes=None,
            net_tx_bytes=None,
            disk_read_bytes=sum(read for read, _ in known) if known else None,
            disk_write_bytes=sum(written for _, written in known) if known else None,
        )

    def runtime_capacity(self) -> RuntimeCapacity | None:
        """What this computer has."""
        with contextlib.suppress(AttributeError, OSError, ValueError):
            memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
            return RuntimeCapacity(cpus=os.cpu_count() or 1, memory_bytes=memory)
        return None

    def last_output(self, service: str, limit: int) -> list[str]:
        """The last lines the service wrote."""
        path = self._root / _LOGS / f"{service}.log"
        if service not in service_processes(self._root) or not path.is_file():
            return []
        with path.open("rb") as file:
            file.seek(max(0, path.stat().st_size - _READ_FROM_THE_END))
            return file.read().decode("utf-8", errors="replace").splitlines()[-limit:]


def _started(at: object) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat() if isinstance(at, (int, float)) else ""


def _disk(pid: int) -> tuple[int, int] | None:
    """Bytes a process read and wrote, where the system says so (Linux)."""
    with contextlib.suppress(OSError, ValueError, KeyError):
        lines = Path(f"/proc/{pid}/io").read_text("utf-8").splitlines()
        counts = dict(line.split(": ") for line in lines)
        return int(counts["read_bytes"]), int(counts["write_bytes"])
    return None
