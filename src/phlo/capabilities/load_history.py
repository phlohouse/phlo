"""Which assets and partitions an orchestrator has already loaded.

Every orchestrator keeps its own record of that, and a new one starts without
it: moving a project would show each loaded day as missing, and loading a day
again adds its rows a second time to a table that appends. An orchestrator
adapter that implements :class:`LoadHistory` can hand its record over and take
another's in (``phlo migrate history``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from datetime import datetime


@dataclass(frozen=True, slots=True)
class AssetLoad:
    """The newest write of one asset, or of one of its partitions."""

    asset: str
    partition: str | None
    loaded_at: datetime
    run_id: str | None = None

    def __post_init__(self) -> None:
        if self.loaded_at.tzinfo is None:
            raise ValueError("loaded_at needs a timezone")


class NoLoadHistory(PhloConfigError):
    """The orchestrator never ran where its history was looked for."""


@runtime_checkable
class LoadHistory(Protocol):
    """Optional part of an orchestrator adapter: read and accept loads."""

    def list_loads(self) -> list[AssetLoad]:
        """The newest write of every asset and partition.

        A load counts once the asset's data was written, whatever its checks
        said afterwards: the rows are in the table, and writing them again is
        what this record prevents. An asset that itself reported failure is not
        a load. The verdicts travel with the run evidence.
        """
        ...

    def accept_loads(self, loads: Sequence[AssetLoad]) -> int:
        """Record ``loads`` as done without running anything; returns how many were new.

        A load is skipped when this orchestrator already has one at least as new
        for the same asset and partition. ``loaded_at`` is kept, so old data does not look
        fresh, and so is ``run_id``.
        """
        ...


@runtime_checkable
class NewestLoads(Protocol):
    """Optional part of an orchestrator adapter whose runs cannot read its whole history.

    Without it, the newest loads are looked up in :meth:`LoadHistory.list_loads`.
    """

    def newest_loads(self, assets: Collection[str]) -> dict[str, datetime]:
        """When each of these assets last wrote something that readers can see.

        Asked for while a run is going on, and while the orchestrator looks for changes.
        An asset that never wrote anything is left out.
        """
        ...
