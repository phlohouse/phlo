"""dbt project discovery for auto-wiring.

This module provides utilities for automatically discovering dbt projects
within the workspace. It searches common locations and environment variables
to locate dbt_project.yml files, enabling zero-configuration setup in many cases.

Example:
    >>> from phlo_dbt.discovery import find_dbt_projects, get_dbt_project_dir
    >>>
    >>> # Find all dbt projects in workspace
    >>> projects = find_dbt_projects()
    >>> for project in projects:
    ...     print(f"Found: {project}")
    >>>
    >>> # Get the primary project directory
    >>> project_dir = get_dbt_project_dir()
    >>> print(f"Using: {project_dir}")

"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from phlo.logging import get_logger, setup_logging
from phlo.yaml_reader import load_yaml
from yaml import YAMLError

logger = get_logger(__name__)

DEFAULT_DBT_PROJECT_DIR = Path("workflows/transforms/dbt")
DEFAULT_SEARCH_PATHS = [str(DEFAULT_DBT_PROJECT_DIR)]


def find_dbt_projects(
    root_dir: str | Path | None = None,
    search_paths: list[str] | None = None,
) -> list[Path]:
    """Discover dbt projects in the workspace.

    Searches for dbt_project.yml files in specified paths relative to the root
    directory. Returns paths to directories containing valid dbt projects.

    Example:
        >>> # Find projects in default locations
        >>> projects = find_dbt_projects()
        >>> print(projects)
        [PosixPath('workflows/transforms/dbt')]
        >>>
        >>> # Search custom locations
        >>> projects = find_dbt_projects(
        ...     root_dir="/custom/path",
        ...     search_paths=["analytics/dbt", "data/transforms"]
        ... )

    """
    root_dir = Path.cwd() if root_dir is None else Path(root_dir)

    discovered: list[Path] = []
    seen: set[Path] = set()

    for search_path in search_paths or DEFAULT_SEARCH_PATHS:
        candidate = root_dir / search_path / "dbt_project.yml"
        if candidate.exists() and candidate.parent not in seen:
            seen.add(candidate.parent)
            discovered.append(candidate.parent)
            logger.info("Discovered dbt project: %s", candidate.parent)

    # Explicit search paths disable this scan: callers that narrow the search
    # opt out of the full workflows walk, which can be slow on large trees.
    if search_paths is None:
        workflows_root = root_dir / "workflows"
        if workflows_root.exists():
            # Canonical ordering policy: shallowest path wins, then
            # alphabetical. Settings auto-discovery must reuse this rule so
            # both paths agree on which project is "first" in nested layouts.
            for candidate in sorted(
                workflows_root.rglob("dbt_project.yml"),
                key=lambda path: (len(path.parent.parts), str(path.parent)),
            ):
                if candidate.parent not in seen:
                    seen.add(candidate.parent)
                    discovered.append(candidate.parent)
                    logger.info("Discovered dbt project: %s", candidate.parent)

    return discovered


def read_dbt_project_name(project_dir: str | Path) -> str:
    """Read the dbt project name from dbt_project.yml.

    Falls back to the directory name when the file is missing or malformed.
    Shared by settings, asset building, and runtime config so the project
    name means the same thing everywhere.
    """
    project_path = Path(project_dir)
    project_file = project_path / "dbt_project.yml"
    if not project_file.exists():
        return project_path.name
    try:
        payload = load_yaml(project_file.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - a malformed project file falls back to the dir name
        return project_path.name
    name = payload.get("name") if isinstance(payload, Mapping) else None
    if isinstance(name, str) and name:
        return name
    return project_path.name


def model_folders(project_dir: Path) -> list[Path]:
    """The folders a dbt project keeps its models in (``model-paths``)."""
    return _folders(project_dir, {"model-paths": "models"})


def resource_folders(project_dir: Path) -> list[Path]:
    """Every folder with files that dbt reads when it parses the project."""
    return _folders(
        project_dir,
        {
            "model-paths": "models",
            "macro-paths": "macros",
            "seed-paths": "seeds",
            "snapshot-paths": "snapshots",
            "test-paths": "tests",
            "analysis-paths": "analyses",
        },
    )


def _folders(project_dir: Path, defaults: Mapping[str, str]) -> list[Path]:
    try:
        payload = load_yaml((project_dir / "dbt_project.yml").read_text(encoding="utf-8"))
    except (OSError, ValueError, YAMLError):
        return []
    folders: list[Path] = []
    for setting, default in defaults.items():
        named = payload.get(setting) if isinstance(payload, Mapping) else None
        paths = named if isinstance(named, list) else [default]
        folders.extend(project_dir / path for path in paths if isinstance(path, str))
    return folders


def get_dbt_project_dir() -> Path:
    """Get the dbt project directory, auto-discovering if not explicitly set.

    Resolves the dbt project directory using a priority system:
    1. DBT_PROJECT_DIR environment variable
    2. Auto-discovered project in workspace
    3. Default: workflows/transforms/dbt

    Example:
        >>> # With environment variable set
        >>> import os
        >>> os.environ["DBT_PROJECT_DIR"] = "/custom/dbt"
        >>> project_dir = get_dbt_project_dir()
        >>> print(project_dir)
        PosixPath('/custom/dbt')
        >>>
        >>> # With auto-discovery
        >>> project_dir = get_dbt_project_dir()
        >>> # Returns first discovered project or default path

    """
    # Check explicit environment variable
    env_path = os.environ.get("DBT_PROJECT_DIR")
    if env_path:
        return Path(env_path)

    # Auto-discover
    projects = find_dbt_projects()
    if projects:
        return projects[0]

    # Fall back to default
    return DEFAULT_DBT_PROJECT_DIR


if __name__ == "__main__":
    setup_logging()
    projects = find_dbt_projects()
    logger.info("Discovered %s dbt projects:", len(projects))
    for project in projects:
        logger.info("  - %s", project)
