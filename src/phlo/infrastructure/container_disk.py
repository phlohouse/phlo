"""What a container runtime keeps on this computer's disk.

A runtime that can say it implements :class:`ContainerDisk`. Callers ask for
the capability and leave out what a runtime does not answer; they never guess
from the runtime's name.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from phlo.infrastructure.container_usage import parse_size

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

# The runtime adds up every volume's files for this, which is slow on a busy disk.
_TIMEOUT_SECONDS = 120.0


@dataclass(frozen=True)
class SharedUse:
    """Something every project on this computer shares, and what of it nothing uses now."""

    bytes: int
    unused_bytes: int
    # Deletes the unused part, for someone who wants to.
    command: str


@dataclass(frozen=True)
class DiskUse:
    """The runtime's share of the disk. ``volumes`` is None when it cannot size them."""

    volumes: dict[str, int] | None = field(default_factory=dict)
    images: SharedUse | None = None
    build_cache: SharedUse | None = None


@runtime_checkable
class ContainerDisk(Protocol):
    """A runtime that can say what it keeps on disk."""

    def disk_use(self, project_name: str) -> DiskUse | None:
        """A project's volumes and what all projects share; None when it did not answer."""


def _documents(command: Sequence[str]) -> Iterator[Any]:
    """The JSON a runtime wrote: one document, or one on every line."""
    result = subprocess.run(
        [*command], capture_output=True, text=True, check=False, timeout=_TIMEOUT_SECONDS
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip())
    try:
        whole = json.loads(result.stdout)
    except ValueError:
        yield from (json.loads(line) for line in result.stdout.splitlines() if line.strip())
        return
    yield from whole if isinstance(whole, list) else [whole]


def _bytes(row: dict[str, Any], name: str) -> int:
    if isinstance(raw := row.get(f"Raw{name}"), int):
        return raw
    # "10.9GB (36%)"
    return parse_size(str(row.get(name) or "0B").split("(")[0].strip()) or 0


def _shared(row: dict[str, Any] | None, command: str) -> SharedUse | None:
    if row is None:
        return None
    return SharedUse(
        bytes=_bytes(row, "Size"), unused_bytes=_bytes(row, "Reclaimable"), command=command
    )


def _project_volumes(binary: str, project_name: str) -> dict[str, int]:
    volumes = _documents([binary, "system", "df", "-v", "--format", "{{json .Volumes}}"])
    label = f"com.docker.compose.project={project_name}"
    return {
        str(volume["Name"]): parse_size(str(volume.get("Size") or "")) or 0
        for volume in volumes
        if label in str(volume.get("Labels") or "").split(",")
    }


def read_disk_use(binary: str, project_name: str, *, sizes_volumes: bool) -> DiskUse | None:
    """Ask ``binary`` what it keeps; ``sizes_volumes`` is whether it can size each volume."""
    try:
        kinds = {
            str(row.get("Type")): row
            for row in _documents([binary, "system", "df", "--format", "json"])
        }
        volumes = _project_volumes(binary, project_name) if sizes_volumes else None
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None
    return DiskUse(
        volumes=volumes,
        images=_shared(kinds.get("Images"), f"{binary} image prune --all"),
        build_cache=_shared(kinds.get("Build Cache"), f"{binary} builder prune"),
    )
