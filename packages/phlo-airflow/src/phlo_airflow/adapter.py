"""Airflow orchestrator adapter: phlo capability specs in, Airflow DAGs out.

Selected with ``PHLO_ORCHESTRATOR=airflow`` (``phlo init --orchestrator
airflow`` sets it). ``build_definitions`` returns the DAGs keyed by DAG id; the
DAG file Airflow parses puts them in its globals (see :mod:`phlo_airflow.loader`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    OrchestratorLauncherSpec,
    ResourceSpec,
)
from phlo.plugins.base import OrchestratorAdapterPlugin, PluginMetadata

SCHEDULER_SERVICE = "airflow-scheduler"


class AirflowOrchestratorAdapter(OrchestratorAdapterPlugin):
    """Translate capability specs into Airflow DAGs."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="airflow",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Apache Airflow orchestrator adapter for Phlo capability specs",
        )

    def exec_service_name(self) -> str | None:
        """The scheduler runs tasks (LocalExecutor), so it holds the project's runtime."""
        return SCHEDULER_SERVICE

    def load_user_workflows(self) -> None:
        """Import the project's workflow modules so their decorators register specs."""
        from phlo.orchestrators.workflows import load_workflow_specs

        from phlo_airflow.loader import project_paths

        load_workflow_specs(project_paths()[1])

    def get_orchestrator_launchers(self) -> list[OrchestratorLauncherSpec]:
        """No launcher yet: Observatory run buttons fail closed with "no orchestrator"."""
        return []

    def build_definitions(
        self,
        *,
        assets: Iterable[AssetSpec],
        checks: Iterable[AssetCheckSpec],
        resources: Iterable[ResourceSpec],
    ) -> dict[str, Any]:
        from phlo_airflow.dags import build_dags

        return build_dags(assets=assets, checks=checks, resources=resources)
