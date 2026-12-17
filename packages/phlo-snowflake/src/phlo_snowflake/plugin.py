"""Snowflake resource provider: registers the account as a phlo query engine.

Loaded through the ``phlo.plugins.resources`` entry point. Select it with
``capabilities.defaults.query_engine: snowflake`` in ``phlo.yaml``.
"""

from __future__ import annotations

from phlo.capabilities import CapabilitySupport, ResourceSpec
from phlo.capabilities.specs import QueryEngineSpec
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

from phlo_snowflake.engine import SNOWFLAKE_QUERY_ENGINE_SUPPORT, SnowflakeQueryEngine
from phlo_snowflake.settings import get_settings


class SnowflakeResourceProvider(ResourceProviderPlugin):
    """Provides the Snowflake query engine and resource."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for resource provider registration."""
        return PluginMetadata(
            name="snowflake",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Snowflake query engine for Phlo",
            support=CapabilitySupport(),
        )

    def get_resources(self) -> list[ResourceSpec]:
        """Return the Snowflake resource."""
        return [ResourceSpec(name="snowflake", resource=SnowflakeQueryEngine())]

    def get_query_engines(self) -> list[QueryEngineSpec]:
        """Return the Snowflake query engine with its connection metadata."""
        settings = get_settings()
        return [
            QueryEngineSpec(
                name="snowflake",
                provider=SnowflakeQueryEngine(),
                metadata={
                    "account": settings.snowflake_account,
                    "endpoint": settings.endpoint(),
                    "default_database": settings.snowflake_database,
                    "warehouse": settings.snowflake_warehouse,
                    "service_type": "Snowflake",
                },
                support=SNOWFLAKE_QUERY_ENGINE_SUPPORT,
            )
        ]
