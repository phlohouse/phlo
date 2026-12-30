"""Collect installed packages' project state paths and label services with them.

See :mod:`phlo.plugins.base.project_state` for the contract. A contributor
that fails or returns a path outside the project is a hard error, so a backup
never silently leaves a package's state behind.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.installed_packages import entry_points
from phlo.plugins.base.project_state import (
    PROJECT_STATE_ENTRY_POINT_GROUP,
    STATE_LABEL,
    validate_state_path,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# Compose volume sources that mean "the whole project" from .phlo/.
_PROJECT_SOURCES = frozenset({"..", "../", "${PWD}/..", "./.."})


def project_state_paths(project_root: Path) -> list[str]:
    """Return the project-relative state paths the installed packages declare, sorted."""
    found: set[str] = set()
    for entry_point in sorted(
        entry_points(group=PROJECT_STATE_ENTRY_POINT_GROUP), key=lambda item: item.name
    ):
        try:
            paths = list(entry_point.load()(project_root) or ())
        except Exception as exc:
            raise ValueError(
                f"project state contribution {entry_point.name!r} ({entry_point.value}) "
                f"failed: {exc}"
            ) from exc
        found.update(validate_state_path(path) for path in paths)
    return sorted(found)


def mounts_project(config: dict[str, Any]) -> bool:
    """Return whether a rendered service mounts the whole project read-write."""
    for volume in config.get("volumes") or ():
        if isinstance(volume, str):
            parts = volume.split(":")
            if parts[0] in _PROJECT_SOURCES and not (
                len(parts) > 2 and "ro" in parts[2].split(",")
            ):
                return True
        elif (
            isinstance(volume, dict)
            and volume.get("type", "bind") == "bind"
            and str(volume.get("source")) in _PROJECT_SOURCES
            and not volume.get("read_only")
        ):
            return True
    return False


def apply_state_label(config: dict[str, Any], paths: Sequence[str]) -> None:
    """Record project state paths on a service that mounts the project."""
    if not paths or not mounts_project(config):
        return
    labels = config.get("labels")
    value = ",".join(paths)
    if isinstance(labels, list):
        config["labels"] = [
            *(item for item in labels if not str(item).startswith(f"{STATE_LABEL}=")),
            f"{STATE_LABEL}={value}",
        ]
    else:
        config["labels"] = {**(labels or {}), STATE_LABEL: value}


__all__ = ["apply_state_label", "mounts_project", "project_state_paths"]
