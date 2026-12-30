"""DBOS orchestrator adapter: phlo capability specs in, runnable units out.

Selected with ``PHLO_ORCHESTRATOR=dbos`` (``phlo init --orchestrator dbos``
sets it). DBOS is a library: runs happen in the process of ``phlo run``
or ``phlo worker``, on this machine or, for a project whose data is behind its
stack's services, in the stack's ``dbos-worker`` container.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import Activity, HeldProject, PrivateRunResult, WakeTime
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
    from collections.abc import Iterable, Mapping, Sequence

    from phlo.capabilities.load_history import AssetLoad

# Answers a deploy's questions where runs execute; never imported on this side.
_CODE_DEPLOY = "phlo_dbos.code_deploy"
_SLEEP = "phlo_dbos.sleep"


class DbosOrchestratorAdapter(OrchestratorAdapterPlugin):
    """Run capability specs as DBOS pipelines."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="dbos",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DBOS orchestrator adapter: durable runs without a server",
        )

    def exec_service_name(self) -> str | None:
        """The worker's container when the stack has one, else None: phlo's own environment."""
        from phlo_dbos.stack import worker_service

        return worker_service()

    def load_user_pipelines(self) -> None:
        """Import the project's pipeline modules so their decorators register specs."""
        from phlo_dbos.project import load_project

        load_project()

    def list_loads(self) -> list[AssetLoad]:
        """The newest write of every asset and partition (``LoadHistory``)."""
        from phlo_dbos.load_history import list_loads

        return list_loads()

    def accept_loads(self, loads: Sequence[AssetLoad]) -> int:
        """Record another orchestrator's loads without running anything (``LoadHistory``)."""
        from phlo_dbos.load_history import accept_loads

        return accept_loads(loads)

    def run_privately(
        self, assets: Sequence[str], *, ref: str, partition: str | None = None
    ) -> PrivateRunResult:
        """Run ``assets`` on a private copy of the lakehouse (``PrivateRunOrchestrator``)."""
        from phlo_dbos.private_run import run_privately

        return run_privately(assets, ref=ref, partition=partition)

    def interrupted_runs(self) -> Mapping[str, str]:
        """Runs that no process holds the lock of (``InterruptedRuns``)."""
        from phlo_dbos.interrupted import interrupted_runs

        return interrupted_runs()

    def services_starting_runs(self) -> Sequence[str]:
        """None: the worker, which starts runs, also carries them (``CodeDeployOrchestrator``)."""
        return ()

    def hold_runs(self, project: HeldProject) -> Sequence[str]:
        """What still runs while the worker holds the rest (``CodeDeployOrchestrator``)."""
        return project.ask(_CODE_DEPLOY, "running", project.hold_id)["running"]

    def release_runs(self, project: HeldProject) -> None:
        """Nothing: the worker starts runs again once the hold is gone."""
        return

    def loaded_assets(self, project: HeldProject) -> int:
        """Load the project as the worker does (``CodeDeployOrchestrator``)."""
        return project.ask(_CODE_DEPLOY, "load")["assets"]

    def wake_times(self, project: HeldProject) -> Sequence[WakeTime]:
        """The crons the worker last read from the project (``SleepingOrchestrator``)."""
        return [WakeTime(cron, zone) for cron, zone in project.ask(_SLEEP, "times")["times"]]

    def watches(self, project: HeldProject) -> Sequence[str]:
        """The assets whose source the worker watches (``SleepingOrchestrator``)."""
        return project.ask(_SLEEP, "times")["watches"]

    def activity(self, project: HeldProject, *, since: float) -> Activity:
        """Launches that did not end, or a worker still starting (``SleepingOrchestrator``)."""
        said = project.ask(_SLEEP, "activity", str(since))
        return Activity(runs=tuple(said["runs"]), starting=tuple(said["starting"]))

    def run_ref_tag_services(self) -> frozenset[str]:
        """Launches keep the ``phlo/ref`` tag they were made with in their plan."""
        from phlo_dbos.stack import WORKER_SERVICE

        return frozenset({WORKER_SERVICE})

    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """A published launch needs its terminal event and the resources it wrote."""
        from phlo.run_evidence.profiles import EvidenceProfileContribution
        from phlo.run_evidence.reconciliation import RequiredEvidenceRecord

        contribution = EvidenceProfileContribution(
            contribution_id="dbos.terminal",
            provider="dbos",
            profile_id="wap",
            profile_version="1",
            required_records=(RequiredEvidenceRecord(family="resource", minimum=1),),
            requires_terminal_event=True,
        )
        return [EvidenceProfileContributionSpec(name="dbos.terminal", provider=contribution)]

    def get_orchestrator_launchers(self) -> list[OrchestratorLauncherSpec]:
        """None: the Observatory launches through the read model."""
        return []

    def get_orchestrator_read_models(self) -> list[OrchestratorReadModelSpec]:
        """What the Observatory reads and drives: the run database."""
        from phlo_dbos.read_model import DbosReadModel
        from phlo_dbos.stack import WORKER_SERVICE

        return [
            OrchestratorReadModelSpec(
                name="dbos", provider=DbosReadModel(), metadata={"service_id": WORKER_SERVICE}
            )
        ]

    def build_definitions(
        self,
        *,
        assets: Iterable[AssetSpec],
        checks: Iterable[AssetCheckSpec],
        resources: Iterable[ResourceSpec],
    ) -> Any:
        """The project's assets as units a launch can run."""
        from phlo_dbos.project import Project

        return Project.from_specs(assets, checks, resources)
