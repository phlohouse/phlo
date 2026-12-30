"""Names, versions and entry points of the installed packages, read quickly.

``Distribution.metadata`` parses a package's complete description each time it is read,
which takes about a second for every installed package together. ``entry_points`` scans
every package on each call. One `phlo services` command does both many times.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def _name_and_version(distribution: metadata.Distribution) -> tuple[str, str] | None:
    """Return the two header fields, or None for a package that states no name."""
    text = distribution.read_text("METADATA") or distribution.read_text("PKG-INFO") or ""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if not line or {"name", "version"} <= fields.keys():
            break  # A blank line ends the headers.
        key, separator, value = line.partition(":")
        if separator and key.lower() in {"name", "version"}:
            fields.setdefault(key.lower(), value.strip())
    name = fields.get("name")
    return (name, fields.get("version", "")) if name else None


def installed_packages() -> dict[str, str]:
    """Return the version of every installed package; the copy that Python imports wins."""
    packages: dict[str, str] = {}
    for distribution in metadata.distributions():
        found = _name_and_version(distribution)
        if found:
            packages.setdefault(*found)
    return packages


def installed_phlo_packages() -> dict[str, str]:
    """Return phlo and its own packages with their versions, sorted by name."""

    def ours() -> Iterator[tuple[str, str]]:
        for name, version in installed_packages().items():
            if name.lower() == "phlo" or name.lower().startswith("phlo-"):
                yield name, version

    return dict(sorted(ours()))


def _import_path_state() -> tuple[tuple[str, int], ...]:
    """Describe the import path; installing or removing a package changes a directory's time."""
    state: list[tuple[str, int]] = []
    for entry in sys.path:
        try:
            state.append((entry, Path(entry or ".").stat().st_mtime_ns))
        except OSError:
            state.append((entry, 0))
    return tuple(state)


@lru_cache(maxsize=1)
def _scan(
    scan: Callable[[], metadata.EntryPoints], _state: tuple[tuple[str, int], ...]
) -> metadata.EntryPoints:
    return scan()


def entry_points(*, group: str) -> metadata.EntryPoints:
    """Return a group's entry points, scanning again only after a package was installed."""
    return _scan(metadata.entry_points, _import_path_state()).select(group=group)
