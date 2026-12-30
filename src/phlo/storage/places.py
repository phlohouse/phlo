"""What else takes up the disk: services' data, backups, logs, and the container runtime."""

from __future__ import annotations

import os
import shutil
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.hostjobs.health import disk_mark
from phlo.infrastructure.container_disk import ContainerDisk, DiskUse, SharedUse
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Collection

    from phlo.infrastructure.container_backend import ContainerBackend

# A service that keeps less than this only has its settings, which phlo wrote.
_WORTH_A_LINE = 1_000_000
_OTHER = ("other", "Everything else phlo keeps")

# What the folders phlo keeps in .phlo are for. Folders of services are found by name.
_FOLDERS = {
    "backups": ("backups", "Backups"),
    "upgrade-backups": ("upgrades", "Kept from upgrades"),
    "upgrades": ("upgrades", "Kept from upgrades"),
    "logs": ("history", "Logs and run history"),
    "native-logs": ("history", "Logs and run history"),
    "runs": ("history", "Logs and run history"),
    "audit": ("history", "Logs and run history"),
    "host-jobs": ("history", "Logs and run history"),
}


def size_text(size: int) -> str:
    """Bytes as a person reads them."""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"


def folder_bytes(path: Path) -> int:
    """Bytes of everything in ``path``; links are not followed."""
    if path.is_symlink() or not path.is_dir():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for folder, _folders, files in os.walk(path):
        for name in files:
            try:
                total += (Path(folder) / name).lstat().st_size
            except OSError:
                continue
    return total


def disk(path: Path) -> dict[str, Any]:
    """How large the disk that holds ``path`` is, what is left of it, and whether that is enough."""
    total, _used, free = shutil.disk_usage(path)
    return {"total_bytes": total, "free_bytes": free, "mark": disk_mark(free, total)}


def volume_users(phlo_dir: Path) -> dict[str, list[str]]:
    """Compose's name of each volume, and the services that use it.

    The first is the one whose data it holds.

    A volume can have helpers that only prepare it, so the service it is named
    after comes first, and then one that keeps running.
    """
    try:
        text = (phlo_dir / "docker-compose.yml").read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    claims: dict[str, set[tuple[tuple[int, bool], str]]] = defaultdict(set)
    for service, definition in ((load_yaml(text) or {}).get("services") or {}).items():
        for mount in definition.get("volumes") or []:
            source = mount.get("source") if isinstance(mount, dict) else mount.split(":")[0]
            if source and not str(source).startswith((".", "/", "~", "$")):
                named = len(service) if str(source).startswith(f"{service}-") else 0
                lasting = definition.get("restart") not in (None, "no", False)
                claims[str(source)].add(((named, lasting), service))
    return {
        volume: [service for _rank, service in sorted(found, reverse=True)]
        for volume, found in claims.items()
    }


class _Places:
    """Adds parts up under one name each."""

    def __init__(self) -> None:
        self._parts: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    def add(self, kind: str, title: str, part: str, size: int) -> None:
        if size:
            self._parts[kind, title].append({"name": part, "bytes": size})

    def listed(self) -> list[dict[str, Any]]:
        for key, parts in list(self._parts.items()):
            if key[0] == "service" and sum(part["bytes"] for part in parts) < _WORTH_A_LINE:
                self._parts[_OTHER].extend(self._parts.pop(key))
        return [
            {
                "id": f"{kind}:{title}",
                "kind": kind,
                "title": title,
                "bytes": sum(part["bytes"] for part in parts),
                "parts": sorted(parts, key=lambda part: -part["bytes"]),
                "unused_bytes": None,
                "command": None,
                "runs": None,
            }
            for (kind, title), parts in self._parts.items()
        ]


def _shared(name: str, title: str, use: SharedUse | None) -> list[dict[str, Any]]:
    if use is None or not use.bytes:
        return []
    return [
        {
            "id": f"computer:{name}",
            "kind": "computer",
            "title": title,
            "bytes": use.bytes,
            "parts": [],
            "unused_bytes": use.unused_bytes,
            "command": f"phlo storage clear computer:{name}",
            "runs": use.command,
        }
    ]


def places(
    root: Path, *, project_name: str, services: Collection[str], runtime: ContainerBackend | None
) -> dict[str, Any]:
    """Everything beside the tables that takes up this computer's disk, largest first.

    ``services`` are the names of services there can be: a folder in ``.phlo``
    with such a name holds that service's data. ``runtime`` is the container
    backend, or None for a project with nothing in a container.
    """
    phlo_dir = root / ".phlo"
    found = _Places()
    for entry in sorted(phlo_dir.iterdir()) if phlo_dir.is_dir() else []:
        kind, title = _FOLDERS.get(entry.name) or (
            ("service", entry.name) if entry.name in services else _OTHER
        )
        found.add(kind, title, f".phlo/{entry.name}", folder_bytes(entry))
    problems: list[str] = []
    use: DiskUse | None = None
    if runtime is not None:
        use = runtime.disk_use(project_name) if isinstance(runtime, ContainerDisk) else None
        if use is None or use.volumes is None:
            problems.append("The container runtime could not say how large each service's data is.")
        volumes = (use.volumes if use else None) or {}
        users = volume_users(phlo_dir)
        for volume, size in volumes.items():
            key = volume.removeprefix(f"{project_name}_")
            owner = users[key][0] if key in users else None
            found.add(*(("service", owner) if owner else ("leftover", key)), volume, size)
    listed = found.listed()
    for place in listed:
        if runtime is not None and place["kind"] == "leftover":
            place["command"] = f"phlo storage clear {place['id']}"
            place["runs"] = f"{runtime.name} volume rm {place['parts'][0]['name']}"
    if use is not None:
        listed += _shared("images", "Container images", use.images)
        listed += _shared("build-cache", "Build cache", use.build_cache)
    return {
        "disk": disk(root),
        "places": sorted(listed, key=lambda place: (-place["bytes"], place["title"])),
        "problems": problems,
    }
