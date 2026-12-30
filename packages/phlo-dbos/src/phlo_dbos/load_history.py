"""The loaded partitions of a project on DBOS, handed over and accepted (``phlo migrate history``)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from phlo.capabilities.load_history import AssetLoad, NoLoadHistory

from phlo_dbos.engine import open_store
from phlo_dbos.settings import get_settings
from phlo_dbos.store import has_database

if TYPE_CHECKING:
    from collections.abc import Sequence


def list_loads() -> list[AssetLoad]:
    """The newest write of every asset and partition in the run database."""
    url = get_settings().database_url
    if not has_database(url):
        # Opening it would create an empty one.
        raise NoLoadHistory(
            message="DBOS has no run database here: nothing ran in this project yet",
            suggestions=["Set PHLO_DBOS_DATABASE_URL if the runs are kept in a Postgres database"],
        )
    store = open_store()
    try:
        return [
            AssetLoad(
                asset=row["asset"],
                partition=row["partition_key"] or None,
                loaded_at=datetime.fromtimestamp(row["loaded_at"], UTC),
                run_id=row["run_id"],
            )
            for row in store.loads()
        ]
    finally:
        store.close()


def accept_loads(loads: Sequence[AssetLoad]) -> int:
    """Record another orchestrator's loads as done; skips what this project already has."""
    store = open_store()
    try:
        return store.accept_loads(
            [
                {
                    "asset": load.asset,
                    "partition_key": load.partition or "",
                    "loaded_at": load.loaded_at.timestamp(),
                    "run_id": load.run_id,
                }
                for load in loads
            ]
        )
    finally:
        store.close()
