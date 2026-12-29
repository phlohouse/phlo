"""The DuckLake catalogue as phlo's ``catalog`` and ``catalog_scanner`` capabilities.

DuckLake versions the whole lakehouse with snapshots and time travel, but has no
branches, so it advertises neither refs nor promotion: write-audit-publish
sensors stay off and nothing tries to stage on a branch.
"""

from __future__ import annotations

from typing import Any

from phlo_ducklake.connection import quote_identifier
from phlo_ducklake.names import TableName
from phlo_ducklake.resource import DuckLakeResource


class DuckLakeCatalog:
    """Read the lakehouse's snapshots, namespaces and tables."""

    def __init__(self, resource: DuckLakeResource | None = None) -> None:
        self._resource = resource or DuckLakeResource()

    @property
    def name(self) -> str:
        return self._resource.catalog_name

    def current_snapshot(self) -> int | None:
        """Return the lakehouse's latest snapshot id."""
        with self._resource.connect(read_only=True) as conn:
            row = conn.execute(
                f"SELECT max(snapshot_id) FROM {quote_identifier(self.name)}.snapshots()"
            ).fetchone()
        return int(row[0]) if row and row[0] is not None else None

    def list_snapshots(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return the lakehouse's snapshots, newest first."""
        with self._resource.connect(read_only=True) as conn:
            rows = conn.execute(
                f"SELECT snapshot_id, snapshot_time, changes FROM "
                f"{quote_identifier(self.name)}.snapshots() ORDER BY snapshot_id DESC LIMIT ?",
                [limit],
            ).fetchall()
        return [
            {
                "snapshot_id": int(snapshot_id),
                "timestamp": timestamp.isoformat() if timestamp else None,
                "changes": changes or {},
            }
            for snapshot_id, timestamp, changes in rows
        ]

    def list_tables(self) -> dict[str, list[str]]:
        """Return table names grouped by namespace."""
        with self._resource.connect(read_only=True) as conn:
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_catalog = ? ORDER BY 1, 2",
                [self.name],
            ).fetchall()
        tables: dict[str, list[str]] = {}
        for namespace, table in rows:
            tables.setdefault(namespace, []).append(table)
        return tables

    def scan_all_tables(self) -> dict[str, list[dict[str, Any]]]:
        """Return every table's metadata grouped by namespace."""
        result: dict[str, list[dict[str, Any]]] = {}
        for namespace, tables in self.list_tables().items():
            for table in tables:
                metadata = self.get_table_metadata(namespace, table)
                if metadata is not None:
                    result.setdefault(namespace, []).append(metadata)
        return result

    def get_table_metadata(self, namespace: str, table_name: str) -> dict[str, Any] | None:
        """Return a table's columns and latest snapshot, or ``None`` when absent."""
        schema = self._resource.observe_table_schema(table_name=f"{namespace}.{table_name}")
        if schema is None:
            return None
        snapshots = self._resource.list_snapshots(table_name=f"{namespace}.{table_name}", limit=1)
        return {
            "name": table_name,
            "namespace": namespace,
            "full_name": str(TableName(namespace, table_name)),
            "schema": {
                "fields": [
                    {"name": f.name, "type": str(f.type), "required": not f.nullable}
                    for f in schema
                ]
            },
            "current_snapshot_id": snapshots[0]["snapshot_id"] if snapshots else None,
            "table_store": "ducklake",
        }
