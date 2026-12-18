"""BigQuery resource provider: registers the ``bigquery`` connection type.

Loaded through the ``phlo.plugins.resources`` entry point; name a BigQuery
warehouse under ``connections:`` in ``phlo.yaml`` with ``type: bigquery``.
"""

from __future__ import annotations

from phlo.capabilities import CapabilitySupport, ResourceSpec
from phlo.capabilities.specs import ConnectionTypeSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_bigquery.connection import BigQueryConnectionType


class BigQueryResourceProvider(ResourceProviderPlugin):
    """Provides the ``bigquery`` connection type."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for resource provider registration."""
        return PluginMetadata(
            name="bigquery",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="BigQuery connections for Phlo pipelines",
            support=CapabilitySupport(),
        )

    def get_resources(self) -> list[ResourceSpec]:
        """No resources: the package only adds a connection type."""
        return []

    def get_connection_types(self) -> list[ConnectionTypeSpec]:
        """Return the ``bigquery`` connection type for ``connections:`` in phlo.yaml."""
        return [ConnectionTypeSpec(name="bigquery", provider=BigQueryConnectionType())]
