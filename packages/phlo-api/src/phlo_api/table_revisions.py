"""Read and roll back lakehouse tables through the installed table store.

The API never imports a table-format package. It resolves the project's
``table_store`` capability and uses it when the store implements
:class:`phlo.capabilities.TableRevisionStore`; Iceberg does, and any other store
can by implementing the same contract.
"""

from __future__ import annotations

from typing import Any

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import TableRevisionStore, list_capabilities, resolve_capability

from phlo_api.errors import BackendUnavailableError


def table_revision_store() -> TableRevisionStore:
    """Return the table store that reads table revisions, or fail closed."""
    if not list_capabilities("table_store"):
        discover_capabilities()
    resolution = resolve_capability("table_store")
    if resolution is None:
        raise BackendUnavailableError(
            "No table store is installed or selected; install one (for example "
            "'phlo-api[iceberg]') or set capabilities.defaults.table_store."
        )
    if not isinstance(resolution.provider, TableRevisionStore):
        raise BackendUnavailableError(
            f"The {resolution.name!r} table store does not expose table revisions."
        )
    return resolution.provider


def table_catalog(ref: str) -> Any:
    """Return the table catalog for ``ref`` from the installed table store."""
    return table_revision_store().get_catalog(override_ref=ref)


def load_table(identifier: str | tuple[str, ...], ref: str) -> Any:
    """Load one table on ``ref`` through the installed table store."""
    return table_catalog(ref).load_table(identifier)
