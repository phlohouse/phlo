"""Where each column of a dbt model comes from, for the lineage that phlo keeps.

The SQL of a model says it, also for a column with a new name. A model whose SQL phlo
cannot follow is matched by the names of its columns, which its description lists.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from phlo.column_origins import ALL, Origin
from phlo.dbt_manifest import node_table
from phlo.model_columns import ModelColumns, followed

from phlo_dbt.model_queries import queries_in

# How a mapping was found.
FROM_SQL = "dbt_sql"
BY_NAME = "dbt_heuristic"


def extract_column_lineage(
    manifest: Mapping[str, Any], variables: Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    """The columns behind each column of every model and snapshot in ``manifest``."""
    return _Lineage(manifest, variables or {}).mappings()


class _Lineage:
    def __init__(self, manifest: Mapping[str, Any], variables: Mapping[str, Any]) -> None:
        entries = [
            entry
            for part in ("sources", "nodes")
            for entry in (manifest.get(part) or {}).values()
            if isinstance(entry, Mapping) and entry.get("resource_type") != "test"
        ]
        # dbt's own spelling of each name, which SQL does not keep.
        self._tables = {table.lower(): table for entry in entries if (table := node_table(entry))}
        self._listed = {
            table.lower(): {str(name).lower(): str(name) for name in entry.get("columns") or {}}
            for entry in entries
            if (table := node_table(entry))
        }
        self._models = {
            query.table: followed(query)
            for query in queries_in(manifest, variables)
            if query.built or query.sql
        }
        self._found: dict[str, dict[str, set[Origin]]] = {}

    def mappings(self) -> list[dict[str, Any]]:
        return [
            {
                "source_asset": self._tables.get(origin.table, origin.table),
                "source_column": self._spelled(origin.table, origin.column),
                "target_asset": self._tables.get(model.table, model.table),
                "target_column": self._spelled(model.table, column),
                "source_type": BY_NAME if model.made is None else FROM_SQL,
            }
            for model in self._models.values()
            if model.built
            for column, origins in self._columns(model.table).items()
            for origin in sorted(origins)
        ]

    def _spelled(self, table: str, column: str) -> str:
        return self._listed.get(table, {}).get(column, column)

    def _columns(self, table: str) -> dict[str, set[Origin]]:
        """What each known column of ``table`` is made from, in tables that are really there."""
        if table in self._found:
            return self._found[table]
        found: dict[str, set[Origin]] = {}
        self._found[table] = found
        model = self._models.get(table)
        if model is None:
            return found
        for column, origin in self._read(model):
            found.setdefault(column, set()).update(self._behind(origin))
        return found

    def _read(self, model: ModelColumns) -> Iterator[tuple[str, Origin]]:
        if model.made is None:
            here = self._listed.get(model.table, {})
            for table in model.reads:
                shared = sorted(self._known(table) & set(here))
                yield from ((column, Origin(table, column)) for column in shared)
            return
        for column, origins in model.made.columns.items():
            yield from ((column, origin) for origin in origins)
        for one in model.made.through:
            for column in sorted(self._known(one.table) - one.without):
                yield column, Origin(one.table, column)

    def _known(self, table: str) -> set[str]:
        return {*self._listed.get(table, {}), *self._columns(table)}

    def _behind(self, origin: Origin) -> set[Origin]:
        """The same column of a table, and not of SQL that is only a part of a model."""
        names = self._known(origin.table) if origin.column == ALL else {origin.column}
        model = self._models.get(origin.table)
        if model is None or model.built:
            return {Origin(origin.table, name) for name in names}
        columns = self._columns(origin.table)
        return {one for name in names for one in columns.get(name, ())}


__all__ = ["BY_NAME", "FROM_SQL", "extract_column_lineage"]
