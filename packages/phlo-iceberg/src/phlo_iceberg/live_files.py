"""Which files under a table's location are still live, across catalogue references.

A table's own metadata only describes one reference. A versioned catalogue (one
that declares ``supports_refs``, such as Nessie) also keeps other branches,
tags and commit history, all sharing files under the same location, and
answers :class:`~phlo.capabilities.interfaces.CatalogLiveMetadata` with the
metadata files those still point at. Storage cleanup unions the files every
live metadata file reaches; anything else old enough is garbage.

The check is capability based: no catalogue is named here. A table marked
``gc.enabled=false`` (the Iceberg convention for "files may be shared beyond
this metadata") or any registered catalogue with references makes the catalogue
evidence mandatory, and cleanup refuses without it.

A file that no version is known to have used may belong to a load that has not
committed yet (:func:`committed_file_keys`). ``StorageCleanup.tla`` in
``docs/architecture/formal`` models these rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from phlo.capabilities.interfaces import CatalogLiveMetadata
from phlo.logging import get_logger

from phlo_iceberg.storage import storage_path_key

logger = get_logger(__name__)


@dataclass
class LiveFiles:
    """Live file keys plus how they were proved."""

    keys: set[str] = field(default_factory=set)
    catalog_evidence: str = "not_required"
    live_metadata_count: int = 1
    failure: str | None = None


def gc_disabled(table: Any) -> bool:
    """Whether the table says its files may be shared beyond its own metadata."""
    properties = getattr(getattr(table, "metadata", None), "properties", None) or {}
    return str(properties.get("gc.enabled", "true")).strip().lower() == "false"


def metadata_file_keys(io: Any, metadata: Any, manifest_cache: dict[str, set[str]]) -> set[str]:
    """Every file one table metadata reaches: logs, stats, manifest lists, manifests, data."""
    keys: set[str] = set()
    for entry in getattr(metadata, "metadata_log", None) or []:
        keys.add(storage_path_key(str(entry.metadata_file)))
    for stats in [
        *(getattr(metadata, "statistics", None) or []),
        *(getattr(metadata, "partition_statistics", None) or []),
    ]:
        keys.add(storage_path_key(str(stats.statistics_path)))
    for snapshot in getattr(metadata, "snapshots", None) or []:
        if snapshot.manifest_list:
            keys.add(storage_path_key(str(snapshot.manifest_list)))
        for manifest in snapshot.manifests(io):
            path = str(manifest.manifest_path)
            cached = manifest_cache.get(path)
            if cached is None:
                cached = {storage_path_key(path)}
                for entry in manifest.fetch_manifest_entry(io, discard_deleted=False):
                    cached.add(storage_path_key(str(entry.data_file.file_path)))
                manifest_cache[path] = cached
            keys |= cached
    return keys


def _catalog_live_providers() -> tuple[list[tuple[str, CatalogLiveMetadata]], list[str]]:
    """Split registered reference-keeping catalogues into those that can answer and those that cannot."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    answering: list[tuple[str, CatalogLiveMetadata]] = []
    silent: list[str] = []
    for spec in get_capability_registry().list("catalog"):
        if not getattr(spec.support, "supports_refs", False):
            continue
        if isinstance(spec.provider, CatalogLiveMetadata):
            answering.append((spec.name, spec.provider))
        else:
            silent.append(spec.name)
    return answering, silent


def _read_metadata(io: Any, location: str) -> Any:
    """Read one table metadata file."""
    from pyiceberg.serializers import FromInputFile

    return FromInputFile.table_metadata(io.new_input(location))


def committed_file_keys(table: Any, *, since: datetime) -> set[str]:
    """Files that a version of the table, past or present, is known to have used.

    Looks at the versions the catalogue still knows from ``since`` on and those in
    the table's own metadata log. What cannot be read is left out: its files then
    count as not committed, and cleanup keeps them for longer.
    """
    io = table.io
    locations = {
        str(entry.metadata_file) for entry in getattr(table.metadata, "metadata_log", None) or []
    }
    answering, _silent = _catalog_live_providers()
    for name, provider in answering:
        try:
            locations.update(
                provider.live_metadata_locations(table_location=table.location(), since=since)
            )
        except Exception as exc:  # reason: an unknown version only keeps files for longer
            logger.warning("iceberg_past_versions_unavailable", catalog=name, error=str(exc))
    cache: dict[str, set[str]] = {}
    keys: set[str] = set()
    for location in sorted(locations):
        keys.add(storage_path_key(location))
        try:
            keys |= metadata_file_keys(io, _read_metadata(io, location), cache)
        except Exception as exc:  # reason: an earlier cleanup deleted this version
            logger.debug("iceberg_past_version_unreadable", location=location, error=str(exc))
    return keys


def live_file_keys(table: Any, *, since: datetime) -> LiveFiles:
    """Union the files of the table's current metadata and every catalog-live metadata.

    ``catalog_evidence`` is ``unavailable`` when the answer cannot be trusted
    for deletion; the keys are then only the table's own.
    """
    io = table.io
    cache: dict[str, set[str]] = {}
    live = LiveFiles(keys=metadata_file_keys(io, table.metadata, cache))
    live.keys.add(storage_path_key(str(table.metadata_location)))
    answering, silent = _catalog_live_providers()
    required = gc_disabled(table) or bool(answering) or bool(silent)
    if not required:
        return live
    if silent:
        live.catalog_evidence = "unavailable"
        live.failure = "catalogue keeps references but cannot list live metadata: " + ", ".join(
            sorted(silent)
        )
        return live
    if not answering:
        live.catalog_evidence = "unavailable"
        live.failure = "table has gc.enabled=false and no catalogue can list its live metadata"
        return live

    locations: set[str] = set()
    try:
        for _name, provider in answering:
            locations.update(
                provider.live_metadata_locations(table_location=table.location(), since=since)
            )
        for location in sorted(locations):
            live.keys.add(storage_path_key(location))
            live.keys |= metadata_file_keys(io, _read_metadata(io, location), cache)
    except Exception as exc:  # reason: any gap must refuse deletion
        logger.warning("iceberg_live_metadata_unavailable", error=str(exc))
        live.catalog_evidence = "unavailable"
        live.failure = f"live metadata listing failed: {exc}"
        return live
    live.catalog_evidence = "available"
    live.live_metadata_count = len(locations | {table.metadata_location})
    return live
