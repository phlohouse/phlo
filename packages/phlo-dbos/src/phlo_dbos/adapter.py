"""DBOS orchestrator adapter: phlo capability specs in, runnable units out.

Selected with ``PHLO_ORCHESTRATOR=dbos`` (``phlo init --orchestrator dbos``
sets it). DBOS is a library, so nothing here names a service: runs happen in
the process of ``phlo materialize`` or ``phlo worker``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, ResourceSpec
from phlo.plugins.base import OrchestratorAdapterPlugin, PluginMetadata


class DbosOrchestratorAdapter(OrchestratorAdapterPlugin):
    """Run capability specs as DBOS workflows."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="dbos",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DBOS orchestrator adapter: durable runs without a server",
        )

    def exec_service_name(self) -> str | None:
        """None: the project's runtime is the environment phlo itself runs in."""
        return None

    def load_user_workflows(self) -> None:
        """Import the project's workflow modules so their decorators register specs."""
        from phlo_dbos.project import load_project

        load_project()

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
