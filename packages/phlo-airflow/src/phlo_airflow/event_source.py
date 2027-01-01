"""Airflow as an event source for the environment feed (``/v1/events``, service health).

Lists the runs of phlo's asset DAGs in the shared run-row shape of
:mod:`phlo.capabilities.events`, through the same Airflow API reader as the
Observatory (:mod:`phlo_airflow.read_model`). Declared only while Airflow is
the project's orchestrator, so a workspace with both orchestrators installed
does not wait on the one it does not run.
"""

from __future__ import annotations

from phlo.capabilities import CapabilitySupport, EventSourceSpec
from phlo.orchestrators.read_model_support import ReadModelEventSource
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin

from phlo_airflow.read_model import AirflowReadModel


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

        # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
        if active_orchestrator_name() != "airflow":
            return []
        return [
            EventSourceSpec(
                name="airflow",
                provider=ReadModelEventSource(AirflowReadModel()),
                metadata={"service_id": "airflow"},
                support=CapabilitySupport(),
            )
        ]
