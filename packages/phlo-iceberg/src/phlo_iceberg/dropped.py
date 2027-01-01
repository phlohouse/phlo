"""Tables that were dropped, and bringing them back.

Dropping an Iceberg table takes its name out of the catalogue and leaves its
files. A catalogue that still knows the name and the metadata file
(:class:`~phlo.capabilities.interfaces.CatalogDroppedTables`) can list the
table again. No catalogue is named here.
"""

from __future__ import annotations

from phlo.capabilities import resolve_capability
from phlo.capabilities.interfaces import CatalogDroppedTables, DroppedTable
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from pyiceberg.io import load_file_io

from phlo_iceberg.old_versions import whole_version

logger = get_logger(__name__)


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
    metadata_location = str(dropped.location)
    io = load_file_io(get_catalog(ref=ref).properties, metadata_location)
    with whole_version(io, metadata_location) as missing:
        if missing:
            logger.warning(
                "iceberg_undrop_files_missing", table_name=dropped.table, missing=missing
            )
            raise LookupError(
                f"Some files of {dropped.table} were deleted since it was dropped, "
                "so it cannot be brought back."
            )
        catalog.restore_dropped_table(dropped, ref=ref, as_name=as_name, by=by)
    logger.info("iceberg_table_undropped", table_name=dropped.table, restored_as=as_name, ref=ref)
    return as_name
