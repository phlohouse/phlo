"""Trino catalogue plugin for the Polaris-backed Iceberg REST catalogue.

Configures Trino's Iceberg REST connector against Polaris with OAuth2
principal credentials and credential vending enabled. Polaris and Nessie
both register the ``iceberg`` catalogue name by design: a project selects one
catalogue per warehouse (``catalog: nessie`` or ``catalog: polaris``) and
installs exactly one of the two packages.
"""

from __future__ import annotations

import os

from phlo.plugins.base import CatalogPlugin, PluginMetadata
from phlo.plugins.object_store import object_store_addressing

from phlo_polaris.settings import get_settings


def _polaris_iceberg_rest_uri() -> str:
    """Build the Polaris Iceberg REST catalogue URI from the environment."""
    host = os.environ.get("POLARIS_HOST", "polaris")
    port = os.environ.get("POLARIS_PORT", "8181")
    return f"http://{host}:{port}/api/catalog"


def base_iceberg_catalog_properties() -> dict[str, str]:
    """Build Trino Iceberg catalogue properties for a Polaris backend.

    Uses the writer principal over OAuth2 with vended credentials so Trino
    never sees static S3 keys directly.
    """
    store = object_store_addressing()
    credential = get_settings().writer_credential()
    warehouse = os.environ.get("POLARIS_CATALOG", "phlo")
    uri = _polaris_iceberg_rest_uri()

    return {
        "connector.name": "iceberg",
        "iceberg.catalog.type": "rest",
        "iceberg.rest-catalog.uri": uri,
        "iceberg.rest-catalog.warehouse": warehouse,
        "iceberg.rest-catalog.security": "OAUTH2",
        "iceberg.rest-catalog.oauth2.credential": credential,
        "iceberg.rest-catalog.oauth2.scope": "PRINCIPAL_ROLE:ALL",
        "iceberg.rest-catalog.oauth2.server-uri": f"{uri}/v1/oauth/tokens",
        "iceberg.rest-catalog.vended-credentials-enabled": "true",
        "fs.s3.enabled": "true",
        # Resolved by Trino from its own environment, as its main catalog is.
        "s3.endpoint": "${ENV:S3_ENDPOINT}",
        "s3.path-style-access": "true" if store.path_style else "false",
        "s3.region": store.region,
    }


class TrinoPolarisIcebergCatalogPlugin(CatalogPlugin):
    """Trino Iceberg catalogue backed by Apache Polaris REST with OAuth2."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for catalogue registration."""
        return PluginMetadata(
            name="iceberg",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Trino Iceberg catalogue backed by Apache Polaris REST",
            tags=["trino", "iceberg", "polaris", "lakehouse"],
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
        return base_iceberg_catalog_properties()
