"""Shared entry-point scanning helper used across plugin discovery and the CLI."""

from __future__ import annotations

from functools import cache
from importlib.metadata import EntryPoint

from phlo.installed_packages import entry_points


@cache
def entry_points_for_group(group: str) -> tuple[EntryPoint, ...]:
    """Return a group's entry points as this process first saw them, until a refresh."""
    return tuple(entry_points(group=group))
