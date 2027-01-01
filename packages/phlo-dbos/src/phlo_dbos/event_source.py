"""DBOS as an event source for the environment feed (``/v1/events``, service health).

Declared only while DBOS is the project's orchestrator, so a workspace with
several orchestrators installed does not wait on one it does not run.
"""

from __future__ import annotations

from phlo.capabilities import CapabilitySupport, EventSourceSpec
from phlo.orchestrators.read_model_support import ReadModelEventSource
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin


class DbosEventSourceProvider(ResourceProviderPlugin):
    """Declare DBOS as the ``dbos`` event source while it runs the project."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="dbos-events",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DBOS run events for the environment feed",
        )

    def get_resources(self) -> list:
        return []

    def get_event_sources(self) -> list[EventSourceSpec]:
        from phlo.orchestrators.selection import active_orchestrator_name

        # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
        if active_orchestrator_name() != "dbos":
            return []
        from phlo_dbos.read_model import DbosReadModel
        from phlo_dbos.stack import WORKER_SERVICE

        return [
            EventSourceSpec(
                name="dbos",
                provider=ReadModelEventSource(DbosReadModel()),
                metadata={"service_id": WORKER_SERVICE},
                support=CapabilitySupport(),
            )
        ]
