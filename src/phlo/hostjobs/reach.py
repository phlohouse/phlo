"""Whether only the lakehouse's own computer can reach the lakehouse.

A page may turn on terminals or show a password only then, because everyone who can open
it is already at that computer. This looks at where the running services listen, not at
what the settings say. When it cannot tell, it says so, and nothing is handed out.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import struct
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.config.project import runs_without_containers
from phlo.hostjobs.processes import list_processes, service_processes
from phlo.infrastructure.container_activity import ContainerActivity
from phlo.infrastructure.container_backend import select_project_container_backend
from phlo.infrastructure.utils import get_project_name
from phlo.plugins.compose import beside_processes
from phlo.plugins.compose.native import read_native_state

if TYPE_CHECKING:
    from collections.abc import Collection

UNKNOWN = "phlo cannot tell whether other computers can open it."
_LISTENS = "0A"
_SOCKET = re.compile(r"socket:\[(\d+)\]")


class _Unknown(Exception):
    """Something that has to be known cannot be."""


def is_this_computer(host: str) -> bool:
    """Whether this address or name can only mean the computer that uses it."""
    name = host.strip("[]").lower().rstrip(".")
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return name == "localhost" or name.endswith(".localhost")
    mapped = getattr(address, "ipv4_mapped", None)
    return (mapped or address).is_loopback


def why_others_can(root: Path) -> str | None:
    """Why someone at another computer may be able to open it, or None when nobody can."""
    try:
        services = _processes(root)
        if not runs_without_containers(root):
            containers = _containers()
            if not containers:
                raise _Unknown
            services |= containers
        elif beside_processes.rendered(root):
            # Its tools may all be stopped.
            services |= _containers()
    except (_Unknown, OSError, ValueError, subprocess.SubprocessError):
        return UNKNOWN
    if not services:
        return UNKNOWN
    if reached := sorted(name for name, others in services.items() if others):
        return f"Other computers can reach {', '.join(reached)}."
    return None


def _containers() -> dict[str, bool]:
    """Each running container that others can reach, or that nobody else can."""
    backend = select_project_container_backend()
    if not isinstance(backend, ContainerActivity):
        raise _Unknown
    # Raises when the engine does not answer; the details would only be empty.
    listed = backend.list_project_containers(get_project_name())
    found: dict[str, bool] = {}
    running = [
        one
        for one in backend.project_container_details(get_project_name())
        if one.status == "running"
    ]
    if listed and not running:
        raise _Unknown
    for one in running:
        found[one.service] = found.get(one.service, False) or one.open_to_others
    return found


def _processes(root: Path) -> dict[str, bool]:
    """The same for each service that is a process with a group of its own."""
    running = [name for name, runs in service_processes(root).items() if runs]
    if not running:
        return {}
    state, listed = read_native_state(root), list_processes()
    found = {}
    for name in running:
        group = state[name]["pid"]
        members = [process.pid for process in listed if process.group == group]
        if not members:
            raise _Unknown
        found[name] = not all(map(is_this_computer, _listening(members)))
    return found


def _listening(processes: Collection[int]) -> set[str]:
    """The addresses at which these processes take connections."""
    if Path("/proc/net/tcp").exists():
        return _listening_on_linux(processes)
    # macOS has it, and phlo has no other way to ask there.
    asked = subprocess.run(
        ["lsof", "-nP", "-a", "-p", ",".join(map(str, processes)), "-iTCP", "-sTCP:LISTEN", "-Fn"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    # It also ends with 1 when it finds nothing, but then it has nothing to say about it.
    if asked.returncode and asked.stderr.strip():
        raise _Unknown
    lines = asked.stdout.splitlines()
    return {line[1:].rpartition(":")[0] for line in lines if line.startswith("n")}


def _listening_on_linux(processes: Collection[int]) -> set[str]:
    theirs = set()
    for process in processes:
        # One that has ended listens nowhere. One that may not be looked at raises.
        with contextlib.suppress(FileNotFoundError, ProcessLookupError):
            for handle in Path(f"/proc/{process}/fd").iterdir():
                with contextlib.suppress(FileNotFoundError):
                    if held := _SOCKET.fullmatch(str(handle.readlink())):
                        theirs.add(held[1])
    found = set()
    for table in ("tcp", "tcp6"):
        with contextlib.suppress(FileNotFoundError):
            for line in Path(f"/proc/net/{table}").read_text("ascii").splitlines()[1:]:
                _, local, _, state, *_, socket = line.split()[:10]
                if state == _LISTENS and socket in theirs:
                    found.add(_address(local.partition(":")[0]))
    return found


def _address(written: str) -> str:
    """The kernel writes an address as numbers of four bytes in the machine's own order."""
    parts = (int(written[at : at + 8], 16) for at in range(0, len(written), 8))
    return str(ipaddress.ip_address(b"".join(struct.pack("=I", part) for part in parts)))
