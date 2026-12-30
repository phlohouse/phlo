"""Fake sources for the monitor tests."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.container_usage import ContainerUsageSample, RuntimeCapacity

if TYPE_CHECKING:
    from collections.abc import Sequence


def detail(service: str, **changes: Any) -> ContainerDetail:
    base = ContainerDetail(
        service=service,
        name=f"fresh-{service}-1",
        container_id=service,
        hostname=service,
        status="running",
        started_at="2026-12-17T14:00:00.123456789Z",
        finished_at="",
        exit_code=0,
        out_of_memory=False,
        restart_count=0,
        memory_limit=2 * 1024**3,
        health=None,
        ports=(),
    )
    return replace(base, **changes)


class FakeRuntime:
    """A container runtime whose answers the test sets."""

    def __init__(self, details: list[ContainerDetail], *, cpu: float = 10.0) -> None:
        self.details = details
        self.cpu = cpu
        self.traffic = 0
        self.asked: list[Sequence[str]] = []

    def project_container_details(self, project_name: str) -> list[ContainerDetail]:
        return list(self.details)

    def container_usage(self, containers: Sequence[str]) -> list[ContainerUsageSample] | None:
        self.asked.append(list(containers))
        self.traffic += 4000
        return [
            ContainerUsageSample(
                container=name,
                cpu_percent=self.cpu,
                memory_bytes=512 * 1024**2,
                memory_limit_bytes=8 * 1024**3,
                net_rx_bytes=self.traffic,
                net_tx_bytes=0,
                disk_read_bytes=self.traffic * 2,
                disk_write_bytes=0,
            )
            for name in containers
        ]

    def runtime_capacity(self) -> RuntimeCapacity | None:
        return RuntimeCapacity(cpus=4, memory_bytes=16 * 1024**3)

    def project_events(self, *args: object, **kwargs: object) -> list[object]:
        return []

    def container_output(self, *args: object, **kwargs: object) -> list[object]:
        return []

    def watch_events_command(self) -> list[str]:
        return []


class StateOnlyRuntime:
    """A runtime with container state but no usage."""

    def __init__(self, details: list[ContainerDetail]) -> None:
        self.details = details

    def project_container_details(self, project_name: str) -> list[ContainerDetail]:
        return list(self.details)

    def project_events(self, *args: object, **kwargs: object) -> list[object]:
        return []

    def container_output(self, *args: object, **kwargs: object) -> list[object]:
        return []

    def watch_events_command(self) -> list[str]:
        return []
