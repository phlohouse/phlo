"""Process settings phlo-airflow reads when Airflow loads a project's DAGs."""

from __future__ import annotations

from pydantic import Field

from phlo.config.process import ProcessOverrides


class AirflowLoaderSettings(ProcessOverrides):
    """Where the DAG loader finds the project and its workflows."""

    phlo_project_path: str | None = Field(
        None,
        validation_alias="PHLO_PROJECT_PATH",
        description="Project folder phlo_dags() loads when called without one; else the working directory.",
    )
    phlo_workflows_path: str | None = Field(
        None,
        validation_alias="PHLO_WORKFLOWS_PATH",
        description="Workflows folder for phlo_dags() without a project argument; else <project>/workflows.",
    )
