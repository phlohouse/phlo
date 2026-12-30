"""Delta Lake plugin for phlo resource provider system.

This module provides the DeltaResourceProvider plugin that integrates
Delta Lake table storage capabilities into the phlo framework.

Example:
    from phlo_delta.plugin import DeltaResourceProvider

    provider = DeltaResourceProvider()
    resources = provider.get_resources()

Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Registers Delta Lake table-store and schema-migration capabilities through phlo.capabilities.
"""

from __future__ import annotations

from phlo.capabilities import (
    CapabilitySupport,
    ResourceSpec,
    SchemaMigrationSpec,
    SlingConnectionSpec,
    TableStoreSpec,
)
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin


class DeltaResourceProvider(ResourceProviderPlugin):
    def get_sling_connections(self) -> list[SlingConnectionSpec]:
        """Expose the delta Sling connection through the neutral seam."""
        from phlo_delta.settings import get_settings

        return [SlingConnectionSpec(name="delta", provider=get_settings())]

    """Resource provider plugin exposing Delta Lake access to phlo.

    Provides table storage, schema migration, and time travel capabilities
    through the plugin's capability specs.

    Example:
        provider = DeltaResourceProvider()
        table_stores = provider.get_table_stores()

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Report plugin identity with snapshots, schema evolution, and time travel support."""
        return PluginMetadata(
            name="delta",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Delta Lake table-store resource for phlo",
            support=CapabilitySupport(
                supports_snapshots=True,
                supports_schema_evolution=True,
                supports_time_travel=True,
            ),
        )

    def get_resources(self) -> list[ResourceSpec]:
        """Expose a single "table_store" resource backed by DeltaResource."""
        from phlo_delta.resource import DeltaResource

        return [ResourceSpec(name="table_store", resource=DeltaResource())]

    def get_table_stores(self) -> list[TableStoreSpec]:
        """Expose the Delta table-store spec with snapshot, evolution, and time-travel support."""
        from phlo_delta.resource import DeltaResource

        return [
            TableStoreSpec(
                name="delta",
                provider=DeltaResource(),
                support=CapabilitySupport(
                    supports_snapshots=True,
                    supports_schema_evolution=True,
                    supports_time_travel=True,
                    supports_row_delete=True,
                    supports_snapshot_expiry=True,
                ),
            )
        ]

    def get_schema_migrators(self) -> list[SchemaMigrationSpec]:
        """Expose the Delta schema-migrator spec with schema-evolution support."""
        from phlo_delta.schema_migrator import DeltaSchemaMigrator

        return [
            SchemaMigrationSpec(
                name="delta",
                provider=DeltaSchemaMigrator(),
                support=CapabilitySupport(supports_schema_evolution=True),
            )
        ]
