"""Every table that a read-only query engine holds, with its columns, read in one go."""

from __future__ import annotations

from phlo.capabilities.read_only_query import (
    ReadOnlyCatalog,
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
)

_PAGE = 10_000
_MOST_PAGES = 10
_BUDGET = ReadOnlyQueryBudget(
    rows=_PAGE,
    response_bytes=16_777_216,
    page_bytes=16_777_216,
    seconds=30,
    admission_wait=5,
)


async def list_columns(engine: ReadOnlyQueryEngine, scope: str) -> dict[str, dict[str, str]]:
    """The columns, with their types, of every table by ``schema.table`` in lower case.

    Empty for an engine that cannot list what it holds. Raises
    ``ReadOnlyQueryUnavailable`` or ``ReadOnlyQueryLimitExceeded`` when the list
    cannot be read.
    """
    if not isinstance(engine, ReadOnlyCatalog):
        return {}
    relation = engine.catalog_relations(scope).columns
    found: dict[str, dict[str, str]] = {}
    for page in range(_MOST_PAGES):
        result = await engine.run(
            "SELECT table_schema, table_name, column_name, data_type "
            f"FROM ({relation}) AS phlo_catalog "
            "WHERE table_schema <> 'information_schema' "
            "ORDER BY table_schema, table_name, ordinal_position "
            f"OFFSET {page * _PAGE} LIMIT {_PAGE + 1}",
            scope=scope,
            limit=_PAGE,
            budget=_BUDGET,
        )
        for row in result["rows"]:
            table = f"{row['table_schema']}.{row['table_name']}".lower()
            found.setdefault(table, {})[str(row["column_name"])] = str(row["data_type"])
        if not result["has_more"]:
            break
    return found
