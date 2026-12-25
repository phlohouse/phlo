"""Tables that were dropped from the lake, and bringing them back.

DuckLake keeps what a table was in every snapshot until that snapshot expires,
so the last one before the drop still has the rows. They are copied into a new
table. Listing the old files again would be quicker, but DuckLake deletes them
when the snapshots of the old table expire, and the new one would lose its rows.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from phlo.capabilities.interfaces import DroppedTable, TableNameTaken

from phlo_ducklake.connection import CHANGED_WITH_SQL, by_a_person, quote_identifier, quote_literal
from phlo_ducklake.names import TableName

# In the commit that brings a table back: the id that the table had before.
UNDROPPED = "undropped"


@dataclass(frozen=True, slots=True)
class NamedRange:
    """The name that a table had from one snapshot until another, which is None for now."""

    table_id: int
    begin: int
    end: int | None
    namespace: str
    table: str

    def covers(self, snapshot: int) -> bool:
        return self.begin <= snapshot and (self.end is None or snapshot < self.end)


def _ranges(conn: Any, metadata: str, where: str, values: list[Any]) -> list[NamedRange]:
    return [
        NamedRange(int(table_id), int(begin), None if end is None else int(end), schema, name)
        for table_id, begin, end, schema, name in conn.execute(
            "SELECT DISTINCT t.table_id, t.begin_snapshot, t.end_snapshot, s.schema_name, "
            f"t.table_name FROM {metadata}.ducklake_table t "
            f"JOIN {metadata}.ducklake_schema s ON s.schema_id = t.schema_id "
            f"WHERE {where} ORDER BY t.begin_snapshot DESC",
            values,
        ).fetchall()
    ]


def names_of(conn: Any, metadata: str, name: TableName) -> list[NamedRange]:
    """Every name that the table called ``name`` has had, the newest first.

    A table that was brought back is a new one to DuckLake, and so is one that was
    built again. Its history goes on in the table that it was before.
    """
    found = _ranges(
        conn,
        metadata,
        "s.schema_name = ? AND t.table_name = ? AND t.end_snapshot IS NULL "
        "AND s.end_snapshot IS NULL",
        [name.namespace, name.table],
    )
    ranges: list[NamedRange] = []
    table_id = found[0].table_id if found else None
    while table_id is not None:
        older = _ranges(conn, metadata, "t.table_id = ?", [table_id])
        ranges.extend(older)
        table_id = _before(conn, metadata, older[-1]) if older else None
    return ranges


def _before(conn: Any, metadata: str, first: NamedRange) -> int | None:
    """The table that this one took the place of."""
    # CREATE OR REPLACE ends one table and begins another in the same snapshot.
    replaced = _ranges(
        conn,
        metadata,
        "s.schema_name = ? AND t.table_name = ? AND t.end_snapshot = ? AND t.table_id < ?",
        [first.namespace, first.table, first.begin, first.table_id],
    )
    return replaced[0].table_id if replaced else _undropped_in(conn, metadata, first.begin)


def _undropped_in(conn: Any, metadata: str, snapshot: int) -> int | None:
    # All rows: a result that is still open would keep the catalogue from committing.
    rows = conn.execute(
        f"SELECT commit_extra_info FROM {metadata}.ducklake_snapshot_changes WHERE snapshot_id = ?",
        [snapshot],
    ).fetchall()
    return _undropped(rows[0][0]) if rows else None


def _undropped(extra: Any) -> int | None:
    try:
        table_id = json.loads(extra or "{}").get(UNDROPPED)
    except (AttributeError, TypeError, ValueError):
        return None
    return table_id if isinstance(table_id, int) else None


def dropped_tables(
    conn: Any,
    metadata: str,
    *,
    since: datetime | None,
    table: str | None,
    ignored: Callable[[str], bool] | None,
) -> Iterator[DroppedTable]:
    """Yield the tables that a snapshot from before their drop still holds."""
    undone = {
        _undropped(extra)
        for (extra,) in conn.execute(
            f"SELECT commit_extra_info FROM {metadata}.ducklake_snapshot_changes "
            f"WHERE commit_extra_info LIKE '%\"{UNDROPPED}\"%'"
        ).fetchall()
    }
    # A build can have expired the snapshot of the drop itself; the next one tells the time.
    rows = conn.execute(
        "WITH last_name AS (SELECT t.table_id, t.schema_id, t.table_name, t.begin_snapshot, "
        "t.end_snapshot, row_number() OVER (PARTITION BY t.table_id ORDER BY t.begin_snapshot "
        f"DESC) AS newest FROM {metadata}.ducklake_table t), "
        "gone AS (SELECT DISTINCT n.*, s.schema_name FROM last_name n "
        f"JOIN {metadata}.ducklake_schema s ON s.schema_id = n.schema_id "
        "WHERE n.newest = 1 AND n.end_snapshot IS NOT NULL), "
        "dated AS (SELECT g.*, "
        f"(SELECT min(a.snapshot_id) FROM {metadata}.ducklake_snapshot a "
        "WHERE a.snapshot_id >= g.end_snapshot) AS noted FROM gone g "
        f"WHERE EXISTS (SELECT 1 FROM {metadata}.ducklake_snapshot b "
        "WHERE b.snapshot_id >= g.begin_snapshot AND b.snapshot_id < g.end_snapshot)) "
        "SELECT d.table_id, d.schema_name, d.table_name, "
        "CAST(n.snapshot_time AS TIMESTAMPTZ), c.author, c.commit_extra_info "
        f"FROM dated d JOIN {metadata}.ducklake_snapshot n ON n.snapshot_id = d.noted "
        f"LEFT JOIN {metadata}.ducklake_snapshot_changes c ON c.snapshot_id = d.end_snapshot "
        # CREATE OR REPLACE ends one table and begins another in the same snapshot.
        f"WHERE NOT EXISTS (SELECT 1 FROM {metadata}.ducklake_table r "
        "WHERE r.schema_id = d.schema_id AND r.table_name = d.table_name "
        "AND r.begin_snapshot = d.end_snapshot AND r.table_id <> d.table_id) "
        "ORDER BY d.end_snapshot DESC, d.table_id DESC"
    ).fetchall()
    seen: set[str] = set()
    for table_id, schema, table_name, dropped_at, author, extra in rows:
        name = str(TableName(schema, table_name))
        if (
            name in seen
            or int(table_id) in undone
            or (table is not None and name.lower() != table.lower())
            or (since is not None and dropped_at < since)
            or (ignored is not None and ignored(name))
        ):
            continue
        seen.add(name)
        yield DroppedTable(
            table=name,
            drop_id=str(table_id),
            dropped_at=dropped_at,
            dropped_by=str(author) if author and by_a_person(extra) else None,
        )


def names_in_use(conn: Any, catalog: str, names: Collection[str]) -> set[str]:
    """Those of ``names`` that a table or a view has, whatever the case of its letters."""
    there = {
        str(TableName(schema, table)).lower()
        for schema, table in conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_catalog = ?",
            [catalog],
        ).fetchall()
    }
    return {name for name in names if name.lower() in there}


def bringing_back(
    conn: Any, *, catalog: str, metadata: str, table_id: int, name: TableName, by: str | None
) -> list[str]:
    """The SQL that makes ``name`` out of what the dropped table ``table_id`` was.

    It runs in one transaction. Reading the catalogue inside of that would keep
    a SQLite catalogue from committing, so all of it is read here.
    """
    if names_in_use(conn, catalog, [str(name)]):
        raise TableNameTaken(f"There is a table called {name} already.")
    last = _ranges(conn, metadata, "t.table_id = ?", [table_id])[0]
    [(version,)] = conn.execute(
        f"SELECT max(snapshot_id) FROM {metadata}.ducklake_snapshot "
        "WHERE snapshot_id >= ? AND snapshot_id < ?",
        [last.begin, last.end],
    ).fetchall()
    if version is None:
        raise LookupError(
            f"The old versions of {last.namespace}.{last.table} were deleted since it was "
            "dropped, so it cannot be brought back."
        )
    old = f"{TableName(last.namespace, last.table).qualified(catalog)} AT (VERSION => {version})"
    new = name.qualified(catalog)
    columns = ", ".join(
        f"{quote_identifier(column)} {kind}"
        + (" NOT NULL" if null == "NO" else "")
        + (f" DEFAULT {default}" if default is not None else "")
        for column, kind, null, _key, default, _extra in conn.execute(
            f"DESCRIBE SELECT * FROM {old}"
        ).fetchall()
    )
    lake = quote_identifier(catalog)
    note: dict[str, Any] = {"operation": "undrop", "table": str(name), UNDROPPED: table_id}
    if by:
        note |= CHANGED_WITH_SQL
    said = (by or "phlo", f"undrop {last.namespace}.{last.table}", json.dumps(note, sort_keys=True))
    author, message, extra = map(quote_literal, said)
    return [
        f"CREATE SCHEMA IF NOT EXISTS {lake}.{quote_identifier(name.namespace)}",
        f"CREATE TABLE {new} ({columns})",
        *_layout(conn, metadata, table_id, int(version), new),
        f"INSERT INTO {new} SELECT * FROM {old}",
        f"CALL {lake}.set_commit_message({author}, {message}, extra_info => {extra})",
    ]


def _layout(conn: Any, metadata: str, table_id: int, version: int, new: str) -> Iterator[str]:
    """How the table was partitioned and sorted, and what was noted about it, as SQL."""

    def rows(select: str, source: str) -> list[tuple[Any, ...]]:
        return conn.execute(
            f"SELECT {select} FROM {source} AND x.begin_snapshot <= {version} "
            f"AND (x.end_snapshot IS NULL OR x.end_snapshot > {version}) ORDER BY 1"
        ).fetchall()

    names = {
        int(column_id): str(column)
        for column_id, column in rows(
            "x.column_id, x.column_name",
            f"{metadata}.ducklake_column x WHERE x.table_id = {table_id} "
            "AND x.parent_column IS NULL",
        )
    }
    partitions = [
        _transformed(str(transform), quote_identifier(names[int(column_id)]))
        for _at, column_id, transform in rows(
            "p.partition_key_index, p.column_id, p.transform",
            f"{metadata}.ducklake_partition_column p JOIN {metadata}.ducklake_partition_info x "
            f"USING (partition_id, table_id) WHERE x.table_id = {table_id}",
        )
    ]
    if partitions:
        yield f"ALTER TABLE {new} SET PARTITIONED BY ({', '.join(partitions)})"
    sorting = [
        f"{expression} {direction} {str(nulls).replace('_', ' ')}"
        for _at, expression, direction, nulls in rows(
            "e.sort_key_index, e.expression, e.sort_direction, e.null_order",
            f"{metadata}.ducklake_sort_expression e JOIN {metadata}.ducklake_sort_info x "
            f"USING (sort_id, table_id) WHERE x.table_id = {table_id}",
        )
    ]
    if sorting:
        yield f"ALTER TABLE {new} SET SORTED BY ({', '.join(sorting)})"
    for (comment,) in rows(
        "x.value", f"{metadata}.ducklake_tag x WHERE x.object_id = {table_id} AND x.key = 'comment'"
    ):
        yield f"COMMENT ON TABLE {new} IS {quote_literal(str(comment))}"
    for column_id, comment in rows(
        "x.column_id, x.value",
        f"{metadata}.ducklake_column_tag x WHERE x.table_id = {table_id} AND x.key = 'comment'",
    ):
        if column := names.get(int(column_id)):
            yield (
                f"COMMENT ON COLUMN {new}.{quote_identifier(column)} "
                f"IS {quote_literal(str(comment))}"
            )


def _transformed(transform: str, column: str) -> str:
    if transform == "identity":
        return column
    if transform.startswith("bucket("):
        return f"bucket({transform[len('bucket(') : -1]}, {column})"
    return f"{transform}({column})"
