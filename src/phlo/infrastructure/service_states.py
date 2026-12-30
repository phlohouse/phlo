"""Whether each service of a stack works, judged from its containers.

One reading of a container says little: a service that keeps crashing is
``running`` most of the time. Its restarts and how long it has been up say
which it is, so they are judged together here, in one place.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.infrastructure.container_activity import ContainerDetail

State = Literal["healthy", "starting", "restarting", "unhealthy", "failed", "stopped", "completed"]

# A service that restarted and has been up for less than this may still be crashing.
_SETTLED_SECONDS = 120.0
# One with a health check that has not passed yet gets longer: it may be slow to start.
_SETTLED_WITH_CHECK_SECONDS = 300.0
# Exit codes of a container that was told to stop (SIGINT, SIGKILL, SIGTERM).
_STOP_CODES = frozenset({130, 137, 143})
_WORST_FIRST: tuple[State, ...] = (
    "failed",
    "restarting",
    "unhealthy",
    "starting",
    "stopped",
    "healthy",
    "completed",
)


@dataclass(frozen=True)
class ServiceState:
    """How one service is, and why in a few words when it is not simply up."""

    service: str
    state: State
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for the recorder's state file."""
        return asdict(self)


def _since(moment: str, now: datetime) -> float | None:
    try:
        started = datetime.fromisoformat(moment[:19]).replace(tzinfo=UTC)
    except ValueError:
        return None
    return (now - started).total_seconds()


def _restarts(detail: ContainerDetail) -> str:
    count = detail.restart_count
    text = f"restarted {count} time{'s' if count != 1 else ''}"
    if detail.out_of_memory:
        return f"{text}, ran out of memory"
    return f"{text}, last exit code {detail.exit_code}" if detail.exit_code else text


def container_state(detail: ContainerDetail, *, now: datetime | None = None) -> ServiceState:
    """Judge one container."""
    if detail.status == "restarting":
        return ServiceState(detail.service, "restarting", _restarts(detail))
    if detail.status == "created":
        return ServiceState(detail.service, "starting")
    if detail.was_stopped:
        return ServiceState(detail.service, "stopped")
    if detail.status != "running":
        if detail.out_of_memory:
            return ServiceState(detail.service, "failed", "ran out of memory")
        if not detail.exit_code:
            return ServiceState(detail.service, "completed")
        if detail.exit_code in _STOP_CODES:
            return ServiceState(detail.service, "stopped")
        return ServiceState(detail.service, "failed", f"exited with code {detail.exit_code}")
    if detail.health == "healthy":
        return ServiceState(detail.service, "healthy")
    if detail.health == "unhealthy":
        return ServiceState(detail.service, "unhealthy", "its health check fails")
    settled = _SETTLED_WITH_CHECK_SECONDS if detail.health else _SETTLED_SECONDS
    up = _since(detail.started_at, now or datetime.now(UTC))
    if detail.restart_count > 0 and up is not None and up < settled:
        return ServiceState(detail.service, "restarting", _restarts(detail))
    return ServiceState(detail.service, "starting" if detail.health else "healthy")


def service_states(
    details: Iterable[ContainerDetail], *, now: datetime | None = None
) -> list[ServiceState]:
    """One state per service: the worst of its containers."""
    worst: dict[str, ServiceState] = {}
    for detail in details:
        found = container_state(detail, now=now)
        known = worst.get(found.service)
        if known is None or _WORST_FIRST.index(found.state) < _WORST_FIRST.index(known.state):
            worst[found.service] = found
    return [worst[name] for name in sorted(worst)]
