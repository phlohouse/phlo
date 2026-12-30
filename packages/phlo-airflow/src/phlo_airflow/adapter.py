"""Airflow orchestrator adapter: phlo capability specs in, Airflow DAGs out.

Selected with ``PHLO_ORCHESTRATOR=airflow`` (``phlo init --orchestrator
airflow`` sets it). ``build_definitions`` returns the DAGs keyed by DAG id; the
DAG file Airflow parses puts them in its globals (see :mod:`phlo_airflow.loader`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities.orchestrator_reads import OrchestratorReadModelSpec
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    EvidenceProfileContributionSpec,
    OrchestratorLauncherSpec,
    ResourceSpec,
)
from phlo.plugins.base import OrchestratorAdapterPlugin, PluginMetadata

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence
    from datetime import datetime

    from phlo.capabilities.interfaces import HeldProject
    from phlo.capabilities.load_history import AssetLoad

SCHEDULER_SERVICE = "airflow-scheduler"
DAG_PROCESSOR_SERVICE = "airflow-dag-processor"

# Answers a deploy's questions where runs execute; never imported on this side.
_CODE_DEPLOY = "phlo_airflow.code_deploy"


class AirflowOrchestratorAdapter(OrchestratorAdapterPlugin):
    """Translate capability specs into Airflow DAGs."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="airflow",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Apache Airflow orchestrator adapter for phlo capability specs",
        )

    def exec_service_name(self) -> str | None:
        """The scheduler runs tasks (LocalExecutor), so it holds the project's runtime."""
        return SCHEDULER_SERVICE

    def list_loads(self) -> list[AssetLoad]:
        """The newest write of every asset and partition (``LoadHistory``)."""
        from phlo_airflow.load_history import list_loads

        return list_loads()

    def newest_loads(self, assets: Collection[str]) -> dict[str, datetime]:
        """When each asset last wrote something, for a task (``NewestLoads``)."""
        from phlo_airflow.load_history import newest_loads

        return newest_loads(assets)

    def accept_loads(self, loads: Sequence[AssetLoad]) -> int:
        """Record another orchestrator's loads without running anything (``LoadHistory``)."""
        from phlo_airflow.load_history import accept_loads

        return accept_loads(loads)

    def services_starting_runs(self) -> Sequence[str]:
        """The DAG processor, which would write back the limits a hold sets."""
        return (DAG_PROCESSOR_SERVICE,)

    def hold_runs(self, project: HeldProject) -> Sequence[str]:
        """Hold new runs and name those still going (``CodeDeployOrchestrator``)."""
        return project.ask(_CODE_DEPLOY, "hold")["running"]

    def release_runs(self, project: HeldProject) -> None:
        """Give the DAGs their limits of active runs back (``CodeDeployOrchestrator``)."""
        project.ask(_CODE_DEPLOY, "release")

    def loaded_assets(self, project: HeldProject) -> int:
        """Load the project as Airflow does (``CodeDeployOrchestrator``)."""
        return project.ask(_CODE_DEPLOY, "load")["assets"]

    def run_ref_tag_services(self) -> frozenset[str]:
        """Runs keep the ``phlo/ref`` tag they were launched with in their conf.

        A run launched without one reads the default environment's ref, as the
        Dagster daemon stamps it.
        """
        return frozenset({"airflow", SCHEDULER_SERVICE})

    def load_user_pipelines(self) -> None:
        """Import the project's pipeline modules so their decorators register specs."""
        from phlo.orchestrators.pipelines import load_pipeline_specs

        from phlo_airflow.loader import project_paths

        load_pipeline_specs(project_paths()[1])

    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """A published batch needs its terminal event and the resources it wrote."""
        from phlo.run_evidence.profiles import EvidenceProfileContribution
        from phlo.run_evidence.reconciliation import RequiredEvidenceRecord

        contribution = EvidenceProfileContribution(
            contribution_id="airflow.terminal",
            provider="airflow",
            profile_id="wap",
            profile_version="1",
            required_records=(RequiredEvidenceRecord(family="resource", minimum=1),),
            requires_terminal_event=True,
        )
        return [EvidenceProfileContributionSpec(name="airflow.terminal", provider=contribution)]

    def get_orchestrator_launchers(self) -> list[OrchestratorLauncherSpec]:
        """None: the Observatory launches through the read model (ADR 0127)."""
        return []

    def get_orchestrator_read_models(self) -> list[OrchestratorReadModelSpec]:
        """What the Observatory reads and drives: Airflow's REST API v2 (ADR 0127)."""
        from phlo_airflow.read_model import AirflowReadModel

        return [
            OrchestratorReadModelSpec(
                name="airflow", provider=AirflowReadModel(), metadata={"service_id": "airflow"}
            )
        ]

    def build_definitions(
        self,
        *,
        assets: Iterable[AssetSpec],
        checks: Iterable[AssetCheckSpec],
        resources: Iterable[ResourceSpec],
    ) -> dict[str, Any]:
        from phlo_airflow.dags import build_dags

        return build_dags(assets=assets, checks=checks, resources=resources)
