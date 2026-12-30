"""Tables that were dropped, for the few minutes that ClickHouse keeps them.

An Atomic database, which is the default, deletes a dropped table's files only
after ``database_atomic_delay_before_drop_table_sec``: 8 minutes unless the
server says otherwise. Until then ``UNDROP TABLE`` lists the same files again.
A table dropped with ``SYNC`` is gone at once, and never shows here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from phlo.capabilities.interfaces import DroppedTable, TableNameTaken

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator

_DELAY = (
    "SELECT toInt64(value) FROM system.server_settings "
    "WHERE name = 'database_atomic_delay_before_drop_table_sec'"
)
# What CREATE OR REPLACE calls the table that it replaced, right before it drops it, and where
# a materialized view keeps its rows, which comes back only with the view.
_HIDDEN = ("_tmp_replace_", ".inner")


class Server(Protocol):
    """What this module asks of a ClickHouse resource."""

    def execute(self, sql: str, params: Iterable[object] | None = None) -> list[list[Any]]: ...

    def command(self, sql: str) -> Any: ...

    def escaped_name(self, table_name: str) -> tuple[str, str]: ...


def dropped_tables(
    store: Server,
    *,
    since: datetime | None,
    table_name: str | None,
    ignored: Callable[[str], bool] | None,
) -> Iterator[DroppedTable]:
    """Yield the tables that ClickHouse has not deleted yet, the last one dropped first."""
    seen: set[str] = set()
    # ``table_dropped_time`` is when ClickHouse deletes the table, not when somebody dropped it.
    for database, table, uuid, until, delay in store.execute(
        "SELECT database, table, toString(uuid), toUnixTimestamp(table_dropped_time), "
        f"({_DELAY}) FROM system.dropped_tables WHERE database != 'system' "
        # A table of a dropped database has no place to come back to.
        "AND database IN (SELECT name FROM system.databases) "
        "ORDER BY table_dropped_time DESC, index DESC"
    ):
        name = f"{database}.{table}"
        kept_until = datetime.fromtimestamp(int(until), UTC)
        at = kept_until - timedelta(seconds=int(delay or 0))
        if (
            name in seen
            or str(table).startswith(_HIDDEN)
            or table_name not in (None, name)
            or (since is not None and at < since)
            or (ignored is not None and ignored(name))
        ):
            continue
        seen.add(name)
        yield DroppedTable(table=name, drop_id=str(uuid), dropped_at=at, kept_until=kept_until)


def names_in_use(store: Server, names: Collection[str]) -> set[str]:
    """Those of ``names`` that a table or a view has."""
    return {
        name
        for name in names
        if store.execute(
            "SELECT 1 FROM system.tables WHERE database = %s AND name = %s", name.split(".", 1)
        )
    }


def restore_dropped_table(store: Server, dropped: DroppedTable, as_name: str) -> str:
    """List a dropped table again, and give it its new name when it gets another."""
    latest = next(
        dropped_tables(store, since=None, table_name=dropped.table, ignored=None),
        None,
    )
    if latest is None or latest.drop_id != dropped.drop_id:
        raise LookupError(
            f"{dropped.table} cannot be brought back anymore. ClickHouse deletes a dropped table "
            "after a few minutes."
        )
    # ClickHouse only brings a table back under its old name, so that has to be free too.
    for name in dict.fromkeys((dropped.table, as_name)):
        if names_in_use(store, [name]):
            moved = (
                "" if name == as_name else " ClickHouse needs that name for a moment: rename it."
            )
            raise TableNameTaken(f"There is a table called {name} already.{moved}")
    old = ".".join(store.escaped_name(dropped.table))
    store.command(f"UNDROP TABLE {old} UUID '{dropped.drop_id}'")
    if as_name != dropped.table:
        database, table = store.escaped_name(as_name)
        store.command(f"CREATE DATABASE IF NOT EXISTS {database}")
        store.command(f"RENAME TABLE {old} TO {database}.{table}")
    return as_name
