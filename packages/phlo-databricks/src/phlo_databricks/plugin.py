"""Databricks resource provider: registers the ``databricks`` connection type.

Loaded through the ``phlo.plugins.resources`` entry point; name a Databricks
warehouse under ``connections:`` in ``phlo.yaml`` with ``type: databricks``.
"""

from __future__ import annotations

from phlo.capabilities import CapabilitySupport, ResourceSpec
from phlo.capabilities.specs import ConnectionTypeSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_databricks.connection import DatabricksConnectionType


class DatabricksResourceProvider(ResourceProviderPlugin):
    """Provides the ``databricks`` connection type."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for resource provider registration."""
        return PluginMetadata(
            name="databricks",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Databricks connections for Phlo pipelines",
            support=CapabilitySupport(),
        )

    def get_resources(self) -> list[ResourceSpec]:
        """No resources: the package only adds a connection type."""
        return []

    def get_connection_types(self) -> list[ConnectionTypeSpec]:
        """Return the ``databricks`` connection type for ``connections:`` in phlo.yaml."""
        return [ConnectionTypeSpec(name="databricks", provider=DatabricksConnectionType())]
