"""Which asset, partition and run a table write belongs to, for stores that record it.

Orchestrator adapters run every asset inside :func:`table_write_scope`, so a
table store can label the commits it makes (DuckLake commit messages, say)
with the logical partition they load, without every write method growing a
correlation argument. A store that keeps no such labels ignores the scope.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Generator


@dataclass(frozen=True, slots=True)
class TableWriteScope:
    """The asset run a table write is part of. Every field may be unknown."""

    asset_key: str | None = None
    partition_key: str | None = None
    run_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return the known fields only."""
        return {key: value for key, value in asdict(self).items() if value}


_SCOPE: ContextVar[TableWriteScope | None] = ContextVar("phlo_table_write_scope", default=None)


@contextmanager
def table_write_scope(
    *, asset_key: str | None, partition_key: str | None, run_id: str | None
) -> Generator[TableWriteScope, None, None]:
    """Make the enclosing asset run known to the table writes made inside the block."""
    scope = TableWriteScope(
        asset_key=asset_key or None, partition_key=partition_key or None, run_id=run_id or None
    )
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def current_table_write_scope() -> TableWriteScope | None:
    """Return the asset run the current table write belongs to, if one is known."""
    return _SCOPE.get()
