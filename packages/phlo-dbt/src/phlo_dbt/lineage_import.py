"""Helpers for importing dbt manifest lineage into configured phlo sinks.

This module provides utilities for extracting lineage information from dbt
manifest files and importing it into phlo's lineage tracking system. It handles
both asset-level lineage (dependencies between models) and column-level lineage
(where available).

Example:
    >>> from phlo_dbt.lineage_import import import_manifest_lineage
    >>> from pathlib import Path
    >>>
    >>> summary = import_manifest_lineage(Path("target/manifest.json"))
    >>> print(f"Imported {summary['asset_edges']} asset edges")
    >>> print(f"Imported {summary['column_mappings']} column mappings")

"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from phlo.dbt_manifest import node_table
from phlo.logging import get_logger

from phlo_dbt.column_lineage import extract_column_lineage
from phlo_dbt.model_queries import project_variables
from phlo_dbt.sources import source_asset_keys
from phlo_dbt.translator import DbtSpecTranslator

logger = get_logger(__name__)


def _discover_capabilities() -> None:
    """Import and run capability discovery lazily.

    This avoids importing capability discovery while dbt plugins are themselves
    being discovered, which can otherwise create a circular import through
    ``phlo.plugins.discovery``.
    """
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()


def _resolve_capability(capability_type: str) -> Any:
    """Import capability resolution lazily to avoid discovery-time cycles."""
    from phlo.capabilities.resolver import resolve_capability

    return resolve_capability(capability_type)


def load_dbt_manifest(manifest_path: Path) -> dict[str, Any] | None:
    """Return a parsed dbt manifest payload when available."""
    if not manifest_path.exists():
        logger.info("dbt_lineage_manifest_missing", manifest_path=str(manifest_path))
        return None

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning(
            "dbt_lineage_manifest_read_failed",
            manifest_path=str(manifest_path),
            exc_info=True,
        )
        return None

    if not isinstance(manifest, dict):
        logger.warning(
            "dbt_lineage_manifest_invalid",
            manifest_path=str(manifest_path),
            manifest_type=type(manifest).__name__,
        )
        return None

    return manifest


def collect_asset_relations(
    manifest: Mapping[str, Any],
    *,
    translator: DbtSpecTranslator | None = None,
) -> dict[str, str]:
    """Map each dbt asset key to the ``schema.table`` relation behind it.

    Covers built nodes (models, seeds, snapshots) and declared sources, so a
    metadata consumer can name an asset by the table it reads or writes.
    """
    translator = translator or DbtSpecTranslator()
    relations: dict[str, str] = {}
    for collection in ("nodes", "sources"):
        entries = manifest.get(collection) or {}
        if not isinstance(entries, Mapping):
            continue
        for props in entries.values():
            if not isinstance(props, Mapping):
                continue
            resource_type = str(props.get("resource_type") or "")
            if resource_type not in {"model", "seed", "snapshot", "source"}:
                continue
            if (table := node_table(props)) is None:
                continue
            try:
                key = str(translator.get_asset_key(props))
            except Exception:
                continue
            keys = source_asset_keys(props, key) if resource_type == "source" else [key]
            relations.update(dict.fromkeys(keys, table))
    return relations


def collect_tables_read(
    manifest: Mapping[str, Any],
    *,
    translator: DbtSpecTranslator | None = None,
) -> dict[str, dict[str, list[str]]]:
    """Return which source tables each dbt asset reads from each asset that writes them.

    A load can write several tables, so an edge between two assets does not say
    which one was read.
    """
    translator = translator or DbtSpecTranslator()
    nodes, sources = manifest.get("nodes") or {}, manifest.get("sources") or {}
    readers: dict[str, dict[str, list[str]]] = {}
    for props in nodes.values():
        if props.get("resource_type") not in {"model", "seed", "snapshot"}:
            continue
        for upstream_id in (props.get("depends_on") or {}).get("nodes") or []:
            source = sources.get(str(upstream_id))
            if not isinstance(source, Mapping):
                continue
            table = node_table(source)
            if table is None:
                continue
            tables = readers.setdefault(translator.get_asset_key(props), {})
            for key in source_asset_keys(source, translator.get_asset_key(source)):
                tables.setdefault(key, []).append(table)
    return readers


def collect_asset_lineage(
    manifest: Mapping[str, Any],
    *,
    translator: DbtSpecTranslator | None = None,
) -> tuple[list[tuple[str, str]], list[str]]:
    """Collect asset-level lineage edges and asset keys from a dbt manifest."""
    nodes = manifest.get("nodes") or {}
    sources = manifest.get("sources") or {}
    if not isinstance(nodes, Mapping) or not isinstance(sources, Mapping):
        return [], []

    translator = translator or DbtSpecTranslator()
    asset_keys: dict[str, str] = {}
    for unique_id, props in {**nodes, **sources}.items():
        if not isinstance(props, Mapping):
            continue
        try:
            asset_key = translator.get_asset_key(props)
        except Exception:
            logger.debug(
                "dbt_lineage_asset_key_skipped",
                unique_id=str(unique_id),
                exc_info=True,
            )
            continue
        asset_keys[str(unique_id)] = str(asset_key)

    edges: list[tuple[str, str]] = []
    target_keys: set[str] = set()
    for unique_id, props in nodes.items():
        if not isinstance(props, Mapping):
            continue
        resource_type = str(props.get("resource_type") or "")
        if resource_type not in {"model", "seed", "snapshot"}:
            continue
        target_key = asset_keys.get(str(unique_id))
        if not target_key:
            continue

        depends_on = props.get("depends_on") or {}
        depends_nodes = depends_on.get("nodes") or []
        if not isinstance(depends_nodes, list):
            continue

        for upstream_id in depends_nodes:
            source_key = asset_keys.get(str(upstream_id))
            if not source_key:
                continue
            source = sources.get(str(upstream_id))
            keys = (
                source_asset_keys(source, source_key)
                if isinstance(source, Mapping)
                else [source_key]
            )
            edges.extend((key, target_key) for key in keys)
        target_keys.add(target_key)

    return edges, sorted(target_keys)


def import_manifest_lineage(manifest_path: Path) -> dict[str, int]:
    """Import asset lineage and best-effort column lineage from a dbt
    manifest.json into the configured phlo lineage sink: asset-level
    dependency edges plus what each column is made from.
    Requires a lineage sink capability (e.g., phlo-lineage). Returns counts
    of asset_edges and column_mappings imported.

    Example:
        >>> from pathlib import Path
        >>> from phlo_dbt.lineage_import import import_manifest_lineage
        >>>
        >>> summary = import_manifest_lineage(Path("target/manifest.json"))
        >>> print(f"Assets: {summary['asset_edges']}")
        >>> print(f"Columns: {summary['column_mappings']}")
        >>>
        >>> # Typically called after dbt run
        >>> # Can be integrated into CI/CD or post-run hooks

    """
    manifest = load_dbt_manifest(manifest_path)
    if manifest is None:
        return {"asset_edges": 0, "column_mappings": 0}

    _discover_capabilities()
    resolution = _resolve_capability("lineage_sink")
    if resolution is None:
        logger.info(
            "dbt_lineage_import_skipped_no_sink",
            manifest_path=str(manifest_path),
        )
        return {"asset_edges": 0, "column_mappings": 0}

    edges, asset_keys = collect_asset_lineage(manifest)
    if edges or asset_keys:
        resolution.provider.record_asset_edges(
            edges,
            asset_keys=asset_keys,
            metadata={"source": "dbt", "manifest_path": str(manifest_path)},
            tags={"tool": "dbt"},
        )

    column_mappings = 0
    if hasattr(resolution.provider, "record_column_lineage"):
        mappings = extract_column_lineage(manifest, project_variables(manifest_path.parent.parent))
        if mappings:
            column_mappings = resolution.provider.record_column_lineage(mappings)

    logger.info(
        "dbt_lineage_import_completed",
        manifest_path=str(manifest_path),
        asset_edge_count=len(edges),
        asset_key_count=len(asset_keys),
        column_mapping_count=column_mappings,
        lineage_sink_name=resolution.name,
    )
    return {"asset_edges": len(edges), "column_mappings": column_mappings}
