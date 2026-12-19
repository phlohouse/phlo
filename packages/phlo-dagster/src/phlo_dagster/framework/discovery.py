"""Import user workflow modules before handing them to definitions assembly.

Import failures report every broken module and prevent a partial graph from
loading. Definitions conversion and plugin lifecycle belong to ``assembly``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from phlo.logging import get_logger
from phlo.orchestrators.workflows import import_workflow_modules

from phlo_dagster.framework import assembly

logger = get_logger(__name__)


def discover_user_workflows(
    workflows_path: Path | str,
    clear_registries: bool = False,
) -> Any:
    """Import workflow modules and build orchestrator definitions from them.

    Imports every module under ``workflows_path`` (which registers
    capability specs), then builds definitions via the active adapter.
    Raises ValueError when the path is not a directory.
    """
    workflows_path = Path(workflows_path)

    if clear_registries:
        assembly.clear_workflow_registries()

    if not workflows_path.exists():
        logger.warning(
            "Workflows directory not found: %s. No user workflows will be loaded.",
            workflows_path,
        )
        imported_modules: list[Any] = []
    elif not workflows_path.is_dir():
        raise ValueError(f"Workflows path must be a directory, got: {workflows_path}")
    else:
        logger.info("discovering_user_workflows", workflows_path=str(workflows_path))
        parent_dir = workflows_path.parent.resolve()
        if str(parent_dir) not in sys.path:
            sys.path.insert(0, str(parent_dir))
            logger.debug("added_parent_dir_to_python_path", parent_dir=str(parent_dir))
        imported_modules = _import_workflow_modules(workflows_path)
        logger.info(
            "imported_workflow_modules",
            module_count=len(imported_modules),
            workflows_path=str(workflows_path),
        )

    return assembly.build_workflow_definitions(imported_modules)


def _import_workflow_modules(workflows_path: Path) -> list[Any]:
    """Import every workflow module or raise diagnostics for all import failures."""
    return import_workflow_modules(workflows_path)


def get_workflows_path_from_config() -> Path:
    """Return the workflows path from configuration, defaulting to "workflows".

    Example:
        ```python
        workflows_path = get_workflows_path_from_config()
        defs = discover_user_workflows(workflows_path)
        ```
    """
    try:
        from phlo_dagster.settings import get_settings

        settings = get_settings()
        return Path(settings.workflows_path)
    except Exception as exc:
        logger.warning("workflows_path_resolution_failed", error=str(exc))

    # Default fallback
    return Path("workflows")
