"""Hook plugin for updating the lineage graph from events.

This module implements the LineageHookPlugin class, which integrates with the
Phlo hooks system to receive lineage events and update both the in-memory graph
and persistent store. It enables real-time lineage tracking as assets are
materialized in the pipeline.

    The plugin subscribes to lineage.edges events, and to the end of each
    load, which says which table the load wrote. Each received event updates the in-memory
    LineageGraph immediately (O(1) per edge) and then persists edges to
    PostgreSQL via LineageStore; persistence failures are logged and never
    affect the in-memory update, and missing database configuration only
    logs a skip. Auto-discovered via entry points; events are emitted by
    the orchestration layer during asset materialization.

"""

from __future__ import annotations

from typing import Any

from phlo.config.secrets import MissingSecretError
from phlo.hooks import IngestionEvent, LineageEvent
from phlo.logging import get_logger
from phlo.plugins.base import PluginMetadata
from phlo.plugins.hooks import HookFilter, HookPlugin, HookRegistration

from phlo_lineage.graph import get_lineage_graph
from phlo_lineage.store import LineageStore, resolve_lineage_db_url_with_postgres_fallback

logger = get_logger(__name__)


class LineageHookPlugin(HookPlugin):
    """Hook plugin that synchronizes lineage events to graph and database.

    Subscribes to lineage events and propagates them to both the in-memory
    graph (immediate visibility) and the persistent store (durability).
    Non-LineageEvent payloads are silently ignored and database failures
    are logged without crashing processing.

    Example:
        The plugin operates automatically once registered. Events are
        typically emitted by the orchestration layer:

        >>> from phlo.hooks import LineageEvent
        >>> event = LineageEvent(
        ...     edges=[("bronze.orders", "silver.stg_orders")],
        ...     asset_keys=["bronze.orders", "silver.stg_orders"],
        ... )
        >>> # Event is automatically processed by LineageHookPlugin

    See Also:
        phlo.plugins.hooks.HookPlugin for the base interface.

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for discovery and identification.

        Example:
            >>> plugin = LineageHookPlugin()
            >>> meta = plugin.metadata
            >>> print(meta.name)
            'lineage'
        """
        return PluginMetadata(
            name="lineage",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Hook handlers for lineage updates",
        )

    def get_hooks(self) -> list[HookRegistration]:
        """Register hook handlers with the Phlo event system.

        One takes the edges that packages report, the other the table that a
        finished load wrote.
        """
        return [
            HookRegistration(
                hook_name="lineage_updates",
                handler=self._handle_lineage,
                filters=HookFilter(event_types={"lineage.edges"}),
            ),
            HookRegistration(
                hook_name="lineage_loads",
                handler=self._handle_load,
                filters=HookFilter(event_types={"ingestion.end"}),
            ),
        ]

    def _handle_load(self, event: Any) -> None:
        """Record that a load writes its table, whichever package ran it."""
        if not isinstance(event, IngestionEvent) or event.status != "success":
            return
        self._handle_lineage(
            LineageEvent(
                event_type="lineage.edges",
                edges=[(event.asset_key, event.table_name)],
                asset_keys=[event.asset_key],
                metadata={"origin": event.producer},
                tags=event.tags,
            )
        )

    def _handle_lineage(self, event: Any) -> None:
        """Add a lineage event's edges to the graph, and keep them in the database.

        Without a database there is no graph to add to, so the event is skipped.
        Non-LineageEvent payloads are ignored. Persistence failures are
        logged with edge context and never propagate to the caller. Called
        automatically by the hooks system; manual invocation is mainly for
        testing.
        """
        if not isinstance(event, LineageEvent):
            return
        edge_count = len(event.edges)
        asset_key_count = len(event.asset_keys or [])
        try:
            connection_string = resolve_lineage_db_url_with_postgres_fallback()
        except MissingSecretError:
            connection_string = None  # A puddle has no database until a service needs one.
        if not connection_string:
            logger.info(
                "lineage_sync_skipped_missing_db_url",
                event_type=event.event_type,
                edge_count=edge_count,
                asset_key_count=asset_key_count,
            )
            return

        graph = get_lineage_graph()
        for source, target in event.edges:
            graph.add_edge(source, target)
        logger.info(
            "lineage_sync_started",
            event_type=event.event_type,
            edge_count=edge_count,
            asset_key_count=asset_key_count,
        )
        try:
            store = LineageStore(connection_string)
            persisted_edges = store.record_asset_edges(
                event.edges,
                asset_keys=event.asset_keys,
                metadata=event.metadata,
                tags=event.tags,
            )
            logger.info(
                "lineage_sync_succeeded",
                event_type=event.event_type,
                edge_count=edge_count,
                asset_key_count=asset_key_count,
                persisted_edge_count=persisted_edges,
            )
        except Exception as exc:
            logger.warning(
                "Failed to persist asset lineage edges: %s",
                exc,
                event_type=event.event_type,
                edge_count=edge_count,
                asset_key_count=asset_key_count,
            )
