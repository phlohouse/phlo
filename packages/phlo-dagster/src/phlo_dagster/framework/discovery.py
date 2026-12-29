"""Import user pipeline modules before handing them to definitions assembly.

Import failures report every broken module and prevent a partial graph from
loading. Definitions conversion and plugin lifecycle belong to ``assembly``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from phlo.config.env import resolve_project_root
from phlo.logging import get_logger
from phlo.orchestrators.pipelines import import_pipeline_modules
from phlo.project_layout import refuse_old_layout

from phlo_dagster.framework import assembly
from phlo_dagster.settings import get_settings

logger = get_logger(__name__)


def discover_user_pipelines(
    domains_path: Path | str,
    clear_registries: bool = False,
) -> Any:
    """Import pipeline modules and build orchestrator definitions from them.

    Imports every module under ``domains_path`` (which registers
    capability specs), then builds definitions via the active adapter.
    Raises ValueError when the path is not a directory.
    """
    domains_path = Path(domains_path)

    if clear_registries:
        assembly.clear_pipeline_registries()

    if not domains_path.exists():
        refuse_old_layout(domains_path.parent)
        logger.warning(
            "Pipelines directory not found: %s. No user pipelines will be loaded.",
            domains_path,
        )
        imported_modules: list[Any] = []
    elif not domains_path.is_dir():
        raise ValueError(f"Pipelines path must be a directory, got: {domains_path}")
    else:
        logger.debug("discovering_user_pipelines", domains_path=str(domains_path))
        parent_dir = domains_path.parent.resolve()
        if str(parent_dir) not in sys.path:
            sys.path.insert(0, str(parent_dir))
            logger.debug("added_parent_dir_to_python_path", parent_dir=str(parent_dir))
        imported_modules = _import_pipeline_modules(domains_path)
        logger.info(
            "imported_pipeline_modules",
            module_count=len(imported_modules),
            domains_path=str(domains_path),
        )

    return assembly.build_pipeline_definitions(imported_modules)


def _import_pipeline_modules(domains_path: Path) -> list[Any]:
    """Import every pipeline module or raise diagnostics for all import failures."""
    return import_pipeline_modules(domains_path)


def get_domains_path_from_config() -> Path:
    """Return the configured pipelines folder of the project.

    A relative setting counts from the project's root, since a command in a
    container starts in a folder of the image.

    Example:
        ```python
        domains_path = get_domains_path_from_config()
        defs = discover_user_pipelines(domains_path)
        ```
    """
    return resolve_project_root() / get_settings().domains_path
