"""Load a phlo project's DAGs into Airflow.

An Airflow DAG file needs only::

    from phlo_airflow import phlo_dags

    globals().update(phlo_dags())

That works in the Airflow phlo runs in its stack and in an Airflow a team
already runs, as long as the project (and ``phlo-airflow``) is installed where
Airflow parses DAGs and runs tasks. The project is found from
``PHLO_PROJECT_PATH`` (else the working directory); its workflows are the
project's ``PHLO_WORKFLOWS_PATH`` folder (``workflows`` when it is not set).
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import structlog
from phlo.logging import get_logger

logger = get_logger(__name__)


def project_paths(project_dir: str | Path | None = None) -> tuple[Path, Path]:
    """The project folder and its workflows folder."""
    from phlo.config.process import get_process_settings
    from phlo.orchestrators.workflows import workflows_folder

    configured_root = get_process_settings().get("PHLO_PROJECT_PATH")
    root = Path(project_dir or configured_root or Path.cwd()).resolve()
    return root, workflows_folder(root)


def _rename_taken_fields(
    _logger: Any, _method: str, event: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for name in ("target", "msg"):
        if name in event:
            event[f"{name}_"] = event.pop(name)
    return event


def keep_log_fields_apart() -> None:
    """Rename the log fields that Airflow uses for itself.

    A task sends its log lines to the process that watches it. A field called
    ``target`` or ``msg`` raises a TypeError there, which ends the task.
    """
    processors = structlog.get_config()["processors"]
    if _rename_taken_fields not in processors:
        # In place, for the loggers that already hold this list; just before it is written.
        processors.insert(max(len(processors) - 1, 0), _rename_taken_fields)


def phlo_dags(project_dir: str | Path | None = None) -> dict[str, Any]:
    """Every DAG for the project's assets, checks, schedules and opted-in platform jobs."""
    from phlo.orchestrators.workflows import load_workflow_specs

    from phlo_airflow.dags import build_dags

    keep_log_fields_apart()

    root, workflows = project_paths(project_dir)
    # phlo reads phlo.yaml and .phlo/ from the project root.
    os.environ.setdefault("PHLO_PROJECT_PATH", str(root))
    specs = load_workflow_specs(workflows)
    dags = build_dags(assets=specs.assets, checks=specs.checks, resources=specs.resources)
    logger.debug("airflow_project_dags_loaded", project=str(root), dags=len(dags))
    return dags
