"""Alerts for a computer that runs short of memory or disk.

The helper on the host keeps how the computer is doing in the project's folder
(:mod:`phlo.hostjobs.health`), so whoever sends the alerts reads it there.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.capabilities.alerts import AlertEvent
from phlo.hostjobs.health import Health, HealthMark, Machine, last_health

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

# The helper reads every five minutes. Something older says nothing about now.
_STILL_TRUE = timedelta(minutes=15)
# A large question can need all the memory for a moment. A disk stays full.
_MEMORY_FOR = timedelta(minutes=5)
# So that a computer on the edge does not send one message after the other.
_FINE_FOR = timedelta(minutes=30)

_MACHINES = {"computer": "the lakehouse's computer", "containers": "the containers' machine"}
_DISKS = {"project": "the lakehouse's disk", "containers": "the containers' disk"}


@dataclass(frozen=True)
class _Part:
    """Memory or a disk of one machine."""

    key: str
    # As in "Little memory is left on the computer".
    title: str
    message: str
    recovered: str
    mark: HealthMark
    waits: timedelta


# Memory and disks are sold in different gigabytes, and the page counts each in its own.
_MEMORY_GB, _DISK_GB = 1024**3, 1000**3


def _of(left: int, total: int, gb: int) -> str:
    return f"{left / gb:.1f} GB of {total / gb:.1f} GB is left."


def _memory(machine: Machine) -> Iterator[_Part]:
    total, used = machine.memory.total_bytes, machine.memory.used_bytes
    if total is None or used is None:
        return
    name = _MACHINES[machine.id]
    yield _Part(
        key=f"memory:{machine.id}",
        title=f"Little memory is left on {name}",
        message=(
            f"{_of(total - used, total, _MEMORY_GB)} The system stops programs when "
            "nothing is. System health in Observatory shows what uses the most."
        ),
        recovered=f"There is enough memory again on {name}",
        mark=machine.memory.mark,
        waits=_MEMORY_FOR,
    )


def _disks(machine: Machine) -> Iterator[_Part]:
    for disk in machine.disks:
        if disk.total_bytes is None or disk.free_bytes is None:
            continue
        name = _DISKS[disk.id]
        yield _Part(
            key=f"disk:{machine.id}:{disk.id}",
            title=f"{name[0].upper()}{name[1:]} is nearly full",
            message=(
                f"{_of(disk.free_bytes, disk.total_bytes, _DISK_GB)} Loads fail when "
                "nothing is. Run `phlo storage show` to see what takes up space."
            ),
            recovered=f"There is enough room again on {name}",
            mark=disk.mark,
            waits=timedelta(),
        )


def _parts(health: Health) -> Iterator[_Part]:
    for machine in health.machines:
        yield from _memory(machine)
        yield from _disks(machine)


def _event(part: _Part, *, recovered: bool) -> AlertEvent:
    return AlertEvent(
        kind="computer_recovered" if recovered else "computer_low",
        key=f"{part.key}:{'recovered' if recovered else part.mark}",
        title=part.recovered if recovered else part.title,
        message=part.recovered + "." if recovered else part.message,
        severity="info" if recovered else "critical" if part.mark == "bad" else "warning",
        subject=part.key,
        details={"incident_key": f"computer:{part.key}"},
    )


def computer_events(
    project_root: Path, state: Mapping[str, Any]
) -> tuple[list[AlertEvent], dict[str, Any]]:
    """One event when little is left, one when it gets worse, and one when it is fine again."""
    health = last_health(project_root)
    known: dict[str, dict[str, Any]] = dict(state.get("short") or {})
    if health is None or datetime.now(UTC) - health.seen_at > _STILL_TRUE:
        return [], {"short": known}
    parts = list(_parts(health))
    here = {part.key for part in parts}
    # What cannot be read now may still be short.
    short = {key: entry for key, entry in known.items() if key not in here}
    now, events = health.seen_at, []
    for part in parts:
        before = known.get(part.key)
        if part.mark in ("warn", "bad"):
            entry = {
                "since": before["since"] if before else now.isoformat(),
                "last": now.isoformat(),
                "said": before["said"] if before else None,
            }
            lasts = now - datetime.fromisoformat(entry["since"]) >= part.waits
            worse = part.mark == "bad" and entry["said"] == "warn"
            if lasts and (entry["said"] is None or worse):
                events.append(_event(part, recovered=False))
                entry["said"] = part.mark
            short[part.key] = entry
        elif before and before["said"]:
            if now - datetime.fromisoformat(before["last"]) < _FINE_FOR:
                short[part.key] = before
            else:
                events.append(_event(part, recovered=True))
    return events, {"short": short}
