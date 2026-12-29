"""DuckLake tables in the snapshot-table shape ``TableRevisionStore`` readers use.

Observatory reads table history, schemas, row counts and sizes through
:class:`phlo.capabilities.TableRevisionStore`: a catalogue whose ``load_table``
returns a table with ``snapshots()``, ``current_snapshot()``, ``schemas()``,
``metadata`` and ``metadata_location``. This module gives a DuckLake table
that shape, read from the lakehouse's own metadata at the moment it is loaded.

DuckLake versions the whole lakehouse, so a table's history is the lakehouse snapshots
that changed it. Row counts are exact (counted at each snapshot), so delete
totals are reported as zero. The lakehouse has no refs: only ``main`` is served.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo_ducklake.connection import by_a_person
from phlo_ducklake.dropped import NamedRange, names_of
from phlo_ducklake.names import TableName

if TYPE_CHECKING:
    from phlo_ducklake.resource import DuckLakeResource
    from phlo_ducklake.settings import DuckLakeSettings

# Newest snapshots described per table; older ones stay readable with SQL.
HISTORY_LIMIT = 100


@dataclass(frozen=True)
class Operation:
    value: str


@dataclass(frozen=True)
class Summary:
    operation: Operation
    additional_properties: dict[str, str]


@dataclass(frozen=True)
class Field:
    field_id: int
    name: str
    field_type: str
    required: bool
    doc: str | None = None


@dataclass(frozen=True)
class Schema:
    schema_id: int
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: int
    timestamp_ms: int
    parent_snapshot_id: int | None
    schema_id: int
    sequence_number: int
    summary: Summary
    manifest_list: str | None = None


@dataclass(frozen=True)
class SortOrder:
    fields: tuple[Any, ...] = ()


@dataclass(frozen=True)
class Metadata:
    current_snapshot_id: int | None
    current_schema_id: int
    schemas: list[Schema]


@dataclass
class DuckLakeTableRevision:
    """One table's history, read when the table was loaded."""

    identifier: str
    metadata_location: str
    _snapshots: list[Snapshot] = field(default_factory=list)
    _schemas: dict[int, Schema] = field(default_factory=dict)
    _current_schema_id: int = 0

    def snapshots(self) -> list[Snapshot]:
        return list(self._snapshots)

    def current_snapshot(self) -> Snapshot | None:
        return self._snapshots[-1] if self._snapshots else None

    def snapshot_by_id(self, snapshot_id: int) -> Snapshot | None:
        return next((s for s in self._snapshots if s.snapshot_id == int(snapshot_id)), None)

    def schemas(self) -> dict[int, Schema]:
        return dict(self._schemas)

    def schema(self) -> Schema:
        return self._schemas[self._current_schema_id]

    def sort_order(self) -> SortOrder:
        return SortOrder()

    @property
    def metadata(self) -> Metadata:
        current = self.current_snapshot()
        return Metadata(
            current_snapshot_id=current.snapshot_id if current else None,
            current_schema_id=self._current_schema_id,
            schemas=list(self._schemas.values()),
        )


def _operation(changes: dict[str, Any]) -> str:
    kinds = set(changes)
    if any(kind.startswith("created_table") for kind in kinds):
        return "append"
    if any(kind.startswith("tables_dropped") for kind in kinds):
        return "overwrite"
    deleted = any("delete" in kind for kind in kinds)
    inserted = any("insert" in kind for kind in kinds)
    if deleted and inserted:
        return "overwrite"
    if deleted:
        return "delete"
    return "append" if inserted else "replace"


class DuckLakeRevisionCatalog:
    """``load_table`` for the lakehouse's ``main`` (its only ref)."""

    def __init__(self, resource: DuckLakeResource) -> None:
        self._resource = resource

    def load_table(self, identifier: str | tuple[str, ...]) -> DuckLakeTableRevision:
        text = identifier if isinstance(identifier, str) else ".".join(identifier)
        name = self._resource._name(text)
        with self._resource.connect(read_only=True) as conn:
            return read_table_revision(conn, self._resource.settings, name)


def _numbered(columns: list[tuple[Any, ...]], ends: dict[int, int | None]) -> list[tuple[Any, ...]]:
    """The columns with one number for the same column in each table that it was in.

    DuckLake counts the columns anew in every table. ``ends`` has the snapshot that each
    table ended in, the oldest first. A column that the next one has by name is the same.
    """
    numbers: dict[tuple[int, int], int] = {}
    last: dict[str, int] = {}
    for table_id, ended in ends.items():
        own = sorted((row for row in columns if row[0] == table_id), key=lambda row: row[5])
        started = min((row[5] for row in own), default=0)
        now: dict[str, int] = {}
        for _table, column_id, name, _type, _null, begin, end in own:
            key = (table_id, column_id)
            if key not in numbers:
                known = last.get(name) if begin == started else None
                # The first table keeps the numbers that DuckLake gave.
                new = max([*numbers.values(), column_id]) + 1 if last else column_id
                numbers[key] = new if known is None else known
            if end is None or end == ended:
                now[name] = numbers[key]
        last = now or last
    return [(numbers[row[0], row[1]], *row[2:]) for row in columns]


@dataclass(frozen=True)
class _Version:
    """A table as it was in one snapshot of the lakehouse."""

    snapshot_id: int
    named: NamedRange


# The rows that a table had in a snapshot never change, so each version is counted once.
# The time of the snapshot tells a lakehouse from another that was made in the same place.
_ROW_COUNTS_KEPT = 50_000
_row_counts_kept: OrderedDict[tuple[str, str, int, int, str], int] = OrderedDict()
_row_counts_lock = threading.Lock()


def _row_counts(
    conn: Any, settings: DuckLakeSettings, versions: list[_Version], times: dict[int, str]
) -> dict[int, int]:
    """The rows of each version, counting only those that were not counted before."""
    lake = (settings.attach_path(), str(settings.metadata_schema()))
    keys = {
        version.snapshot_id: (
            *lake,
            version.named.table_id,
            version.snapshot_id,
            times.get(version.snapshot_id, ""),
        )
        for version in versions
    }
    with _row_counts_lock:
        counts = {
            number: _row_counts_kept[key] for number, key in keys.items() if key in _row_counts_kept
        }
    catalog = settings.ducklake_catalog_name
    missing = [version for version in versions if version.snapshot_id not in counts]
    if missing:
        counted = conn.execute(
            " UNION ALL ".join(
                f"SELECT {version.snapshot_id}, count(*) FROM "
                f"{TableName(version.named.namespace, version.named.table).qualified(catalog)} "
                f"AT (VERSION => {version.snapshot_id})"
                for version in missing
            )
        ).fetchall()
        with _row_counts_lock:
            for snapshot_id, count in counted:
                counts[int(snapshot_id)] = int(count)
                if keys[int(snapshot_id)][-1]:
                    _row_counts_kept[keys[int(snapshot_id)]] = int(count)
            while len(_row_counts_kept) > _ROW_COUNTS_KEPT:
                _row_counts_kept.popitem(last=False)
    return counts


def _file_sizes(
    conn: Any, metadata: str, table_ids: list[int], snapshots: list[int]
) -> dict[int, int]:
    """The bytes in the files of each version."""
    return {
        int(snapshot_id): int(size)
        for snapshot_id, size in conn.execute(
            "SELECT v.snapshot_id, coalesce(sum(f.file_size_bytes), 0) "
            "FROM (SELECT unnest(?::BIGINT[]) AS snapshot_id) v "
            f"JOIN {metadata}.ducklake_data_file f ON list_contains(?::BIGINT[], f.table_id) "
            "AND f.begin_snapshot <= v.snapshot_id "
            "AND (f.end_snapshot IS NULL OR f.end_snapshot > v.snapshot_id) GROUP BY 1",
            [snapshots, table_ids],
        ).fetchall()
    }


def read_table_revision(
    conn: Any, settings: DuckLakeSettings, name: TableName
) -> DuckLakeTableRevision:
    """Describe ``name``'s current incarnation and the snapshots that changed it."""
    from phlo_ducklake.resource import _table_snapshots

    catalog = settings.ducklake_catalog_name
    metadata = settings.metadata_database()
    names = names_of(conn, metadata, name)
    if not names:
        raise LookupError(f"Table {name} does not exist in the lakehouse")
    table_id = names[0].table_id
    ids = sorted({named.table_id for named in names})
    history = list(
        reversed(_table_snapshots(conn, settings, name, limit=HISTORY_LIMIT, names=names))
    )
    columns = conn.execute(
        "SELECT table_id, column_id, column_name, column_type, nulls_allowed, begin_snapshot, "
        "end_snapshot "
        f"FROM {metadata}.ducklake_column WHERE list_contains(?::BIGINT[], table_id) "
        "AND parent_column IS NULL ORDER BY column_order",
        [ids],
    ).fetchall()
    # The newest name of each table comes first, and says when the table ended.
    ends: dict[int, int | None] = {}
    for named in names:
        ends.setdefault(named.table_id, named.end)
    columns = _numbered(columns, dict(reversed(ends.items())))
    details = {
        int(snapshot_id): (snapshot_time, author, extra)
        for snapshot_id, snapshot_time, author, extra in conn.execute(
            f"SELECT s.snapshot_id, s.snapshot_time, c.author, c.commit_extra_info "
            f"FROM {metadata}.ducklake_snapshot s "
            f"LEFT JOIN {metadata}.ducklake_snapshot_changes c USING (snapshot_id) "
            "WHERE list_contains(?::BIGINT[], s.snapshot_id)",
            [[int(entry["snapshot_id"]) for entry in history]],
        ).fetchall()
    }
    versions = [
        # The table can have had another name then.
        _Version(
            int(entry["snapshot_id"]),
            next((named for named in names if named.covers(int(entry["snapshot_id"]))), names[0]),
        )
        for entry in history
    ]
    rows = _row_counts(
        conn, settings, versions, {number: str(told[0]) for number, told in details.items()}
    )
    sizes = _file_sizes(conn, metadata, ids, [version.snapshot_id for version in versions])
    schemas: dict[int, Schema] = {}
    schema_ids: dict[tuple[Field, ...], int] = {}
    snapshots: list[Snapshot] = []
    parent: int | None = None
    for entry in history:
        snapshot_id = int(entry["snapshot_id"])
        fields = tuple(
            Field(
                field_id=int(column_id),
                name=column_name,
                field_type=str(column_type),
                required=not bool(nulls_allowed),
            )
            for column_id, column_name, column_type, nulls_allowed, begin, end in columns
            if int(begin) <= snapshot_id and (end is None or int(end) > snapshot_id)
        )
        schema_id = schema_ids.setdefault(fields, len(schema_ids))
        schemas.setdefault(schema_id, Schema(schema_id=schema_id, fields=fields))
        snapshot_time, author, extra = details.get(snapshot_id, (None, None, None))
        changes = entry.get("changes") or {}
        row_count, bytes_in_files = rows[snapshot_id], sizes.get(snapshot_id, 0)
        properties = {
            "total-records": str(row_count),
            "total-position-deletes": "0",
            "total-equality-deletes": "0",
            "ducklake-changes": entry.get("operation") or "",
        }
        # A few rows are kept in the catalogue itself, and take no room in any file.
        if bytes_in_files or not row_count:
            properties["total-files-size"] = str(bytes_in_files)
        if author:
            properties["author"] = str(author)
            if by_a_person(extra):
                properties["phlo.changed_by"] = str(author)
        snapshots.append(
            Snapshot(
                snapshot_id=snapshot_id,
                timestamp_ms=int(_as_datetime(snapshot_time).timestamp() * 1000),
                parent_snapshot_id=parent,
                schema_id=schema_id,
                sequence_number=snapshot_id,
                summary=Summary(Operation(_operation(changes)), properties),
            )
        )
        parent = snapshot_id
    current_fields = tuple(
        Field(
            field_id=int(column_id),
            name=column_name,
            field_type=str(column_type),
            required=not bool(nulls_allowed),
        )
        for column_id, column_name, column_type, nulls_allowed, _begin, end in columns
        if end is None
    )
    current_schema_id = schema_ids.setdefault(current_fields, len(schema_ids))
    schemas.setdefault(current_schema_id, Schema(current_schema_id, current_fields))
    latest = snapshots[-1].snapshot_id if snapshots else 0
    return DuckLakeTableRevision(
        identifier=str(name),
        metadata_location=f"ducklake:{catalog}/{table_id}@{latest}",
        _snapshots=snapshots,
        _schemas=schemas,
        _current_schema_id=current_schema_id,
    )


def _as_datetime(value: Any) -> Any:
    from datetime import UTC, datetime

    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        parsed = datetime.fromisoformat(value.replace(" ", "T", 1))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return datetime.fromtimestamp(0, UTC)
