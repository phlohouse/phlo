"""Dagster's ``orchestrator_launcher`` capability: launch, retry, cancel and backfill runs.

Thin async delegates to :mod:`phlo_dagster.operations`, so consumers such as the
Observatory API resolve the capability and never import this package.
"""

from __future__ import annotations

from typing import Any

from phlo.capabilities import OrchestratorLauncherSpec

from phlo_dagster import operations


class DagsterOrchestratorLauncher:
    """Run-lifecycle operations against a Dagster webserver."""

    async def launch_materialize(self, **kwargs: Any) -> Any:
        """Launch (or replay) a materialization run."""
        return await operations.launch_materialize(**kwargs)

    async def launch_retry(self, **kwargs: Any) -> Any:
        """Re-execute a failed run."""
        return await operations.launch_retry(**kwargs)

    async def terminate(self, **kwargs: Any) -> Any:
        """Request cancellation of a run."""
        return await operations.terminate(**kwargs)

    async def launch_backfill(self, **kwargs: Any) -> Any:
        """Launch a partition backfill."""
        return await operations.launch_backfill(**kwargs)

    async def list_partitions(self, **kwargs: Any) -> list[dict[str, str]]:
        """List an asset's partition keys."""
        return await operations.list_partitions(**kwargs)


def get_orchestrator_launchers() -> list[OrchestratorLauncherSpec]:
    """Return the Dagster orchestrator launcher capability spec."""
    return [OrchestratorLauncherSpec(name="dagster", provider=DagsterOrchestratorLauncher())]
