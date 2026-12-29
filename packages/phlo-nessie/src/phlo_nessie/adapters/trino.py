"""Trino catalogue plugins for Nessie-backed Iceberg catalogues.

This module provides Trino catalogue plugins that configure Iceberg connections
backed by Nessie's REST catalogue API. Supports both production and development
Nessie references.

Example:
    >>> from phlo_nessie.adapters.trino import TrinoNessieIcebergCatalogPlugin
    >>> plugin = TrinoNessieIcebergCatalogPlugin()
    >>> props = plugin.get_properties()

Classes:
    TrinoNessieIcebergCatalogPlugin: Main production catalogue.
    TrinoNessieIcebergDevCatalogPlugin: Development branch catalogue.

"""

from __future__ import annotations

import os

from phlo.config.tls import http_scheme
from phlo.plugins.base import CatalogPlugin, PluginMetadata
from phlo.plugins.object_store import object_store_addressing


def _nessie_iceberg_rest_uri() -> str:
    """Build the Nessie Iceberg REST URI from NESSIE_HOST and NESSIE_PORT."""
    host = os.environ.get("NESSIE_HOST", "nessie")
    port = os.environ.get("NESSIE_PORT", "19120")
    return f"{http_scheme()}://{host}:{port}/iceberg"


def _base_iceberg_catalog_properties(*, prefix: str | None = None) -> dict[str, str]:
    """Build shared Trino Iceberg catalogue properties for a Nessie backend.

    Configures the Iceberg REST connector plus S3/MinIO warehouse storage;
    an optional prefix namespaces the catalogue (for example "dev").

    Example:
        >>> props = _base_iceberg_catalog_properties()
        >>> props['iceberg.catalog.type']
        'rest'

    """
    store = object_store_addressing()

    props: dict[str, str] = {
        "connector.name": "iceberg",
        "iceberg.catalog.type": "rest",
        "iceberg.rest-catalog.uri": _nessie_iceberg_rest_uri(),
        "iceberg.rest-catalog.warehouse": "warehouse",
    }
    if store.protocol == "gs":
        # Google Cloud Storage, signed with application default credentials
        # (the key Trino's container mounts), as phlo_trino's catalogs do.
        props.update(
            {
                "fs.gcs.enabled": "true",
                "gcs.endpoint": store.endpoint,
                "gcs.auth-type": "APPLICATION_DEFAULT",
            }
        )
    elif store.protocol == "abfss":
        # Azure Data Lake Storage with the storage account's shared key, which
        # the Trino entrypoint exports from the file the stack mounts.
        props.update(
            {
                "fs.azure.enabled": "true",
                "azure.auth-type": "ACCESS_KEY",
                "azure.access-key": "${ENV:AZURE_STORAGE_ACCOUNT_KEY}",
                "azure.endpoint": store.endpoint.split(".blob.", 1)[-1].rstrip("/"),
            }
        )
    elif store.protocol != "s3":
        raise ValueError(f"No Trino file system settings for a {store.protocol}:// store")
    else:
        props.update(
            {
                "fs.native-s3.enabled": "true",
                # Resolved by Trino from its own environment, so the endpoint
                # (https with TLS on) is the one the Trino service is given.
                "s3.endpoint": "${ENV:S3_ENDPOINT}",
                "s3.path-style-access": "true" if store.path_style else "false",
                "s3.region": store.region,
            }
        )
    if prefix is not None:
        props["iceberg.rest-catalog.prefix"] = prefix
    return props


class TrinoNessieIcebergCatalogPlugin(CatalogPlugin):
    """Main Trino catalogue backed by Nessie Iceberg REST on the default reference.

    Example:
        >>> plugin = TrinoNessieIcebergCatalogPlugin()
        >>> props = plugin.get_properties()
        >>> print(props['iceberg.rest-catalog.uri'])

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for catalogue registration."""
        return PluginMetadata(
            name="iceberg",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Trino Iceberg catalogue backed by Nessie REST",
            tags=["trino", "iceberg", "nessie", "lakehouse"],
        )

    @property
    def targets(self) -> list[str]:
        """Return the target systems for this plugin."""
        return ["trino"]

    @property
    def catalog_name(self) -> str:
        """Return the Trino catalogue name."""
        return "iceberg"

    def get_properties(self) -> dict[str, str]:
        """Return Trino Iceberg connector configuration properties."""
        return _base_iceberg_catalog_properties()


class TrinoNessieIcebergDevCatalogPlugin(CatalogPlugin):
    """Dev Trino catalogue backed by the Nessie dev ref, isolated from production data.

    Example:
        >>> plugin = TrinoNessieIcebergDevCatalogPlugin()
        >>> props = plugin.get_properties()
        >>> print(props['iceberg.rest-catalog.prefix'])
        'dev'

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for catalogue registration."""
        return PluginMetadata(
            name="iceberg_dev",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Trino Iceberg catalogue for the Nessie dev ref",
            tags=["trino", "iceberg", "nessie", "dev"],
        )

    @property
    def targets(self) -> list[str]:
        """Return the target systems for this plugin."""
        return ["trino"]

    @property
    def catalog_name(self) -> str:
        """Return the Trino catalogue name."""
        return "iceberg_dev"

    def get_properties(self) -> dict[str, str]:
        """Return Trino Iceberg connector properties with the dev prefix."""
        return _base_iceberg_catalog_properties(prefix="dev")
