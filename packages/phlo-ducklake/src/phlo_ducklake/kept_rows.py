"""Rows that DuckLake keeps in the catalogue, when the catalogue moves.

DuckLake keeps a few rows of a table, and a few deletions, in the catalogue until they are
worth a file. It writes them to files on demand, but only for tables that exist. Those of a
dropped table, which can still be brought back, move with the catalogue. Each kind of
catalogue has types of its own for them, such as text for a date in SQLite, so the new
catalogue is asked for its types and the values are converted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from phlo_ducklake.connection import lake_connection, quote_identifier

if TYPE_CHECKING:
    from collections.abc import Sequence

    import duckdb

    from phlo_ducklake.settings import DuckLakeSettings

PREFIX = "ducklake_inlined_"
_LIST = "ducklake_inlined_data_tables"
_DELETIONS = "ducklake_inlined_delete_"
_SAMPLE = "phlo_kept_rows"


@dataclass
class KeptRows:
    """One of the catalogue's tables with rows of a lakehouse's table."""

    name: str
    table_id: int
    schema_version: int
    # The lakehouse's table as it was then, and the names and types of its columns.
    schema: str
    table: str
    version: int
    columns: list[tuple[str, str]] = field(default_factory=list)
    # The types that the new catalogue keeps those columns in.
    kept_as: list[str] = field(default_factory=list)


def kept_rows(
    conn: duckdb.DuckDBPyConnection, catalogue: str, lake: DuckLakeSettings
) -> list[KeptRows]:
    """Find what still holds rows; ``catalogue`` is the SQL prefix of the tables of ``lake``."""
    found = []
    for table_id, name, schema_version in conn.execute(
        f"SELECT table_id, table_name, schema_version FROM {catalogue}.{_LIST} ORDER BY ALL"
    ).fetchall():
        [(version,)] = conn.execute(
            f"SELECT min(_ducklake_begin_snapshot) FROM {catalogue}.{quote_identifier(name)}"
        ).fetchall()
        if version is None:
            continue
        [(schema, table)] = conn.execute(
            f"SELECT s.schema_name, t.table_name FROM {catalogue}.ducklake_table t "
            f"JOIN {catalogue}.ducklake_schema s USING (schema_id) WHERE t.table_id = $id "
            "AND $at >= t.begin_snapshot AND ($at < t.end_snapshot OR t.end_snapshot IS NULL) "
            "AND $at >= s.begin_snapshot AND ($at < s.end_snapshot OR s.end_snapshot IS NULL)",
            {"id": table_id, "at": version},
        ).fetchall()
        found.append(KeptRows(name, table_id, schema_version, schema, table, version))
    if found:
        with lake_connection(lake, read_only=True) as old:
            for rows in found:
                rows.columns = [
                    (str(column), str(kind))
                    for column, kind, *_ in old.execute(
                        f"DESCRIBE SELECT * FROM {quote_identifier(lake.ducklake_catalog_name)}."
                        f"{quote_identifier(rows.schema)}.{quote_identifier(rows.table)} "
                        f"AT (VERSION => {rows.version})"
                    ).fetchall()
                ]
    return found


def ask_for_types(found: Sequence[KeptRows], new_lake: DuckLakeSettings) -> None:
    """Let DuckLake keep a row of each table in the new, still empty catalogue."""
    if not found:
        return
    schema = f"{quote_identifier(new_lake.ducklake_catalog_name)}.{_SAMPLE}"
    with lake_connection(new_lake) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        for rows in found:
            columns = ", ".join(f"{quote_identifier(name)} {kind}" for name, kind in rows.columns)
            sample = f"{schema}.{quote_identifier(rows.name)}"
            conn.execute(f"CREATE TABLE {sample} ({columns})")
            conn.execute(f"INSERT INTO {sample} VALUES ({', '.join(['NULL'] * len(rows.columns))})")


def take_types(
    conn: duckdb.DuckDBPyConnection, catalogue: str, database: str, found: Sequence[KeptRows]
) -> None:
    """Read the types that the new catalogue chose, and remove the samples' rows from it.

    The rest of the samples goes when the old catalogue's rows replace those of the new one.
    """
    for rows in found:
        [(sample,)] = conn.execute(
            f"SELECT l.table_name FROM {catalogue}.{_LIST} l "
            f"JOIN {catalogue}.ducklake_table t USING (table_id) WHERE t.table_name = ?",
            [rows.name],
        ).fetchall()
        kinds = dict(
            conn.execute(
                "SELECT column_name, data_type FROM duckdb_columns() "
                "WHERE database_name = ? AND table_name = ?",
                [database, sample],
            ).fetchall()
        )
        rows.kept_as = [kinds[name] for name, _ in rows.columns]
        conn.execute(f"DROP TABLE {catalogue}.{quote_identifier(sample)}")
    conn.execute(f"DELETE FROM {catalogue}.{_LIST}")


def _read(column: str, kind: str, kept_as: str) -> str:
    """Return the SQL for a value of an old catalogue in the way that the new one keeps it."""
    name = quote_identifier(column)
    # PostgreSQL has no zero byte in a text, so DuckLake keeps texts as bytes there.
    value = (
        f"CASE WHEN typeof({name}) = 'BLOB' THEN decode(CAST({name} AS BLOB)) "
        f"ELSE CAST({name} AS VARCHAR) END"
        if kind == "VARCHAR"
        else f"CAST({name} AS {kind})"
    )
    if kind == "VARCHAR" and kept_as == "BLOB":
        return f"encode({value})"
    return f"CAST({value} AS {kept_as})"


def copy_kept_rows(
    conn: duckdb.DuckDBPyConnection, old: str, new: str, found: Sequence[KeptRows]
) -> None:
    """Make the tables in the new catalogue, and put the rows in."""
    own = ("_ducklake_row_id", "_ducklake_begin_snapshot", "_ducklake_end_snapshot")
    for rows in found:
        table = quote_identifier(rows.name)
        kept = [
            (name, kind, kept_as)
            for (name, kind), kept_as in zip(rows.columns, rows.kept_as, strict=True)
        ]
        columns = [f"{name} BIGINT" for name in own]
        columns += [f"{quote_identifier(name)} {kept_as}" for name, _, kept_as in kept]
        conn.execute(f"CREATE TABLE {new}.{table} ({', '.join(columns)})")
        values = ", ".join([*own, *(_read(*column) for column in kept)])
        conn.execute(f"INSERT INTO {new}.{table} SELECT {values} FROM {old}.{table}")
        conn.execute(
            f"INSERT INTO {new}.{_LIST} (table_id, table_name, schema_version) VALUES (?, ?, ?)",
            [rows.table_id, rows.name, rows.schema_version],
        )


def copy_deletions(conn: duckdb.DuckDBPyConnection, old: str, new: str, table: str) -> None:
    """Copy the rows that say which rows of a file are gone; they are the same everywhere."""
    name = quote_identifier(table)
    conn.execute(
        f"CREATE TABLE {new}.{name} (file_id BIGINT, row_id BIGINT, begin_snapshot BIGINT)"
    )
    conn.execute(
        f"INSERT INTO {new}.{name} SELECT file_id, row_id, begin_snapshot FROM {old}.{name}"
    )


def is_deletions(table: str) -> bool:
    """Whether a table of the catalogue says which rows of a file are gone."""
    return table.startswith(_DELETIONS)
