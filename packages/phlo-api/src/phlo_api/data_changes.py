"""Changes to data that a person writes in SQL, on the Query page and in notebooks.

A person's role decides which tables they may change, checked one table at a
time before the engine sees the SQL. What is then left to the engine is one
statement in one transaction. An engine that declares no ``sql_write``
capability can only be read from here.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from phlo.ai_functions.statements import Asker, OnProgress, Stopped, fetch_with, with_answers
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
)
from phlo.capabilities.resolver import resolve_sql_write
from phlo.capabilities.sql_write import (
    BY_THE_STORE,
    READS_ITS_TARGET,
    ChangedBy,
    ChangeKind,
    GivenRows,
    SqlChange,
    SqlChangeResult,
    SqlWriteEngine,
)
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import get_operational_settings
from phlo.sql_changes import names_without_schema, read_change
from phlo.table_checks import TableCheck

from phlo_api import engine_columns
from phlo_api.api.authentication import CURRENT_ROLE
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.checks_after_change import CheckView, TableChecks, checks_said
from phlo_api.dropped_tables import bring_back, drop_just_made
from phlo_api.errors import BackendUnavailableError, PhloApiError
from phlo_api.sql_access import QUERY, DataAccess, QueryDeniedError, require_nothing_hidden
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
# A change has nothing to show until it is done, and someone waits for it.
CHANGE_SECONDS = 300.0
# The rows of these can be put back by going back to the version before.
_CHANGES_ROWS: frozenset[ChangeKind] = frozenset(
    {"insert", "update", "delete", "merge", "truncate"}
)
# After any of these the table is still there under its own name, to be checked.
_CAN_BE_CHECKED = _CHANGES_ROWS | {"create_table", "alter_table", "undrop_table"}


class ChangeView(WireModel):
    """What a statement changed, or is about to."""

    kind: ChangeKind
    # ``schema.table``, or a schema's name.
    target: str
    # The table's new name, when it was renamed.
    becomes: str | None = None
    # How many rows it touched, where the engine says so.
    rows: int | None = None
    # The model or load that writes this table, and may overwrite the change.
    written_by: str | None = None
    # The table's version before the change, where its store keeps versions.
    version_before: str | None = None
    # What brings a dropped table back, where its store still has it.
    drop_id: str | None = None
    # The query that filled a new table that no model or load writes.
    query: str | None = None
    # How the table's own checks went after the change.
    checks: list[CheckView] = []


@dataclass(frozen=True)
class DeclaredTable:
    """A table that a model or load of the project writes."""

    relation: str
    written_by: str
    needs_approval: bool
    checks: Sequence[TableCheck]


# The rows of a data frame by its name, or ``None`` when there is none.
GivenByName = Callable[[str], Awaitable[GivenRows | None]]
DeclaredTables = Callable[[], Awaitable[Sequence[DeclaredTable]]]


@dataclass
class PlannedChange:
    """A change that its author may make, ready for the engine."""

    change: SqlChange
    writer: SqlWriteEngine
    scope: str
    env: Environment
    nessie_ref: str
    subject: str
    by: ChangedBy
    written_by: str | None
    table_checks: TableChecks
    version_before: str | None = None
    drop_id: str | None = None
    rows: int | None = None
    checks: list[CheckView] = field(default_factory=list)
    # What to know about the answers of the ``ai_`` functions in it.
    about_answers: str | None = None

    @property
    def view(self) -> ChangeView:
        return ChangeView(
            kind=self.change.kind,
            target=self.change.target,
            becomes=self.change.becomes,
            rows=self.rows,
            written_by=self.written_by,
            version_before=self.version_before,
            drop_id=self.drop_id,
            query=self.change.query if self.written_by is None else None,
            checks=self.checks,
        )

    def audit(self, outcome: str) -> None:
        """Note in the audit file who changes what. The SQL can hold values, so it is hashed."""
        audit_operation(
            operation="data.change",
            target=f"{self.env}:{self.nessie_ref}:{self.change.target}",
            dry_run=False,
            auth={"subject": self.subject, "scopes": []},
            payload={
                "kind": self.change.kind,
                "becomes": self.change.becomes,
                "reads": sorted(self.change.reads),
                "sql_sha256": hashlib.sha256(self.change.sql.encode()).hexdigest(),
            },
            result={
                "outcome": outcome,
                "rows": self.rows,
                "version_before": self.version_before,
            },
        )


async def plan_change(
    sql: str,
    *,
    engine_name: str,
    engine: ReadOnlyQueryEngine,
    scope: str,
    env: Environment,
    nessie_ref: str,
    declared: DeclaredTables,
    access: DataAccess,
    read_only: bool = False,
    given_by_name: GivenByName | None = None,
) -> PlannedChange | None:
    """The change that ``sql`` makes, or ``None`` when it is a query.

    ``given_by_name`` gives the data frames that the SQL can read by their bare name.
    Raises ``ReadOnlyQueryInvalid`` for SQL that is not allowed at all, and
    ``QueryDeniedError`` when this person may not make this change.
    """
    writer = resolve_sql_write(engine_name)
    given: dict[str, str] = {}
    if given_by_name is not None and writer is not None:
        for name in names_without_schema(sql, dialect=engine.sql_dialect):
            if rows := await given_by_name(name):
                given[name] = writer.rows_query(rows)
    change = read_change(sql, dialect=engine.sql_dialect, catalog=scope, given=given)
    if change is None:
        return None
    if read_only:
        raise ReadOnlyQueryInvalid("This changes data, and the request was only to read.")
    if writer is None:
        raise ReadOnlyQueryInvalid(
            f"Tables can only be read through {engine.display_name}, not changed."
        )
    access.require_write(change.changes)
    needs = change.reads | ({change.target} if change.kind in READS_ITS_TARGET else frozenset())
    access.require_read(needs)
    require_open_main(nessie_ref)
    if change.kind in BY_THE_STORE:
        # An engine refuses this for the other changes, and none sees this one.
        require_nothing_hidden(access, change.target)
    written_by, checks = await _writer_of(change, declared)
    return PlannedChange(
        change=change,
        writer=writer,
        scope=scope,
        env=env,
        nessie_ref=nessie_ref,
        subject=access.principal.subject,
        by=ChangedBy(person=person(access)),
        written_by=written_by,
        table_checks=TableChecks(
            # A failure takes the change back, so a check that only warns is not one of them.
            checks=[check for check in checks if not check.warns]
            if change.kind in _CAN_BE_CHECKED and not change.becomes
            else (),
            engine=engine,
            scope=scope,
            may_query=lambda table: access.may(QUERY, table),
        ),
    )


async def _with_answers(
    planned: PlannedChange,
    should_cancel: Callable[[], bool] | None,
    on_progress: OnProgress | None,
) -> SqlChange:
    """The change with what the project's model says in place of its ``ai_`` functions."""
    answered = await with_answers(
        planned.change.sql,
        dialect=planned.writer.sql_dialect,
        fetch=fetch_with(planned.table_checks.engine, planned.scope, should_cancel),
        root=project_root(),
        asker=Asker(planned.subject, planned.env, CURRENT_ROLE.get()),
        should_cancel=should_cancel,
        on_progress=on_progress,
    )
    planned.about_answers = answered.warning
    return replace(planned.change, sql=answered.sql)


async def make_change(
    planned: PlannedChange,
    *,
    seconds: float = CHANGE_SECONDS,
    should_cancel: Callable[[], bool] | None = None,
    on_query_id: Callable[[str], None] | None = None,
    on_progress: OnProgress | None = None,
) -> None:
    """Make the change and run the table's checks, and note both on ``planned``."""
    until = time.monotonic() + seconds
    if planned.change.kind in _CHANGES_ROWS:
        planned.version_before = await _version(planned.change.target, planned.nessie_ref)
    # Before the change, so that none is made that could not be noted.
    planned.audit("started")
    try:
        if planned.change.kind in BY_THE_STORE:
            await bring_back(
                planned.change.target,
                ref=planned.nessie_ref,
                by=planned.by.person,
                seconds=seconds,
            )
            done = SqlChangeResult()
        else:
            change = await _with_answers(planned, should_cancel, on_progress)
            # A model can take long, and the change has not begun until it is done.
            until = time.monotonic() + seconds
            done = await planned.writer.change(
                change,
                scope=planned.scope,
                ref=planned.nessie_ref,
                by=planned.by,
                seconds=seconds,
                should_cancel=should_cancel,
                on_query_id=on_query_id,
            )
    except ReadOnlyQueryLimitExceeded as exc:
        planned.audit("stopped")
        raise ReadOnlyQueryLimitExceeded(
            f"The change took longer than {seconds:.0f} seconds, so it was stopped. "
            "Look at the table before you run it again."
        ) from exc
    except Stopped:
        planned.audit("stopped")
        raise
    except Exception:
        planned.audit("failed")
        raise
    planned.rows = done.rows
    if planned.change.kind not in _CHANGES_ROWS:
        # A table came, went or got other columns, and pages should know right away.
        engine_columns.forget()
    planned.audit("made")
    if planned.change.kind == "drop_table":
        planned.drop_id = await drop_just_made(planned.change.target, planned.nessie_ref)
    planned.checks = await planned.table_checks.run(until - time.monotonic(), should_cancel)


def said(planned: PlannedChange) -> str:
    """What a change did, in a sentence."""
    change, rows = planned.change, planned.rows
    counted = "" if rows is None else f"{rows:,} {'row' if rows == 1 else 'rows'}"
    words = {
        "insert": f"Added {counted or 'rows'} to {change.target}.",
        "update": f"Changed {counted or 'rows'} in {change.target}.",
        "delete": f"Deleted {counted or 'rows'} from {change.target}.",
        "merge": f"Merged {counted or 'rows'} into {change.target}.",
        "truncate": f"Emptied {change.target}.",
        "create_table": f"Made the table {change.target}{f' with {counted}' if counted else ''}.",
        "create_view": f"Made the view {change.target}.",
        "create_schema": f"Made the schema {change.target}.",
        "alter_table": f"Changed the table {change.target}.",
        "alter_view": f"Changed the view {change.target}.",
        "drop_table": f"Removed the table {change.target}.",
        "drop_view": f"Removed the view {change.target}.",
        "drop_schema": f"Removed the schema {change.target}.",
        "undrop_table": f"Brought back the table {change.target}.",
    }
    if change.becomes:
        return f"Renamed {change.target} to {change.becomes}."
    return words[change.kind]


def told(planned: PlannedChange) -> tuple[str, str | None]:
    """All there is to say about a change where only text can be shown: what it did, and what to
    look at."""
    good, bad = checks_said(planned.checks)
    did = [said(planned), good]
    look = [bad, warning(planned)]
    return " ".join(filter(None, did)), " ".join(filter(None, look)) or None


def warning(planned: PlannedChange) -> str | None:
    """What the person should know about the table that they changed."""
    notes = [planned.about_answers]
    if planned.written_by is not None and planned.change.kind.startswith("drop_"):
        notes.append(
            f"{planned.written_by} writes this table, and makes it again when it next runs."
        )
    elif planned.written_by is not None:
        notes.append(
            f"{planned.written_by} writes this table, so its next run can overwrite your change."
        )
    return " ".join(filter(None, notes)) or None


def main_is_closed(ref: str) -> bool:
    """Whether ``ref`` is main in a project that takes changes only from branches."""
    return ref == "main" and get_operational_settings().protect_main


def require_open_main(ref: str) -> None:
    """Refuse a change to main in a project that takes changes only from branches."""
    if main_is_closed(ref):
        raise QueryDeniedError(
            "Nobody can change main directly in this project. Change it on a branch, and merge that.",
            code="main_is_protected",
        )


def person(access: DataAccess) -> str:
    """What the caller is called in a table's history."""
    attributes = getattr(access.principal, "attributes", None) or {}
    return attributes.get("email") or access.principal.subject


async def _writer_of(
    change: SqlChange, declared: DeclaredTables
) -> tuple[str | None, Sequence[TableCheck]]:
    """The model or load that writes the table with the checks it has for it, or a refusal
    when it needs approval first."""
    if change.of_schema:
        return None, ()
    tables = await _declared(change.changes, declared)
    # What a dropped table held was approved before it was dropped.
    if change.kind not in BY_THE_STORE:
        _refuse_unapproved(tables)
    return (tables[0].written_by, tables[0].checks) if tables else (None, ())


async def require_no_approval(name: str, declared: DeclaredTables) -> None:
    """Refuse to fill the table ``name`` when each of its changes needs an approval."""
    _refuse_unapproved(await _declared((name,), declared))


async def _declared(names: Iterable[str], declared: DeclaredTables) -> list[DeclaredTable]:
    try:
        tables = await declared()
    except PhloApiError as exc:
        # A table can need an approval that this would go around.
        raise BackendUnavailableError(
            "phlo could not read which tables need an approval, so nothing was changed.",
            code="approval_unknown",
        ) from exc
    wanted = {name.lower() for name in names}
    return [table for table in tables if table.relation.lower() in wanted]


def _refuse_unapproved(tables: Iterable[DeclaredTable]) -> None:
    for table in tables:
        if table.needs_approval:
            raise QueryDeniedError(
                f"{table.relation} needs an approval for every change, so SQL cannot change it. "
                f"Change {table.written_by} and approve its next run.",
                code="table_needs_approval",
            )


async def _version(table: str, ref: str) -> str | None:
    """The table's current version, or ``None`` where its store does not say."""
    from phlo_api.table_revisions import load_table

    def read() -> str | None:
        snapshot = load_table(table, ref).current_snapshot()
        return str(snapshot.snapshot_id) if snapshot is not None else None

    try:
        return await asyncio.wait_for(asyncio.to_thread(read), timeout=5)
    except Exception:  # reason: the change does not depend on it, only the way back does
        logger.info("table_version_not_read", table=table, exc_info=True)
        return None


__all__ = [
    "CHANGE_SECONDS",
    "ChangeView",
    "DeclaredTable",
    "DeclaredTables",
    "GivenByName",
    "PlannedChange",
    "main_is_closed",
    "make_change",
    "person",
    "plan_change",
    "require_no_approval",
    "require_open_main",
    "said",
    "told",
    "warning",
]
