"""The snapshots of a table, wherever the catalogue keeps them.

Iceberg metadata normally lists every snapshot of a table. A catalogue that keeps
its own commit history (Nessie) serves metadata with the current snapshot only,
and answers :class:`~phlo.capabilities.interfaces.CatalogTableVersions` with the
metadata file of each earlier commit. No catalogue is named here.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import CatalogTableVersions, TableVersion
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterator

logger = get_logger(__name__)

_READERS = 8


def version_catalog(table: Any) -> CatalogTableVersions | None:
    """Return the catalogue that keeps ``table``'s earlier versions, if one does."""
    from phlo_iceberg.live_files import gc_disabled

    # Such a catalog marks its tables: their files are shared with its history.
    if not gc_disabled(table):
        return None
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    for spec in get_capability_registry().list("catalog"):
        if isinstance(spec.provider, CatalogTableVersions):
            return spec.provider
    return None


def _snapshot(io: Any, version: TableVersion) -> Any | None:
    """Read one version's snapshot, or None once maintenance has deleted its metadata."""
    from pyiceberg.serializers import FromInputFile

    try:
        metadata = FromInputFile.table_metadata(io.new_input(version.metadata_location))
    except FileNotFoundError:
        logger.info("iceberg_table_version_expired", commit=version.commit)
        return None
    return metadata.snapshot_by_id(version.snapshot_id)


def table_snapshots(table: Any, *, table_name: str, ref: str, limit: int) -> list[Any]:
    """Return up to ``limit`` readable snapshots of ``table`` on ``ref``, newest first."""
    catalog = version_catalog(table)
    if catalog is None:
        return sorted(table.snapshots(), key=lambda s: s.timestamp_ms, reverse=True)[:limit]
    # A rollback commits an earlier snapshot again; it is still one snapshot.
    seen: set[int] = set()

    def distinct() -> Iterator[TableVersion]:
        for version in catalog.table_versions(table_name, ref=ref):
            if version.snapshot_id not in seen:
                seen.add(version.snapshot_id)
                yield version

    with ThreadPoolExecutor(max_workers=_READERS) as readers:
        found = readers.map(lambda v: _snapshot(table.io, v), islice(distinct(), limit))
        return [snapshot for snapshot in found if snapshot is not None]
