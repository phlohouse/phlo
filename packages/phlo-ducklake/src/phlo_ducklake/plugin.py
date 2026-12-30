"""Register DuckLake as phlo's ``table_store``, ``catalog`` and ``catalog_scanner``.

Loaded through the ``phlo.plugins.resources`` entry point. Select it in phlo.yaml::

    capabilities:
      defaults:
        table_store: ducklake
        catalog: ducklake
"""

from __future__ import annotations

from typing import Any, cast

from phlo.capabilities import (
    CapabilitySupport,
    CatalogScannerSpec,
    CatalogSpec,
    ConnectEndpointSpec,
    ResourceSpec,
    SchemaMigrationSpec,
    TableStoreSpec,
)
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin

DUCKLAKE_SUPPORT = CapabilitySupport(
    supports_snapshots=True,
    supports_schema_evolution=True,
    supports_time_travel=True,
    supports_row_delete=True,
    supports_snapshot_expiry=True,
)


class DuckLakeResourceProvider(ResourceProviderPlugin):
    """Expose the project's DuckLake through phlo's capability families."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="ducklake",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="DuckLake table store and catalogue: Parquet on local disk or in an S3 bucket",
            support=DUCKLAKE_SUPPORT,
        )

    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer the lakehouse's catalogue to DuckDB outside the stack (phlo connect)."""
        from phlo_ducklake.connect import DuckLakeConnectEndpoint

        return [ConnectEndpointSpec(name="ducklake", provider=DuckLakeConnectEndpoint())]

    def get_resources(self) -> list[ResourceSpec]:
        from phlo_ducklake.resource import DuckLakeResource

        return [ResourceSpec(name="ducklake", resource=DuckLakeResource())]

    def get_table_stores(self) -> list[TableStoreSpec]:
        from phlo_ducklake.resource import DuckLakeResource

        return [
            TableStoreSpec(name="ducklake", provider=DuckLakeResource(), support=DUCKLAKE_SUPPORT)
        ]

    def get_schema_migrators(self) -> list[SchemaMigrationSpec]:
        from phlo_ducklake.schema_migrator import DuckLakeSchemaMigrator

        return [SchemaMigrationSpec(name="ducklake", provider=DuckLakeSchemaMigrator())]

    def get_catalogs(self) -> list[CatalogSpec]:
        from phlo_ducklake.catalog import DuckLakeCatalog

        return [
            CatalogSpec(
                name="ducklake",
                # Snapshots but no branches: it implements neither branch protocol, so
                # refs and promotion stay off (see the support flags).
                provider=cast(Any, DuckLakeCatalog()),
                support=CapabilitySupport(supports_snapshots=True, supports_time_travel=True),
            )
        ]

    def get_catalog_scanners(self) -> list[CatalogScannerSpec]:
        from phlo_ducklake.catalog import DuckLakeCatalog

        return [CatalogScannerSpec(name="ducklake", provider=DuckLakeCatalog())]
