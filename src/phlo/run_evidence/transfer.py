"""Copy run evidence between stores, for a project that moves to another stack.

The SQLite and PostgreSQL stores hold the same tables at the same schema
version, so records move as rows: their checksums, times and identities stay
what they were. A record the target already has is left alone, so a copy that
stopped halfway can be run again.
"""

from __future__ import annotations

from typing import Any

from phlo.run_evidence.redaction import canonical_json
from phlo.run_evidence.store import PostgresRunEvidenceStore, SQLiteRunEvidenceStore

RunEvidenceStore = SQLiteRunEvidenceStore | PostgresRunEvidenceStore

# Parents before the records that refer to them.
_TABLES = (
    "pipeline_run",
    "run_stage",
    "run_artifact",
    "run_event",
    "run_resource",
    "run_lineage_edge",
    "run_catalog_change",
    "run_quality_result",
    "run_reconciliation_decision",
)
_BATCH = 500


def copy_run_evidence(
    source: RunEvidenceStore, target: RunEvidenceStore, *, project_id: str
) -> dict[str, int]:
    """Copy one project's evidence; returns how many records of each kind were new."""
    copied: dict[str, int] = {}
    # The transactions below are the stores' own: a reader sees one consistent
    # snapshot, and the target takes all of the records or none.
    with source._read_transaction() as (_, reading), target._transaction() as (_, writing):
        for table in _TABLES:
            copied[table] = _copy_table(source, target, reading, writing, table, project_id)
    return copied


def _copy_table(
    source: RunEvidenceStore,
    target: RunEvidenceStore,
    reading: Any,
    writing: Any,
    table: str,
    project_id: str,
) -> int:
    # The table is one of _TABLES and the columns come from its own schema.
    reading.execute(
        f"SELECT * FROM {source._table(table)} WHERE project_id = {source.placeholder}",  # noqa: S608  # reason: fixed table names, bound value
        (project_id,),
    )
    new = 0
    while rows := reading.fetchmany(_BATCH):
        for row in rows:
            record = source._row_dict(reading, row, table=table)
            # A counter private to each store; records are named by their own ids.
            record.pop("id", None)
            values = [
                canonical_json(value) if isinstance(value, dict | list) else value
                for value in record.values()
            ]
            marks = ", ".join([target.placeholder] * len(values))
            writing.execute(
                f"INSERT INTO {target._table(table)} ({', '.join(record)}) "  # noqa: S608  # reason: fixed table and column names, bound values
                f"VALUES ({marks}) ON CONFLICT DO NOTHING",
                values,
            )
            new += max(0, writing.rowcount)
    return new
