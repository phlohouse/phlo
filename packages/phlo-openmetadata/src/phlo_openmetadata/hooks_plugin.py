"""Hook plugin for OpenMetadata integration.

Registers hook handlers that sync lineage, quality results, and publish
events into OpenMetadata automatically during pipeline execution.

Supported hooks:
    - lineage.edges: Sync lineage edges to OpenMetadata
    - quality.result: Sync quality check results as test cases
    - publish.end: Sync published table metadata

Example:
    The plugin is auto-discovered by phlo's hook system and begins syncing
    automatically when configured.

"""

from __future__ import annotations

from typing import Any

from phlo.hooks import LineageEvent, PublishEvent, QualityResultEvent
from phlo.logging import get_logger
from phlo.plugins.base import PluginMetadata
from phlo.plugins.hooks import HookFilter, HookPlugin, HookRegistration

from phlo_openmetadata.openmetadata import OpenMetadataClient, OpenMetadataTable
from phlo_openmetadata.settings import OpenMetadataProcessSettings
from phlo_openmetadata.settings import get_settings as get_openmetadata_settings

logger = get_logger(__name__)


class OpenMetadataHookPlugin(HookPlugin):
    """Hook plugin that syncs lineage, quality, and publish events.

    Automatically captures pipeline events and syncs them to OpenMetadata:
    - Lineage edges between assets
    - Quality check results as test cases
    - Published table metadata

    The plugin initializes the OpenMetadata client lazily and only syncs
    when openmetadata_sync_enabled is True in settings.

    Example:
        >>> plugin = OpenMetadataHookPlugin()
        >>> hooks = plugin.get_hooks()
        >>> len(hooks)
        3

    """

    def __init__(self) -> None:
        """Initialize the plugin with lazy client setup.

        The OpenMetadata client is not created until first use to avoid
        connection overhead if sync is disabled.
        """
        self._client: OpenMetadataClient | None = None

    @property
    def metadata(self) -> PluginMetadata:
        """Plugin name, version, and description."""
        return PluginMetadata(
            name="openmetadata",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Hook handlers for OpenMetadata metadata and quality sync",
        )

    def get_hooks(self) -> list[HookRegistration]:
        """Register lineage, quality, and publish hook handlers."""
        return [
            HookRegistration(
                hook_name="openmetadata_lineage",
                handler=self._handle_lineage,
                filters=HookFilter(event_types={"lineage.edges"}),
            ),
            HookRegistration(
                hook_name="openmetadata_quality",
                handler=self._handle_quality_result,
                filters=HookFilter(event_types={"quality.result"}),
            ),
            HookRegistration(
                hook_name="openmetadata_publish",
                handler=self._handle_publish,
                filters=HookFilter(event_types={"publish.end"}),
            ),
        ]

    def cleanup(self) -> None:
        """Close the OpenMetadata client if initialized; call during plugin shutdown."""
        if self._client:
            self._client.close()
            self._client = None

    def _handle_lineage(self, event: Any) -> None:
        """Draw the edges of a LineageEvent in OpenMetadata."""
        if not isinstance(event, LineageEvent):
            return
        client = self._get_client()
        if client is None:
            return
        counts = client.publish_lineage(event)
        logger.info("openmetadata_lineage_sync_result", edge_count=len(event.edges), **counts)

    def _handle_quality_result(self, event: Any) -> None:
        """Record the outcome of a check in OpenMetadata; a failure to do so never fails a run."""
        if not isinstance(event, QualityResultEvent):
            return
        client = self._get_client()
        if client is None:
            return
        try:
            client.publish_quality_result(event)
        except Exception as exc:
            logger.warning(
                "openmetadata_quality_sync_failed",
                check_name=event.check_name,
                asset_key=event.asset_key,
                error=str(exc),
            )
            return
        logger.info("openmetadata_quality_sync_result", check_name=event.check_name)

    def _handle_publish(self, event: Any) -> None:
        """Sync published tables into OpenMetadata; non-success events are skipped."""
        if not isinstance(event, PublishEvent):
            return
        if event.status != "success":
            return
        client = self._get_client()
        if client is None:
            return

        for target_table, target_fqn in event.tables.items():
            schema_name, table_name = _split_table_fqn(
                target_fqn,
                default_schema=OpenMetadataProcessSettings().postgres_mart_schema,
            )
            try:
                table = OpenMetadataTable(name=table_name)
                client.create_or_update_table(schema_name=schema_name, table=table)
            except Exception as exc:
                logger.warning(
                    "OpenMetadata publish sync failed for %s: %s",
                    target_table,
                    exc,
                )

    def _get_client(self) -> OpenMetadataClient | None:
        """Return the OpenMetadata client if sync is enabled.

        Lazily initializes the client on first call. Returns None if
        sync is disabled in settings.
        """
        settings = get_openmetadata_settings()
        if not settings.openmetadata_sync_enabled:
            return None
        if self._client is None:
            try:
                self._client = OpenMetadataClient(
                    base_url=settings.openmetadata_uri(),
                    username=settings.openmetadata_username,
                    password=settings.admin_password(),
                    verify_ssl=settings.openmetadata_verify_ssl,
                    service_name=settings.openmetadata_service_name,
                    service_type=settings.openmetadata_database_service_type(),
                    database_name=settings.openmetadata_database(),
                )
            except RuntimeError as exc:
                logger.warning("openmetadata_client_configuration_unavailable", error=str(exc))
                return None
        return self._client


def _split_table_fqn(table_fqn: str, default_schema: str) -> tuple[str, str]:
    """Split 'schema.table' into schema and table, using default_schema when unqualified."""
    if "." not in table_fqn:
        return default_schema, table_fqn
    schema_name, table_name = table_fqn.split(".", 1)
    return schema_name, table_name
