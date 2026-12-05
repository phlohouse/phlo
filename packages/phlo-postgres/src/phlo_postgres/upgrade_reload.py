"""How ``phlo upgrade`` moves PostgreSQL across a major version.

The new server cannot read the old data directory, so the upgrade's backup
(dumped from the old server) is loaded into a freshly initialised one.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from phlo.upgrade.migrations import DataReload


def reload_from_backup(
    root: Path, backup_id: str, progress: Callable[[str], None]
) -> dict[str, Any]:
    from phlo.backup import replace_postgres_data

    return replace_postgres_data(root, backup_id, progress=progress)


DATA_RELOADS = DataReload(
    service="postgres",
    reload=reload_from_backup,
    restore_options={"fresh_postgres": True},
)
