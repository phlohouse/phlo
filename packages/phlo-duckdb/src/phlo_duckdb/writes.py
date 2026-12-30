"""The changes that a person writes in SQL, on DuckDB.

Each change runs on a fresh connection in one transaction, with every file and
URL but the lakehouse's own closed and the settings locked, as a query does. The
lakehouse's history then names the person who made it.

DuckDB has no users, so who may change which table is checked before the
change gets here. ``access_policies`` are applied here: a table with hidden
columns or rows cannot be changed, and a copy of one holds what is not hidden.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import duckdb
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryRejected,
)
from phlo.capabilities.sql_write import ChangedBy, GivenRows, SqlChange, SqlChangeResult
from phlo.references import quote_identifier

from phlo_duckdb.access_policies import AccessPolicyViolation, LakeLayout, apply_to_change
from phlo_duckdb.engine import quote_literal
from phlo_duckdb.sessions import (
    Session,
    bounded,
    open_lake,
    policies_in_force,
    rejected,
)

if TYPE_CHECKING:
    from collections.abc import Callable

_COUNTS_ROWS = frozenset({"insert", "update", "delete", "merge", "create_table"})
# How long a stopped change gets to end, so its outcome is known.
_SETTLE_SECONDS = 10.0
_LOST_A_RACE = ("database is locked", "failed to commit ducklake", "transaction conflict")


class DuckDBSqlWrite:
    """One statement, one transaction, on the attached table store."""

    sql_dialect = "duckdb"
    display_name = "DuckDB"

    def rows_query(self, given: GivenRows) -> str:
        columns = ", ".join(
            f"CAST(r[{index}] AS {kind}) AS {quote_identifier(name)}"
            for index, (name, kind) in enumerate(given.columns, start=1)
        )
        rows = f"CAST(CAST({quote_literal(given.rows)} AS JSON) AS VARCHAR[][])"
        return f"SELECT {columns} FROM (SELECT unnest({rows}) AS r) AS given"

    async def change(
        self,
        change: SqlChange,
        *,
        scope: str,
        ref: str,
        by: ChangedBy,
        seconds: float,
        should_cancel: Callable[[], bool] | None = None,
        on_query_id: Callable[[str], None] | None = None,
    ) -> SqlChangeResult:
        return await bounded(
            lambda session: _change(change, by, session),
            seconds=seconds,
            should_cancel=should_cancel,
            settle=_SETTLE_SECONDS,
        )


def _change(change: SqlChange, by: ChangedBy, session: Session) -> SqlChangeResult:
    policies = policies_in_force()
    with open_lake(session, read_only=False) as (attachment, conn):
        try:
            sql = apply_to_change(change, policies, LakeLayout.read(conn, attachment.alias))
        except AccessPolicyViolation as exc:
            raise ReadOnlyQueryInvalid(str(exc)) from exc
        conn.execute("BEGIN")
        try:
            rows = conn.execute(sql).fetchall()
            if attachment.commit_note is not None:
                conn.execute(attachment.commit_note(by.person, by.said))
            # A change that was stopped is never made, not even late.
            session.committing()
            conn.execute("COMMIT")
        except Exception as exc:  # the driver raises its own error types
            # A COMMIT that failed has ended the transaction already.
            with contextlib.suppress(duckdb.Error):
                conn.execute("ROLLBACK")
            if any(sign in str(exc).lower() for sign in _LOST_A_RACE):
                raise ReadOnlyQueryRejected(
                    "Something else changed the lakehouse at the same moment, so nothing was "
                    "changed. Run it again.",
                    error_name=type(exc).__name__,
                ) from exc
            raise rejected(exc, policies, "change") from exc
    counted = rows[0][0] if change.kind in _COUNTS_ROWS and rows and rows[0] else None
    return SqlChangeResult(rows=counted if isinstance(counted, int) else None)
