"""Container discovery for Dagster services.

This module provides utilities for finding and managing Dagster-related
containers within a compose environment, across naming conventions.

Naming Conventions:
    - Legacy: {project_name}-dagster-webserver-1
    - New: {project_name}-dagster-1

The module attempts resolution in order: new → legacy,
falling back through available patterns until a running container is found.

Example:
    Finding the Dagster container::

        from phlo_dagster.containers import find_dagster_container

        container_name = find_dagster_container("my_project")
        # Returns: "my_project-dagster-1" or similar

"""

import re

from phlo.infrastructure import find_service_container
from phlo.logging import get_logger

logger = get_logger(__name__)


def find_dagster_container(project_name: str) -> str:
    """Find the running Dagster webserver container; RuntimeError when none matches."""

    logger.info(
        "dagster_container_lookup_started",
        project_name=project_name,
    )
    try:
        chosen = find_service_container(
            project_name=project_name,
            service_name="dagster",
            legacy_names=(f"{project_name}-dagster-webserver-1",),
            include_pattern=rf"{re.escape(project_name)}.*dagster",
            exclude_substrings=("daemon",),
        )
        logger.info(
            "dagster_container_lookup_completed",
            project_name=project_name,
            selected_container=chosen,
        )
        return chosen
    except Exception as exc:
        logger.error(
            "dagster_container_lookup_failed",
            project_name=project_name,
            error=str(exc),
            exc_info=True,
        )
        raise
