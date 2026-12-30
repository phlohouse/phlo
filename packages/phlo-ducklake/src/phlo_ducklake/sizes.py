"""What DuckLake tables take up in storage, read from the lakehouse's own catalogue."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import LakeSize, TableSize

from phlo_ducklake.names import TableName

if TYPE_CHECKING:
    from collections.abc import Collection
    from datetime import datetime


def lake_size(
    conn: Any, metadata: str, *, cutoff: datetime, table_names: Collection[str] | None
) -> LakeSize:
    """Add up the files of every table, or of ``table_names``, in one query.

    A file with an end snapshot is used by earlier versions only, and any
    snapshot from before that one may still read it: it can go once the
    snapshot that ended it is older than ``cutoff``.
    """
    files = " UNION ALL ".join(
        f"SELECT table_id, end_snapshot, file_size_bytes, {counts} AS is_data FROM {metadata}.{name}"
        for name, counts in (("ducklake_data_file", 1), ("ducklake_delete_file", 0))
    )
    rows = conn.execute(
        f"WITH files AS ({files}), "
        "sizes AS (SELECT f.table_id, "
        "coalesce(sum(f.file_size_bytes) FILTER (WHERE f.end_snapshot IS NULL), 0) AS now_bytes, "
        "coalesce(sum(f.is_data) FILTER (WHERE f.end_snapshot IS NULL), 0) AS now_files, "
        "coalesce(sum(f.file_size_bytes) FILTER (WHERE f.end_snapshot IS NOT NULL), 0) AS old_bytes, "
        "count(*) FILTER (WHERE f.end_snapshot IS NOT NULL) AS old_files, "
        "coalesce(sum(f.file_size_bytes) FILTER (WHERE CAST(e.snapshot_time AS TIMESTAMPTZ) < ?), 0) AS freeable "
        f"FROM files f LEFT JOIN {metadata}.ducklake_snapshot e ON e.snapshot_id = f.end_snapshot "
        "GROUP BY f.table_id) "
        "SELECT s.schema_name, t.table_name, "
        "t.end_snapshot IS NULL AND s.end_snapshot IS NULL, "
        "coalesce(z.now_bytes, 0), coalesce(z.now_files, 0), coalesce(z.old_bytes, 0), "
        "coalesce(z.old_files, 0), coalesce(z.freeable, 0) "
        f"FROM {metadata}.ducklake_table t "
        f"JOIN {metadata}.ducklake_schema s USING (schema_id) "
        "LEFT JOIN sizes z ON z.table_id = t.table_id ORDER BY 1, 2",
        [cutoff],
    ).fetchall()
    tables: list[TableSize] = []
    loose_bytes = loose_files = 0
    for schema, table, there, now_bytes, now_files, old_bytes, old_files, freeable in rows:
        name = str(TableName(schema, table))
        if not there:
            loose_bytes += int(now_bytes) + int(old_bytes)
            loose_files += int(now_files) + int(old_files)
        elif table_names is None or name in table_names:
            tables.append(
                TableSize(
                    table=name,
                    bytes=int(now_bytes),
                    files=int(now_files),
                    old_bytes=int(old_bytes),
                    old_files=int(old_files),
                    freeable_bytes=int(freeable),
                )
            )
    whole = table_names is None
    return LakeSize(
        tables=tuple(tables),
        loose_bytes=loose_bytes if whole else None,
        loose_files=loose_files if whole else None,
        one_history=True,
    )
