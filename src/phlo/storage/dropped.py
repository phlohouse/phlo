"""Tables that were dropped: which there are, and bringing one back.

What a drop leaves behind is for the project's table store to say
(``DroppedTableStore``); no table format or catalogue is named here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import DroppedTable, DroppedTableStore
from phlo.capabilities.model_promotion import TRANSFORMATION_PROVIDER_GROUP
from phlo.capabilities.resolver import resolve_capability
from phlo.exceptions import PhloConfigError
from phlo.installed_packages import entry_points
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

logger = get_logger(__name__)

# How far back a list goes unless someone asks for something else.
LOOK_BACK_DAYS = 30


def dropped_table_store() -> DroppedTableStore:
    """The project's table store; PhloConfigError when a drop there is final."""
    found = resolve_capability("table_store")
    if found is None:
        raise PhloConfigError(message="This project has no table store")
    if not isinstance(found.provider, DroppedTableStore):
        raise PhloConfigError(
            message=f"The table store {found.name} cannot bring back a table that was dropped"
        )
    return found.provider


def _working_tables() -> Callable[[str], bool]:
    """Whether a name is of a table that a build makes for a moment and then drops."""
    checks: list[Callable[[str], bool]] = []
    for entry_point in entry_points(group=TRANSFORMATION_PROVIDER_GROUP):
        try:
            checks.append(entry_point.load()().is_working_table)
        except Exception:  # noqa: BLE001  # reason: one broken provider must not hide the list
            logger.warning("working_tables_unknown", provider=entry_point.name, exc_info=True)
    return lambda name: any(check(name) for check in checks)


def dropped_report(
    days: int = LOOK_BACK_DAYS,
    *,
    ref: str | None = None,
    shown: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """The tables dropped in the last ``days`` that can be brought back, the last one first.

    ``shown`` leaves out the names that it is false for. ``name_taken`` says that
    there is a table of that name again, so the dropped one needs another.
    """
    store = dropped_table_store()
    working = _working_tables()
    found = list(
        store.dropped_tables(
            since=datetime.now(UTC) - timedelta(days=days),
            ignored=lambda name: working(name) or (shown is not None and not shown(name)),
            override_ref=ref,
        )
    )
    taken = store.names_in_use([one.table for one in found], override_ref=ref) if found else set()
    return [
        {
            "table": one.table,
            "drop_id": one.drop_id,
            "dropped_at": one.dropped_at.astimezone(UTC).isoformat(),
            "dropped_by": one.dropped_by,
            "kept_until": one.kept_until and one.kept_until.astimezone(UTC).isoformat(),
            "name_taken": one.table in taken,
        }
        for one in found
    ]


def undrop(
    table: str,
    *,
    as_name: str | None = None,
    drop_id: str | None = None,
    by: str | None = None,
    ref: str | None = None,
) -> str:
    """Bring ``table`` back as it was at its latest drop, and return the name that it has.

    ``drop_id`` names the drop that someone saw in a list, and refuses when
    another one came after it. Raises ``LookupError`` when there is nothing to
    bring back, ``TableNameTaken`` when the name is in use, ``PermissionError``
    when the ref refuses direct writes and PhloConfigError when the store cannot
    do this.
    """
    for name in filter(None, (table, as_name)):
        # A store may read more parts as a table of another name than the one that was checked.
        if '"' in name:
            raise LookupError(
                f"{name} has a dot or a quote in its name, so phlo cannot bring it back."
            )
        if len(parts := name.split(".")) != 2 or not all(parts):
            raise LookupError(f"Name {name} with its schema, as schema.table.")
    store = dropped_table_store()
    dropped: DroppedTable | None = next(
        store.dropped_tables(table_name=table, override_ref=ref), None
    )
    if dropped is None:
        raise LookupError(f"There is no dropped table called {table} to bring back.")
    if drop_id is not None and dropped.drop_id != drop_id:
        raise LookupError(f"{table} was brought back, or dropped again, meanwhile.")
    return store.restore_dropped_table(dropped=dropped, as_name=as_name, by=by, override_ref=ref)
