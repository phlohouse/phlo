"""Load a phlo project's DAGs into Airflow.

An Airflow DAG file needs only::

    from phlo_airflow import phlo_dags

    globals().update(phlo_dags())

That works in the Airflow phlo runs in its stack and in an Airflow a team
already runs, as long as the project (and ``phlo-airflow``) is installed where
Airflow parses DAGs and runs tasks. The project is found from
``PHLO_PROJECT_PATH`` (else the working directory); its workflows from
``PHLO_WORKFLOWS_PATH`` (else ``<project>/workflows``).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from phlo.logging import get_logger

logger = get_logger(__name__)


def project_paths(project_dir: str | Path | None = None) -> tuple[Path, Path]:
    """The project folder and its workflows folder."""
    from phlo_airflow.settings import AirflowLoaderSettings

    settings = AirflowLoaderSettings()
    root = Path(project_dir or settings.phlo_project_path or Path.cwd()).resolve()
    configured = settings.phlo_workflows_path if project_dir is None else None
    workflows = Path(configured).resolve() if configured else root / "workflows"
    return root, workflows


def phlo_dags(project_dir: str | Path | None = None) -> dict[str, Any]:
    """Every DAG for the project's assets, checks, schedules and opted-in platform jobs."""
    from phlo.orchestrators.workflows import load_workflow_specs

    from phlo_airflow.dags import build_dags

    root, workflows = project_paths(project_dir)
    # phlo reads phlo.yaml and .phlo/ from the project root.
    os.environ.setdefault("PHLO_PROJECT_PATH", str(root))
    specs = load_workflow_specs(workflows)
    dags = build_dags(assets=specs.assets, checks=specs.checks, resources=specs.resources)
    logger.info("airflow_project_dags_loaded", project=str(root), dags=len(dags))
    return dags
