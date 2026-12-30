"""The changes that a person writes in SQL, on the main Trino.

People read through the ``trino-preview`` server, which can only read. A change
runs on the main Trino instead, in the catalogue of the same branch, as a user
named after the person (``person:ana@example.com``). Trino's own query list and
the table's snapshots then name them.

Who may change which table is checked before the change gets here. Trino's
access rules (``access_control``) apply ``access_policies`` to every such user:
a table with hidden columns or rows cannot be changed, and a copy of one holds
what is not hidden.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from typing import TYPE_CHECKING, Any

import sqlglot
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.sql_write import (
    ChangedBy,
    GivenRows,
    SqlChange,
    SqlChangeResult,
    engine_user,
)
from phlo.exceptions import redact_sensitive_text
from phlo.references import quote_identifier
from phlo.security.access_policy import AccessPolicies, policies_for_table
from phlo.security.policies_now import policies_for_reader, project_policies
from phlo.security.reader import current_reader
from sqlglot import exp
from trino.exceptions import TrinoQueryError

from phlo_trino.access_control import in_catalog
from phlo_trino.resource import TrinoResource

if TYPE_CHECKING:
    from collections.abc import Callable

_COUNTS_ROWS = frozenset({"insert", "update", "delete", "merge", "create_table"})
_MAX_REASON = 300
# Iceberg keeps microseconds, and a plain TIMESTAMP has milliseconds in Trino.
_PRECISE = {
    "timestamp": "TIMESTAMP(6)",
    "timestamp with time zone": "TIMESTAMP(6) WITH TIME ZONE",
}
# How long a stopped change gets to end, so its outcome is known.
_SETTLE_SECONDS = 10.0


class TrinoSqlWrite:
    """One statement, which Iceberg commits whole or not at all."""

    sql_dialect = "trino"
    display_name = "Trino"

    def rows_query(self, given: GivenRows) -> str:
        columns = ", ".join(
            f"CAST(r[{index}] AS {_PRECISE.get(kind, kind)}) AS {quote_identifier(name)}"
            for index, (name, kind) in enumerate(given.columns, start=1)
        )
        text = given.rows.replace("'", "''")
        rows = f"CAST(json_parse('{text}') AS ARRAY(ARRAY(VARCHAR)))"
        return f"SELECT {columns} FROM UNNEST({rows}) AS given (r)"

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
        running = _Running(change, scope=scope, ref=ref, by=by, on_query_id=on_query_id)
        task = asyncio.create_task(asyncio.to_thread(running.run))
        deadline = time.monotonic() + seconds
        while not task.done():
            cancelled = should_cancel is not None and should_cancel()
            if cancelled or time.monotonic() >= deadline:
                await asyncio.to_thread(running.stop)
                await asyncio.wait({task}, timeout=_SETTLE_SECONDS)
                if task.done() and task.exception() is None:
                    break
                task.cancel()
                if cancelled:
                    raise ReadOnlyQueryUnavailable("The query was cancelled.")
                raise ReadOnlyQueryLimitExceeded("The query exceeded its execution time budget.")
            await asyncio.wait({task}, timeout=0.25)
        return task.result()


class _Running:
    """One change on its own connection, which another thread can stop."""

    def __init__(
        self,
        change: SqlChange,
        *,
        scope: str,
        ref: str,
        by: ChangedBy,
        on_query_id: Callable[[str], None] | None,
    ) -> None:
        self.change = change
        self.scope = scope
        self.trino = TrinoResource(ref=ref, acting_as=engine_user(by.person, _spared()))
        self.on_query_id = on_query_id
        self._cursor: Any = None
        self._stopped = threading.Event()

    def stop(self) -> None:
        self._stopped.set()
        cursor = self._cursor
        if cursor is not None:
            # Best effort: the change can be over by now.
            with contextlib.suppress(Exception):
                cursor.cancel()

    def run(self) -> SqlChangeResult:
        policies = _policies()
        try:
            catalog = self.trino.branch_catalog()
            sql = _in_catalog(self.change.sql, self.scope, catalog)
            with self.trino.cursor() as cursor:
                self._cursor = cursor
                self._refuse_hidden(cursor, policies, catalog)
                if self._stopped.is_set():
                    raise ReadOnlyQueryUnavailable("The query was cancelled.")
                cursor.execute(sql)
                if self.on_query_id is not None and cursor.query_id:
                    self.on_query_id(str(cursor.query_id))
                # A change is only made once its answer has been read to the end.
                rows = cursor.fetchall()
        except (ReadOnlyQueryInvalid, ReadOnlyQueryUnavailable):
            raise
        except PermissionError as exc:
            raise ReadOnlyQueryInvalid(str(exc)) from exc
        except TrinoQueryError as exc:
            raise _rejected(exc, policies) from exc
        except Exception as exc:  # the client raises errors of its own and of requests
            raise ReadOnlyQueryUnavailable(
                "Trino could not be reached, or did not answer."
            ) from exc
        counted = rows[0][0] if self.change.kind in _COUNTS_ROWS and rows and rows[0] else None
        return SqlChangeResult(rows=counted if isinstance(counted, int) else None)

    def _refuse_hidden(self, cursor: Any, policies: AccessPolicies | None, catalog: str) -> None:
        """Refuse what the access rules cannot, or would refuse without saying why."""
        if policies is None:
            return
        if not self.change.of_schema:
            schema, _, name = self.change.target.partition(".")
            if any(
                in_catalog(entry, catalog) for entry in policies_for_table(policies, schema, name)
            ):
                raise ReadOnlyQueryInvalid(
                    f"Some columns or rows of {self.change.target} are hidden from you, so you "
                    "cannot change it."
                )
        if not self.change.reads:
            return
        # A view reads its tables as whoever made the view, for whom nothing may be hidden.
        wanted = ", ".join("?" for _ in self.change.reads)
        cursor.execute(
            "SELECT table_schema || '.' || table_name "
            f"FROM {quote_identifier(catalog)}.information_schema.views "
            f"WHERE table_schema || '.' || table_name IN ({wanted})",
            sorted(self.change.reads),
        )
        views = sorted(str(row[0]) for row in cursor.fetchall())
        if views:
            raise ReadOnlyQueryInvalid(
                f"{views[0]} is a view, and columns or rows of some tables are hidden from you. "
                "Read the tables themselves, so that what is hidden from you stays hidden."
            )


def _spared() -> list[str]:
    try:
        policies = project_policies()
    except ValueError:
        return []  # `_policies` says so before anything is changed
    return policies.keys_sparing(current_reader()) if policies is not None else []


def _policies() -> AccessPolicies | None:
    """What is hidden from whoever changes data. Nothing is changed while that is invalid."""
    try:
        return policies_for_reader()
    except ValueError as exc:
        raise ReadOnlyQueryUnavailable(
            f"access_policies are invalid, so nothing is changed: {exc}"
        ) from exc


def _in_catalog(sql: str, scope: str, catalog: str) -> str:
    """``sql`` with the name of the catalogue that people read replaced by the one to change."""
    statement = sqlglot.parse_one(sql, read="trino")
    for table in statement.find_all(exp.Table):
        if table.catalog.lower() == scope.lower():
            table.set("catalog", exp.to_identifier(catalog, quoted=True))
    return statement.sql(dialect="trino")


def _rejected(exc: TrinoQueryError, policies: AccessPolicies | None) -> ReadOnlyQueryRejected:
    """Say why Trino turned a change down, as far as the person may know.

    A message can repeat a value from a row, so where any column or row is
    hidden from people, only the kind of error is said.
    """
    name = str(exc.error_name or "")
    lines = redact_sensitive_text(str(exc.message or "")).strip().splitlines()
    if name == "ICEBERG_COMMIT_ERROR":
        message = (
            "Something else changed the table at the same moment, so nothing was changed. "
            "Run it again."
        )
    elif policies is None and lines:
        message = f"Trino rejected the change: {lines[0][:_MAX_REASON]}"
    else:
        message = f"Trino rejected the change ({name or 'unknown error'})."
    return ReadOnlyQueryRejected(message, error_name=name or None)
