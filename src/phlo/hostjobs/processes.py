"""The processes of this computer, and which of them are services of a project."""

from __future__ import annotations

import contextlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from phlo.plugins.compose.native import read_native_state


def service_processes(root: Path) -> dict[str, bool]:
    """The services that were started as processes here, and whether each still runs."""
    return {
        name: isinstance(pid := entry.get("pid"), int) and _alive(pid)
        for name, entry in sorted(read_native_state(root).items())
    }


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
