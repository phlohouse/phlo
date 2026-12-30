"""Where the files of the project's tables are, and their catalogue, as its table store says."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from phlo.capabilities.interfaces import FilesHome, MovableCatalogueStore, MovableFilesStore
from phlo.exceptions import PhloConfigError


def _table_store() -> Any:
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import resolve_capability

    discover_capabilities()
    found = resolve_capability("table_store")
    return found.provider if found else None


def files_home() -> FilesHome | None:
    """The place, or None for a table store that cannot name one.

    What is wrong with the project's settings is for whoever reads its tables to say.
    """
    try:
        store = _table_store()
        return store.files_home() if isinstance(store, MovableFilesStore) else None
    except PhloConfigError:
        return None


def catalogue_place() -> dict[str, Any] | None:
    """The service, and the database there, that keep the catalogue; None where no service can.

    They are None while the project keeps it itself. ``services`` are those that could.
    """
    try:
        store = _table_store()
        if not isinstance(store, MovableCatalogueStore):
            return None
        home = store.catalogue_home()
    except PhloConfigError:
        return None
    return {
        "service": home.service if home else None,
        "database": home.database if home else None,
        "place": home.place if home else None,
        "services": [asdict(service) for service in store.catalogue_services()],
    }
