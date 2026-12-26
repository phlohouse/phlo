"""Where the files of the project's tables are, as far as its table store can say."""

from __future__ import annotations

from phlo.capabilities.interfaces import FilesHome, MovableFilesStore
from phlo.exceptions import PhloConfigError


def files_home() -> FilesHome | None:
    """The place, or None for a table store that cannot name one.

    What is wrong with the project's settings is for whoever reads its tables to say.
    """
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import resolve_capability

    discover_capabilities()
    try:
        found = resolve_capability("table_store")
        if found is None or not isinstance(found.provider, MovableFilesStore):
            return None
        return found.provider.files_home()
    except PhloConfigError:
        return None
