"""Tables that were dropped, and bringing them back.

Dropping an Iceberg table takes its name out of the catalogue and leaves its
files. A catalogue that still knows the name and the metadata file
(:class:`~phlo.capabilities.interfaces.CatalogDroppedTables`) can list the
table again. No catalogue is named here.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from phlo.capabilities import resolve_capability
from phlo.capabilities.interfaces import CatalogDroppedTables, DroppedTable
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterator

logger = get_logger(__name__)

_READERS = 16


def dropping_catalog() -> CatalogDroppedTables:
    """The project's catalogue; PhloConfigError when it forgets a table that is dropped."""
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()
    found = resolve_capability("catalog")
    if found is None or not isinstance(found.provider, CatalogDroppedTables):
        name = f"The catalogue {found.name}" if found else "The catalogue of this project"
        raise PhloConfigError(
            message=f"{name} does not remember tables that were dropped, so none can be brought back"
        )
    return found.provider


def restore_dropped_table(dropped: DroppedTable, *, as_name: str, by: str | None, ref: str) -> str:
    """Check that the table's files are all there, and list it in the catalogue again."""
    from phlo_iceberg.catalog import get_catalog
    from phlo_iceberg.tables import _require_direct_write

    _require_direct_write(ref)
    catalog = dropping_catalog()
    _require_files(get_catalog(ref=ref), dropped)
    catalog.restore_dropped_table(dropped, ref=ref, as_name=as_name, by=by)
    logger.info("iceberg_table_undropped", table_name=dropped.table, restored_as=as_name, ref=ref)
    return as_name


def _require_files(catalog: Any, dropped: DroppedTable) -> None:
    """Refuse a table that would come back without all of its rows."""
    from pyiceberg.io import load_file_io
    from pyiceberg.serializers import FromInputFile

    location = str(dropped.location)
    io = load_file_io(catalog.properties, location)
    try:
        metadata = FromInputFile.table_metadata(io.new_input(location))
        snapshot = metadata.current_snapshot()
        paths = {
            str(entry.data_file.file_path)
            for manifest in (snapshot.manifests(io) if snapshot else [])
            for entry in manifest.fetch_manifest_entry(io)
        }
    except FileNotFoundError as exc:
        raise LookupError(_gone(dropped)) from exc
    with ThreadPoolExecutor(max_workers=_READERS) as readers:
        there: Iterator[bool] = readers.map(lambda path: io.new_input(path).exists(), paths)
        missing = sum(not exists for exists in there)
    if missing:
        logger.warning(
            "iceberg_undrop_files_missing", table_name=dropped.table, files=len(paths), gone=missing
        )
        raise LookupError(_gone(dropped))


def _gone(dropped: DroppedTable) -> str:
    return (
        f"Some files of {dropped.table} were deleted since it was dropped, "
        "so it cannot be brought back."
    )
