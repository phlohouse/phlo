"""Airflow as an event source for the environment feed (``/v1/events``, service health).

Lists the runs of phlo's asset DAGs in the shared run-row shape of
:mod:`phlo.capabilities.events`, through the same Airflow API reader as the
Observatory (:mod:`phlo_airflow.read_model`). Declared only while Airflow is
the project's orchestrator, so a workspace with both orchestrators installed
does not wait on the one it does not run.
"""

from __future__ import annotations

from typing import Any

from phlo.capabilities import CapabilitySupport, EventSourceSpec
from phlo.capabilities.events import EventSourceInvalid, EventSourceUnavailable
from phlo.capabilities.orchestrator_reads import (
    OrchestratorActionRefused,
    OrchestratorInvalid,
    OrchestratorUnavailable,
)
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin

from phlo_airflow.read_model import AirflowReadModel


def run_row(run: Any) -> dict[str, Any]:
    """One run in the shared run-row shape."""
    return {
        "runId": run.run_id,
        "status": run.status,
        "tags": [{"key": key, "value": value} for key, value in sorted(run.tags.items())],
        "repositoryOrigin": {"repositoryLocationName": run.location},
    }


class AirflowEventSource:
    """Lists Airflow's location and recent runs for the environment feed."""

    def __init__(self, model: AirflowReadModel | None = None) -> None:
        self._model = model or AirflowReadModel()

    async def locations(self) -> set[str]:
        try:
            return await self._model.locations()
        except (OrchestratorUnavailable, OrchestratorActionRefused) as exc:
            raise EventSourceUnavailable(str(exc)) from exc
        except OrchestratorInvalid as exc:
            raise EventSourceInvalid(str(exc)) from exc

    async def list_runs(self, limit: int) -> list[dict[str, Any]]:
        try:
            page = await self._model.list_runs(limit=limit)
        except (OrchestratorUnavailable, OrchestratorActionRefused) as exc:
            raise EventSourceUnavailable(str(exc)) from exc
        except OrchestratorInvalid as exc:
            raise EventSourceInvalid(str(exc)) from exc
        return [run_row(run) for run in page.runs]


class AirflowEventSourceProvider(ResourceProviderPlugin):
    """Declare Airflow as the ``airflow`` event source while it runs the project."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="airflow-events",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Airflow run events for the environment feed",
        )

    def get_resources(self) -> list:
        return []

    def get_event_sources(self) -> list[EventSourceSpec]:
        from phlo.orchestrators.selection import active_orchestrator_name

        if active_orchestrator_name() != "airflow":
            return []
        return [
            EventSourceSpec(
                name="airflow",
                provider=AirflowEventSource(),
                metadata={"service_id": "airflow"},
                support=CapabilitySupport(),
            )
        ]
