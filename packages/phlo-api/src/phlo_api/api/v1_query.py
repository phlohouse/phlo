"""Ref-aware, bounded SQL workspace resources for ``/api/v1``."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from phlo.ai_functions.statements import (
    Asker,
    WithAnswers,
    fetch_with,
    with_answers,
    without_asking,
)
from phlo.capabilities.read_only_query import (
    ReadOnlyCatalog,
    ReadOnlyCatalogRelations,
    ReadOnlyExplain,
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import resolve_read_only_query, resolve_sql_write
from phlo.config.process import get_process_settings
from phlo.descriptions import described as described_in_project
from phlo.logging import get_logger
from phlo.rbac.models import CanonicalAction
from phlo.sql_changes import read_change, tables_read
from pydantic import Field

from phlo_api.access_sql import AccessView, AccessWork, try_hiding
from phlo_api.api.authentication import CURRENT_ROLE, get_request_principal, name_of
from phlo_api.api.operation_controls import (
    MutationDeferred,
    audit_operation,
    project_root,
    replay_or_execute,
)
from phlo_api.api.page_origin import signed_in
from phlo_api.api.v1 import _target, _targets
from phlo_api.api.v1_query_looks import explained_query, look_sql, read_look
from phlo_api.api.v1_query_sql import bound_workspace_query
from phlo_api.data_changes import (
    ChangeView,
    PlannedChange,
    make_change,
    plan_change,
    said,
    warning,
)
from phlo_api.errors import (
    BackendUnavailableError,
    BadInputError,
    NotFoundError,
    PhloApiError,
    UnprocessableInputError,
)
from phlo_api.observatory_api.observatory_durable_state import load_collection, mutate_collection
from phlo_api.observatory_api.observatory_metadata import safe_metadata
from phlo_api.own_sql import OwnWork, plan_own_sql, run_own_sql
from phlo_api.plain_values import csv_cell, finite
from phlo_api.security_manifest import (
    OperationSpec,
    enforce_http_operation,
    may_http_operation,
)
from phlo_api.semantic_sql import rewrite_query_sql
from phlo_api.settings import get_deployment_settings
from phlo_api.sql_access import QueryDeniedError, access_of
from phlo_api.sql_statements import StatementInvalid, refuse_own_statement, refuse_to_explain
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 query workspace"])
logger = get_logger(__name__)
_QUERY_COLLECTION = "v1_saved_queries"
_QUERY_LIMIT = 100
_QUERY_SESSION_LIMIT = 500
# What a page can show. A download may ask for more, within the same size and time.
_MAX_QUERY_ROWS = 1000
_MAX_DOWNLOAD_ROWS = 100_000
_MAX_CATALOG_TABLES = 5000
# Someone waits for these, so they get longer than a page's own reads.
_QUERY_BUDGET = ReadOnlyQueryBudget(
    rows=_MAX_DOWNLOAD_ROWS, response_bytes=2 * 1024 * 1024, seconds=120, admission_wait=10
)


# A chart holds more than a page does, and nothing of it is kept.
_ROWS_BUDGET = replace(_QUERY_BUDGET, response_bytes=32 * 1024 * 1024)


class CatalogSchema(WireModel):
    name: str
    tables: list[str]


class CatalogItem(WireModel):
    name: str
    schemas: list[CatalogSchema]
    truncated: bool


class QueryCatalog(WireModel):
    env: Environment
    nessie_ref: str
    engine: str
    catalogs: list[CatalogItem]


class CatalogObject(WireModel):
    name: str
    kind: Literal["schema", "table", "view", "column"]
    data_type: str | None = None
    nullable: bool | None = None


class CatalogObjects(WireModel):
    """One page of a lazily browsed catalogue level: schemas, a schema's tables, or a table's columns."""

    env: Environment
    nessie_ref: str
    catalog: str
    schema_name: str | None = None
    table: str | None = None
    items: list[CatalogObject]
    next_offset: int | None


class CatalogColumn(WireModel):
    name: str
    data_type: str | None = None
    comment: str | None = None


class CatalogTableDetails(WireModel):
    """What a table or view is: columns with comments, its definition and, for Iceberg, size."""

    env: Environment
    nessie_ref: str
    catalog: str
    schema_name: str
    table: str
    kind: Literal["table", "view"]
    comment: str | None = None
    columns: list[CatalogColumn]
    ddl: str | None = None
    row_count: int | None = None
    snapshot_id: str | None = None
    committed_at: str | None = None


class CatalogSampleColumn(WireModel):
    name: str
    type: str | None = None


class CatalogSample(WireModel):
    env: Environment
    schema_name: str
    table: str
    columns: list[CatalogSampleColumn]
    rows: list[dict[str, Any]]
    has_more: bool


class CatalogHit(WireModel):
    schema_name: str
    table: str
    kind: Literal["table", "view", "column"]
    column: str | None = None
    data_type: str | None = None


class CatalogSearch(WireModel):
    env: Environment
    catalog: str
    q: str
    items: list[CatalogHit]
    truncated: bool


class QueryRef(WireModel):
    env: Environment
    name: str
    catalog: str


class QueryRefs(WireModel):
    env: Environment
    items: list[QueryRef]


class QueryEngine(WireModel):
    """The selected query engine and what it can do on the Query page."""

    id: str
    status: Literal["configured", "unavailable"]
    display_name: str | None = None
    sql_dialect: str | None = None
    can_explain: bool = False
    can_browse: bool = False
    # Whether SQL can change tables through this engine. Your role says which ones.
    can_write: bool = False


class QueryEngines(WireModel):
    env: Environment
    items: list[QueryEngine]


class QueryRequest(WireModel):
    sql: str = Field(min_length=1, max_length=64 * 1024)
    row_limit: int = Field(
        default=100,
        ge=1,
        le=_MAX_DOWNLOAD_ROWS,
        description=f"A page shows up to {_MAX_QUERY_ROWS} rows. Ask for more to download them.",
    )
    engine: str | None = Field(
        default=None,
        max_length=64,
        description="Must name the selected query engine when given; queries never pick another.",
    )
    read_only: bool = Field(
        default=False,
        description="Refuse SQL that changes data, for a caller that only means to read.",
    )


class QueryColumn(WireModel):
    name: str
    type: str | None


class QueryResult(WireModel):
    columns: list[QueryColumn]
    rows: list[dict[str, Any]]
    has_more: bool


class QuerySessionView(WireModel):
    id: str
    env: Environment
    nessie_ref: str
    engine: str
    evidence_available: bool = False
    status: Literal["queued", "running", "cancelling", "completed", "failed", "cancelled"]
    sql_hash: str
    created_at: datetime
    updated_at: datetime
    # What takes long now, such as a model that reads texts.
    doing: str | None = None
    result: QueryResult | None
    # What the SQL changes, when it is not a query. ``said`` is what it did, in a sentence.
    change: ChangeView | None = None
    said: str | None = None
    warning: str | None = None
    # What it changes about who may do what, or in the settings.
    access: AccessView | None = None
    error: str | None


class QueryHistoryItem(WireModel):
    id: str
    env: Environment
    nessie_ref: str
    engine: str = "trino"
    sql_hash: str
    completed_at: datetime
    asked_by: str
    sql: str | None = Field(description="The SQL as you typed it. The SQL of others is left out.")


class QueryHistoryPage(WireModel):
    env: Environment
    status: Literal["partial", "unavailable"]
    reason: str | None
    items: list[QueryHistoryItem]
    truncated: bool


SavedQueryScope = Literal["user", "workspace"]


class SavedQuery(WireModel):
    id: str
    # Queries from before there were two kinds were for everyone, and name nobody.
    scope: SavedQueryScope = Field(
        default="workspace",
        description="Who has it: only its owner (`user`), or everyone here (`workspace`).",
    )
    owner: str | None = Field(default=None, description="Who saved it first.")
    env: Environment
    nessie_ref: str
    name: str = Field(min_length=1, max_length=120)
    sql: str = Field(min_length=1, max_length=64 * 1024)
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    metadata: dict[str, Any]


class SavedQueryRequest(WireModel):
    env: Environment
    scope: SavedQueryScope | None = Field(
        default=None,
        description="`user` keeps it to yourself and `workspace` shares it. Left out, it is yours "
        "alone, or everyone's in a lakehouse without sign-in.",
    )
    name: str = Field(min_length=1, max_length=120)
    sql: str = Field(min_length=1, max_length=64 * 1024)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SavedQueryUpdate(WireModel):
    env: Environment
    scope: SavedQueryScope | None = Field(
        default=None,
        description="`workspace` shares a query of yours, and `user` takes it back. Left out, it "
        "stays as it is.",
    )
    expected_version: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    sql: str = Field(min_length=1, max_length=64 * 1024)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SavedQueryDelete(WireModel):
    env: Environment
    expected_version: int = Field(ge=1)


class SavedQueryPage(WireModel):
    env: Environment
    personal: bool = Field(
        description="Whether you can keep queries to yourself, which takes a sign-in."
    )
    can_share: bool = Field(
        description="Whether you may save, change and delete the queries of the workspace."
    )
    items: list[SavedQuery]


@dataclass(frozen=True)
class Workspace:
    """The selected query engine's read-only path, scoped to one environment and ref."""

    engine_name: str
    engine: ReadOnlyQueryEngine
    scope: str
    nessie_ref: str


class QuerySession:
    def __init__(
        self,
        *,
        query_id: str,
        actor: str,
        env: Environment,
        nessie_ref: str,
        sql: str,
        workspace: Workspace | None,
        row_limit: int,
        explain: bool = False,
        engine_name: str | None = None,
        change: PlannedChange | None = None,
        access: OwnWork | None = None,
        typed: str | None = None,
        name: str | None = None,
        budget: ReadOnlyQueryBudget = _QUERY_BUDGET,
        keep: bool = True,
    ) -> None:
        self.id = query_id
        self.budget = budget
        # Whether the answer goes into the history. A dashboard asks the same all day.
        self.keep = keep
        # What someone wrote. ``sql`` is what the engine made of it.
        self.typed = typed
        self.access = access
        self.change = change
        # What was kept about a change that an earlier process of the API made.
        self.kept: dict[str, Any] = {}
        self.actor = actor
        # What the actor is called, for the others who see that they asked.
        self.name = name
        self.env = env
        self.nessie_ref = nessie_ref
        self.sql = sql
        self.workspace = workspace
        self.engine_name = engine_name or (workspace.engine_name if workspace else "trino")
        self.row_limit = row_limit
        self.explain = explain
        self.status: Literal[
            "queued", "running", "cancelling", "completed", "failed", "cancelled"
        ] = "queued"
        self.created_at = datetime.now(UTC)
        self.updated_at = self.created_at
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.cancel_requested = False
        self.provider_query_id: str | None = None
        self.task: asyncio.Task[None] | None = None
        self.evidence_available = False
        self.doing: str | None = None
        # What to know about the answers of the ``ai_`` functions in it.
        self.about_answers: str | None = None


_QUERY_SESSIONS: dict[str, QuerySession] = {}


def _actor(request: Request) -> str:
    principal = get_request_principal(request)
    return principal.subject if principal is not None else "development:anonymous"


def _prune_sessions() -> None:
    cutoff = datetime.now(UTC).timestamp() - 3600
    for query_id, session in tuple(_QUERY_SESSIONS.items()):
        if (
            session.status in {"completed", "failed", "cancelled"}
            and session.updated_at.timestamp() < cutoff
        ):
            del _QUERY_SESSIONS[query_id]


def _remember_session(session: QuerySession) -> None:
    _prune_sessions()
    if len(_QUERY_SESSIONS) >= _QUERY_SESSION_LIMIT:
        raise HTTPException(status_code=429, detail={"error": "query_session_limit_reached"})
    _QUERY_SESSIONS[session.id] = session
    session.task = asyncio.create_task(_execute_session(session))


def _workspace(
    request: Request,
    env: Environment,
    allowed_query: frozenset[str] = frozenset({"env"}),
    *,
    sessions: bool = True,
) -> Workspace:
    """Resolve the selected engine's read-only path and its scope for ``env``.

    ``sessions=False`` serves one-shot reads that keep no state, so they do not
    need the single-process assertion that query sessions do.
    """
    target = _target(request, env, allowed_query=allowed_query)
    try:
        deployment = get_deployment_settings()
    except ValueError as exc:
        raise BackendUnavailableError("Query deployment process configuration is invalid.") from exc
    if not deployment.query_single_replica:
        raise BackendUnavailableError(
            "Query workspace requires an explicitly single-replica API deployment."
        )
    if sessions and (not deployment.query_single_process or deployment.web_concurrency != 1):
        raise BackendUnavailableError(
            "Query workspace requires one explicitly asserted API process; active sessions are process-local."
        )
    try:
        name, engine = resolve_read_only_query()
        scope = engine.scope(env, target.nessie_ref)
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc
    return Workspace(name, engine, scope, target.nessie_ref)


def _catalog_engine(workspace: Workspace) -> ReadOnlyCatalog:
    if not isinstance(workspace.engine, ReadOnlyCatalog):
        raise BackendUnavailableError(
            f"The {workspace.engine.display_name} query engine cannot list its tables; "
            "queries still run."
        )
    return workspace.engine


def _require_tables(request: Request, env: str, workspace: Workspace, sql: str) -> None:
    """Refuse a query that reads a table its caller has no rule for."""
    access_of(request, env).require_read(
        tables_read(sql, dialect=workspace.engine.sql_dialect, catalog=workspace.scope)
    )


async def _visible(request: Request, env: str, workspace: Workspace) -> ReadOnlyCatalogRelations:
    """The engine's catalogue relations, narrowed to the tables that the caller may know of."""
    relations = _catalog_engine(workspace).catalog_relations(workspace.scope)
    access = access_of(request, env)
    if access.may_know_everything():
        return relations
    listed = await _catalog_read(
        workspace,
        f"SELECT table_schema, table_name FROM {_relation(relations.tables)} "
        f"ORDER BY table_schema, table_name LIMIT {_MAX_CATALOG_TABLES + 1}",
        _MAX_CATALOG_TABLES,
    )
    names = [(str(row["table_schema"]), str(row["table_name"])) for row in listed["rows"]]
    seen: dict[str, list[str]] = {}
    for schema, table in names:
        if access.may_know(f"{schema}.{table}"):
            seen.setdefault(schema, []).append(_sql_text(table))
    pairs = " OR ".join(
        f"(table_schema = {_sql_text(schema)} AND table_name IN ({', '.join(tables)}))"
        for schema, tables in seen.items()
    )
    schemas = ", ".join(_sql_text(schema) for schema in seen)
    return ReadOnlyCatalogRelations(
        schemas=f"SELECT * FROM {_relation(relations.schemas)} "
        + (f"WHERE schema_name IN ({schemas})" if schemas else "WHERE 1 = 0"),
        tables=f"SELECT * FROM {_relation(relations.tables)} WHERE {pairs or '1 = 0'}",
        columns=f"SELECT * FROM {_relation(relations.columns)} WHERE {pairs or '1 = 0'}",
    )


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _query_view(session: QuerySession) -> QuerySessionView:
    kept: dict[str, Any] = session.kept or {"warning": session.about_answers}
    if session.change is not None:
        done = session.status == "completed"
        kept = _kept(session.change) if done else {"change": session.change.view}
    if session.access is not None and (view := session.access.view) is not None:
        done = session.status == "completed"
        kept = {"access": view}
        if done:
            kept |= {"said": " ".join(view.did), "warning": " ".join(view.notes) or None}
    return QuerySessionView(
        **kept,
        id=session.id,
        env=session.env,
        nessie_ref=session.nessie_ref,
        engine=session.engine_name,
        evidence_available=session.evidence_available,
        status=session.status,
        sql_hash=hashlib.sha256(session.sql.encode()).hexdigest(),
        created_at=session.created_at,
        updated_at=session.updated_at,
        result=QueryResult.model_validate(session.result) if session.result is not None else None,
        doing=session.doing if session.status == "running" else None,
        error=session.error,
    )


def _audit_query(
    request: Request,
    *,
    operation: str,
    target: str,
    sql: str,
    outcome: str,
) -> None:
    auth = {"subject": _actor(request), "scopes": []}
    audit_operation(
        operation=operation,
        target=target,
        dry_run=False,
        auth=auth,
        payload={"sql_sha256": hashlib.sha256(sql.encode()).hexdigest()},
        result={"outcome": outcome},
        # A change to the data is recorded as one, by what makes it.
        seal=False,
    )


def _prepare_query_attempt(
    request: Request, env: Environment, *, operation: str, sql: str, sessions: bool = True
) -> Workspace:
    try:
        workspace = _workspace(request, env, sessions=sessions)
    except Exception:
        _audit_query(
            request,
            operation=operation,
            target=f"{env}:unavailable",
            sql=sql,
            outcome="unavailable",
        )
        raise
    _audit_query(
        request,
        operation=operation,
        target=f"{env}:{workspace.nessie_ref}",
        sql=sql,
        outcome="received",
    )
    return workspace


def start_exact_asset_count(
    request: Request,
    env: Environment,
    *,
    table_name: str,
    snapshot_id: str,
) -> QuerySessionView:
    """Start a one-row count pinned to a server-selected Iceberg table snapshot."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*", table_name):
        raise HTTPException(status_code=400, detail={"error": "invalid_asset_relation"})
    if not re.fullmatch(r"[0-9]{1,19}", snapshot_id):
        raise HTTPException(status_code=503, detail={"error": "snapshot_identity_unavailable"})
    workspace = _prepare_query_attempt(
        request,
        env,
        operation="asset.exact_row_count",
        sql=f"COUNT(*) on {table_name} snapshot {snapshot_id}",
    )
    schema, table = table_name.split(".")
    sql = (
        "SELECT CAST(COUNT(*) AS VARCHAR) AS row_count FROM "
        f'"{workspace.scope}"."{schema}"."{table}" FOR VERSION AS OF {snapshot_id}'
    )
    try:
        sql = workspace.engine.validate(sql, workspace.scope)
    except ReadOnlyQueryInvalid as exc:
        raise BackendUnavailableError(
            "The query engine cannot safely count this Iceberg snapshot."
        ) from exc
    session = QuerySession(
        query_id=uuid4().hex,
        actor=_actor(request),
        name=name_of(get_request_principal(request)),
        env=env,
        nessie_ref=workspace.nessie_ref,
        sql=sql,
        workspace=workspace,
        row_limit=1,
    )
    _remember_session(session)
    return _query_view(session)


async def _answered(
    session: QuerySession,
    sql: str,
    workspace: Workspace,
    cancelled: Callable[[], bool],
    progress: Callable[[str], None],
) -> WithAnswers:
    """The query with what the project's model says in place of its ``ai_`` functions."""
    return await with_answers(
        sql,
        dialect=workspace.engine.sql_dialect,
        fetch=fetch_with(workspace.engine, workspace.scope, cancelled),
        root=project_root(),
        asker=Asker(session.actor, session.env, CURRENT_ROLE.get()),
        should_cancel=cancelled,
        on_progress=progress,
    )


async def _explain(
    session: QuerySession,
    workspace: Workspace,
    cancelled: Callable[[], bool],
    query_id: Callable[[str], None],
) -> str:
    """Get the engine's plan, and return the statement that asked for it. Asks no model."""
    engine = workspace.engine
    statement = bound_workspace_query(session.sql, session.row_limit, engine.sql_dialect)
    if not isinstance(engine, ReadOnlyExplain):
        raise ReadOnlyQueryRejected(
            f"The {engine.display_name} query engine cannot explain queries."
        )
    answered = await without_asking(
        statement,
        dialect=engine.sql_dialect,
        fetch=fetch_with(engine, workspace.scope, cancelled),
        root=project_root(),
    )
    session.about_answers = answered.warning
    session.result = await engine.explain(
        answered.sql,
        scope=workspace.scope,
        budget=_QUERY_BUDGET,
        should_cancel=cancelled,
        on_query_id=query_id,
    )
    return f"EXPLAIN {statement}"


async def _execute_session(session: QuerySession) -> None:
    session.status = "running"
    session.updated_at = datetime.now(UTC)
    workspace = session.workspace
    assert workspace is not None
    engine = workspace.engine

    def query_id(value: str) -> None:
        session.provider_query_id = value

    def cancelled() -> bool:
        return session.cancel_requested

    def progress(words: str) -> None:
        session.doing = words

    budget = session.budget
    try:
        if session.access is not None:
            await run_own_sql(session.access)
            session.cancel_requested = False
            session.result = session.access.rows
            session.status = "completed"
            return
        if session.change is not None:
            executed = session.change.change.sql
            await make_change(
                session.change,
                should_cancel=cancelled,
                on_query_id=query_id,
                on_progress=progress,
            )
            # It is made, so a request to stop that came too late does not hide it.
            session.cancel_requested = False
            session.result = {"columns": [], "rows": [], "has_more": False}
        elif session.explain:
            executed = await _explain(session, workspace, cancelled, query_id)
        else:
            executed = bound_workspace_query(session.sql, session.row_limit, engine.sql_dialect)
            answered = await _answered(session, executed, workspace, cancelled, progress)
            session.about_answers = answered.warning
            session.result = await engine.run(
                answered.sql,
                scope=workspace.scope,
                limit=session.row_limit,
                budget=budget,
                should_cancel=cancelled,
                on_query_id=query_id,
            )
        if session.cancel_requested:
            raise asyncio.CancelledError
        session.result = finite(session.result)
        await _keep_execution(session, workspace, executed)
        session.status = "completed"
    except asyncio.CancelledError:
        session.result = None
        session.status = "cancelled"
    except ReadOnlyQueryLimitExceeded as exc:
        session.status = "failed"
        session.error = (
            str(exc)
            if session.change is not None
            else f"The query took longer than {_QUERY_BUDGET.seconds:.0f} seconds, or its answer is too "
            "big. Ask for fewer columns or rows."
        )
    except ReadOnlyQueryRejected as exc:
        session.status = "cancelled" if session.cancel_requested else "failed"
        session.error = None if session.cancel_requested else str(exc)
    except ReadOnlyQueryUnavailable as exc:
        session.status = "cancelled" if session.cancel_requested else "failed"
        if not session.cancel_requested:
            # The caller is not told why, since it can name hosts and files.
            logger.warning("query_engine_unavailable", env=session.env, error=str(exc))
            session.error = (
                str(exc)
                if session.change is not None
                else "Query engine is unavailable or rejected the query."
            )
    except (ReadOnlyQueryInvalid, PhloApiError) as exc:
        session.status = "failed"
        session.error = str(exc)
    except Exception:
        session.status = "failed"
        session.error = "Query could not be completed."
    finally:
        session.updated_at = datetime.now(UTC)


async def _keep_execution(session: QuerySession, workspace: Workspace, executed: str) -> None:
    """Keep a finished query and its answer in the API's database, where there is one."""
    if not session.keep or not get_process_settings().api_database_url:
        return
    from phlo_api.query_history import persist_query_execution

    assert session.result is not None
    result = session.result
    if session.change is not None:
        result = {**result, "change": _kept(session.change)}
    try:
        await asyncio.to_thread(
            persist_query_execution,
            query_id=session.id,
            env=session.env,
            actor=session.actor,
            nessie_ref=session.nessie_ref,
            statement=session.sql,
            executed_statement=executed,
            result=result,
            provider_query_id=session.provider_query_id,
            engine=workspace.engine_name,
            typed=session.typed,
            name=session.name,
        )
    except Exception:
        # The answer is there, or the change is made. It only cannot be shown again later, which
        # ``evidence_available`` tells.
        logger.warning("query_not_kept", query=session.id, exc_info=True)
        return
    session.evidence_available = True


def _kept(change: PlannedChange) -> dict[str, Any]:
    """What a change did, as it is kept with the query and shown again from there."""
    return {
        "change": change.view.model_dump(mode="json"),
        "said": said(change),
        "warning": warning(change),
    }


def _load_saved() -> list[SavedQuery]:
    items = load_collection(project_root(), _QUERY_COLLECTION)
    try:
        return [SavedQuery.model_validate_json(json.dumps(item)) for item in items]
    except Exception as exc:
        from phlo.plugins.observatory_settings import StorageCorruptionError

        raise StorageCorruptionError("Query workspace durable state is unavailable") from exc


def _validate_saved_sql(sql: str, workspace: Workspace) -> str:
    """Return the SQL as it was typed, once it is known to be something that can run."""
    dialect = workspace.engine.sql_dialect
    try:
        if read_look(sql, dialect=dialect, scope=workspace.scope) is not None:
            return sql
        if (asked := explained_query(sql, dialect)) is not None:
            refuse_to_explain(asked)
            workspace.engine.validate(asked, workspace.scope)
            return sql
        change = read_change(sql, dialect=dialect, catalog=workspace.scope)
        # Whoever runs a saved change needs to be allowed to make it, at that moment.
        if change is None:
            workspace.engine.validate(sql, workspace.scope)
    except ReadOnlyQueryInvalid as exc:
        raise HTTPException(
            status_code=422, detail={"error": "invalid_query", "message": str(exc)}
        ) from exc
    return sql


def _check_engine(workspace: Workspace, payload: QueryRequest) -> None:
    if payload.engine is not None and payload.engine != workspace.engine_name:
        raise ReadOnlyQueryInvalid(
            f"Queries here run on the selected {workspace.engine.display_name} engine, "
            f"not {payload.engine!r}."
        )


def _check_explain(workspace: Workspace) -> None:
    if not isinstance(workspace.engine, ReadOnlyExplain):
        raise ReadOnlyQueryInvalid(
            f"The {workspace.engine.display_name} query engine cannot explain queries."
        )


def _idempotency_key(request: Request) -> str:
    key = request.headers.get("idempotency-key", "").strip()
    if not 1 <= len(key) <= 200:
        raise HTTPException(status_code=400, detail={"error": "idempotency_key_required"})
    return key


def _audit_saved(
    *,
    request: Request,
    operation: str,
    target: str,
    payload: dict[str, Any],
    result: dict[str, Any],
) -> None:
    audit_operation(
        operation=operation,
        target=target,
        dry_run=False,
        auth={"subject": _actor(request), "scopes": []},
        payload=payload,
        result=result,
    )


def _saved_query_gone() -> MutationDeferred:
    return MutationDeferred(
        status_code=404,
        detail={
            "error": "saved_query_not_found",
            "message": "This saved query is not here any more.",
        },
    )


def _saved_query_stale() -> MutationDeferred:
    return MutationDeferred(
        status_code=409,
        detail={
            "error": "stale_saved_query",
            "message": "Someone else changed this saved query after you opened it.",
        },
    )


def _is_visible(item: SavedQuery, actor: str, env: str, nessie_ref: str) -> bool:
    """Whether this person has the query. Nobody sees what someone else keeps to themselves."""
    return (
        item.env == env
        and item.nessie_ref == nessie_ref
        and (item.scope == "workspace" or (item.owner == actor and signed_in({"subject": actor})))
    )


def _scope_for(asked: SavedQueryScope | None, actor: str) -> SavedQueryScope:
    if signed_in({"subject": actor}):
        return asked or "user"
    if asked == "user":
        raise HTTPException(
            status_code=422,
            detail={
                "error": "saved_query_needs_sign_in",
                "message": "Without sign-in everyone here is the same user, so a query cannot be "
                "kept to one person.",
            },
        )
    return "workspace"


# Everyone who may ask questions may keep their own. Those of the workspace take this too.
_SHARE_QUERIES = OperationSpec(
    operation_name="v1_saved_query_share",
    surface="http",
    action=CanonicalAction.OBJECT_WRITE.value,
    resource_type="project",
    resource_keys=("env",),
    resource_sources=(("env", "query"),),
)


async def _require_saved_scope(
    request: Request, query_id: str, asked: SavedQueryScope | None
) -> SavedQueryScope | None:
    """Check the right to change a shared query, and say which kind the query is now."""
    now = next((item.scope for item in _load_saved() if item.id == query_id), None)
    if "workspace" in {now, asked}:
        await enforce_http_operation(request, _SHARE_QUERIES, {})
    return now


def _changeable(
    saved: list[SavedQuery], query_id: str, *, actor: str, env: str, nessie_ref: str, version: int
) -> SavedQuery:
    """The saved query as this person opened it, or a refusal."""
    current = next((item for item in saved if item.id == query_id), None)
    if current is None or not _is_visible(current, actor, env, nessie_ref):
        raise _saved_query_gone()
    if current.version != version:
        raise _saved_query_stale()
    return current


def _refuse_a_full_list(
    saved: list[SavedQuery], scope: SavedQueryScope, *, actor: str, env: str, nessie_ref: str
) -> None:
    held = sum(
        (item.env, item.nessie_ref, item.scope) == (env, nessie_ref, scope)
        and (scope == "workspace" or item.owner == actor)
        for item in saved
    )
    if held < _QUERY_LIMIT:
        return
    whose = "The workspace has" if scope == "workspace" else "You have"
    raise MutationDeferred(
        status_code=409,
        detail={
            "error": "saved_query_limit_reached",
            "message": f"{whose} {_QUERY_LIMIT} saved queries, which is the most. Delete one first.",
        },
    )


def _free_name(name: str, saved: list[SavedQuery], like: SavedQuery) -> str:
    """Refuse a name that another query in the same list has."""
    if any(
        item.id != like.id
        and (item.env, item.nessie_ref, item.scope) == (like.env, like.nessie_ref, like.scope)
        and (item.scope == "workspace" or item.owner == like.owner)
        and item.name.lower() == name.lower()
        for item in saved
    ):
        raise MutationDeferred(
            status_code=409,
            detail={
                "error": "saved_query_name_taken",
                "message": "There is a saved query with this name already.",
            },
        )
    return name


def _saved_name(value: str) -> str:
    name = value.strip()
    if not name:
        raise HTTPException(status_code=422, detail={"error": "saved_query_name_required"})
    return name


# Another page's read is often still running when someone opens Query: wait for it.
_CATALOG_BUDGET = ReadOnlyQueryBudget(rows=_MAX_CATALOG_TABLES, admission_wait=10)


async def _catalog_read(workspace: Workspace, sql: str, limit: int) -> dict[str, Any]:
    """One bounded metadata read through the engine's own read-only path."""
    try:
        return await workspace.engine.run(
            sql, scope=workspace.scope, limit=limit, budget=_CATALOG_BUDGET
        )
    except ReadOnlyQueryRejected as exc:
        raise BackendUnavailableError("The engine refused to list this catalogue level.") from exc
    except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        logger.warning("query_catalog_unavailable", error=str(exc))
        raise BackendUnavailableError("Query catalogue is unavailable.") from exc


def _relation(sql: str) -> str:
    return f"({sql}) AS phlo_catalog"


@router.get("/query/catalog", response_model=QueryCatalog)
async def v1_query_catalog(request: Request, env: Environment) -> QueryCatalog:
    """List the schemas and tables that a query can use."""
    workspace = _workspace(request, env)
    relations = await _visible(request, env, workspace)
    result = await _catalog_read(
        workspace,
        f"SELECT table_schema, table_name FROM {_relation(relations.tables)} "
        f"ORDER BY table_schema, table_name LIMIT {_MAX_CATALOG_TABLES + 1}",
        _MAX_CATALOG_TABLES,
    )
    schemas_by_name: dict[str, list[str]] = {}
    for row in result["rows"]:
        schema_name = str(row["table_schema"])
        schemas_by_name.setdefault(schema_name, []).append(str(row["table_name"]))
    return QueryCatalog(
        env=env,
        nessie_ref=workspace.nessie_ref,
        engine=workspace.engine_name,
        catalogs=[
            CatalogItem(
                name=workspace.scope,
                schemas=[
                    CatalogSchema(name=name, tables=tables)
                    for name, tables in schemas_by_name.items()
                ],
                truncated=result["has_more"],
            )
        ],
    )


_BROWSE_PAGE = 100
_BROWSE_MAX_OFFSET = 100_000
_BROWSE_QUERY = frozenset({"env", "schema", "table", "offset"})


def _name_literal(value: str, label: str) -> str:
    """Quote a catalogue object name as a SQL string literal for metadata filters."""
    if not value or len(value) > 256 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise BadInputError(f"Give a valid {label} name.")
    return "'" + value.replace("'", "''") + "'"


async def _browse(
    workspace: Workspace, sql: str, offset: int
) -> tuple[list[dict[str, Any]], int | None]:
    if not 0 <= offset <= _BROWSE_MAX_OFFSET:
        raise BadInputError("The offset is outside the supported range.")
    result = await _catalog_read(
        workspace, f"{sql} OFFSET {offset} LIMIT {_BROWSE_PAGE + 1}", _BROWSE_PAGE
    )
    rows = list(result["rows"])[:_BROWSE_PAGE]
    return rows, offset + _BROWSE_PAGE if result["has_more"] else None


def _kind(row: dict[str, Any]) -> Literal["table", "view"]:
    return "view" if str(row.get("table_type", "")).upper() == "VIEW" else "table"


@router.get("/query/catalog/objects", response_model=CatalogObjects)
async def v1_query_catalog_objects(
    request: Request,
    env: Environment,
    schema: str | None = Query(default=None, max_length=256),
    table: str | None = Query(default=None, max_length=256),
    offset: int = Query(default=0, ge=0, le=_BROWSE_MAX_OFFSET),
) -> CatalogObjects:
    """Browse the databases, schemas and tables one level at a time."""
    workspace = _workspace(request, env, _BROWSE_QUERY, sessions=False)
    relations = await _visible(request, env, workspace)
    if schema is None and table is not None:
        raise BadInputError("Give the schema that holds the table.")
    if schema is None:
        rows, next_offset = await _browse(
            workspace,
            f"SELECT schema_name FROM {_relation(relations.schemas)} ORDER BY schema_name",
            offset,
        )
        items = [CatalogObject(name=str(row["schema_name"]), kind="schema") for row in rows]
    elif table is None:
        rows, next_offset = await _browse(
            workspace,
            f"SELECT table_name, table_type FROM {_relation(relations.tables)} "
            f"WHERE table_schema = {_name_literal(schema, 'schema')} ORDER BY table_name",
            offset,
        )
        items = [CatalogObject(name=str(row["table_name"]), kind=_kind(row)) for row in rows]
    else:
        rows, next_offset = await _browse(
            workspace,
            f"SELECT column_name, data_type, is_nullable FROM {_relation(relations.columns)} "
            f"WHERE table_schema = {_name_literal(schema, 'schema')} "
            f"AND table_name = {_name_literal(table, 'table')} ORDER BY ordinal_position",
            offset,
        )
        items = [
            CatalogObject(
                name=str(row["column_name"]),
                kind="column",
                data_type=str(row["data_type"]) if row.get("data_type") is not None else None,
                nullable=str(row.get("is_nullable", "")).upper() == "YES",
            )
            for row in rows
        ]
    return CatalogObjects(
        env=env,
        nessie_ref=workspace.nessie_ref,
        catalog=workspace.scope,
        schema_name=schema,
        table=table,
        items=items,
        next_offset=next_offset,
    )


_TABLE_QUERY = frozenset({"env", "schema", "table"})
_SEARCH_QUERY = frozenset({"env", "q"})
_SAMPLE_ROWS = 50


def _quoted(catalog: str, schema: str, table: str) -> str:
    for value, label in ((schema, "schema"), (table, "table")):
        _name_literal(value, label)
    return ".".join('"' + part.replace('"', '""') + '"' for part in (catalog, schema, table))


@router.get("/query/catalog/details", response_model=CatalogTableDetails)
async def v1_query_catalog_details(
    request: Request,
    env: Environment,
    schema: str = Query(max_length=256),
    table: str = Query(max_length=256),
) -> CatalogTableDetails:
    """Columns with comments, the definition, and the size and snapshot the engine knows."""
    workspace = _workspace(request, env, _TABLE_QUERY, sessions=False)
    browser = _catalog_engine(workspace)
    relations = await _visible(request, env, workspace)
    where = (
        f"WHERE table_schema = {_name_literal(schema, 'schema')} "
        f"AND table_name = {_name_literal(table, 'table')}"
    )
    found = await _catalog_read(
        workspace, f"SELECT table_type FROM {_relation(relations.tables)} {where}", 1
    )
    if not found["rows"]:
        raise NotFoundError("No table or view with that name in this environment.")
    kind = _kind(found["rows"][0])
    listed = await _catalog_read(
        workspace,
        f"SELECT column_name, data_type FROM {_relation(relations.columns)} {where} "
        "ORDER BY ordinal_position",
        100,
    )
    pairs = [
        (str(row["column_name"]), str(row["data_type"]) if row.get("data_type") else None)
        for row in listed["rows"]
    ]
    try:
        described = await browser.describe_table(workspace.scope, schema, table, kind, pairs)
    except (ReadOnlyQueryUnavailable, ReadOnlyQueryLimitExceeded) as exc:
        logger.warning("query_catalog_unavailable", error=str(exc))
        raise BackendUnavailableError("Query catalogue is unavailable.") from exc
    words = await asyncio.to_thread(described_in_project, project_root(), f"{schema}.{table}")
    comments = {
        **{name.lower(): text for name, text in described.column_comments.items()},
        **(words.columns if words else {}),
    }
    return CatalogTableDetails(
        env=env,
        nessie_ref=workspace.nessie_ref,
        catalog=workspace.scope,
        schema_name=schema,
        table=table,
        kind=kind,
        comment=(words.description if words else None) or described.comment,
        columns=[
            CatalogColumn(name=name, data_type=data_type, comment=comments.get(name.lower()))
            for name, data_type in pairs
        ],
        ddl=described.ddl,
        row_count=described.row_count,
        snapshot_id=described.snapshot_id,
        committed_at=described.committed_at,
    )


@router.get("/query/catalog/sample", response_model=CatalogSample)
async def v1_query_catalog_sample(
    request: Request,
    env: Environment,
    schema: str = Query(max_length=256),
    table: str = Query(max_length=256),
) -> CatalogSample:
    """Read the first rows of a table or view."""
    workspace = _workspace(request, env, _TABLE_QUERY, sessions=False)
    name = _quoted(workspace.scope, schema, table)
    try:
        sql = workspace.engine.validate(
            f"SELECT * FROM {name} LIMIT {_SAMPLE_ROWS + 1}", workspace.scope
        )
        _require_tables(request, env, workspace, sql)
        result = await workspace.engine.run(
            sql, scope=workspace.scope, limit=_SAMPLE_ROWS, budget=_CATALOG_BUDGET
        )
    except (ReadOnlyQueryRejected, ReadOnlyQueryInvalid) as exc:
        raise UnprocessableInputError(str(exc)) from exc
    except (ReadOnlyQueryLimitExceeded, ReadOnlyQueryUnavailable) as exc:
        raise BackendUnavailableError("The data preview is unavailable.") from exc
    return CatalogSample(
        env=env,
        schema_name=schema,
        table=table,
        columns=[CatalogSampleColumn.model_validate(column) for column in result["columns"]],
        rows=finite(result["rows"]),
        has_more=result["has_more"],
    )


def _like(value: str) -> str:
    escaped = value.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return _name_literal(f"%{escaped}%", "search")


@router.get("/query/catalog/search", response_model=CatalogSearch)
async def v1_query_catalog_search(
    request: Request, env: Environment, q: str = Query(min_length=2, max_length=64)
) -> CatalogSearch:
    """Find schemas, tables, views and columns by name across the whole catalogue."""
    workspace = _workspace(request, env, _SEARCH_QUERY, sessions=False)
    relations = await _visible(request, env, workspace)
    pattern = _like(q.strip())
    hidden = "table_schema <> 'information_schema'"
    tables = await _catalog_read(
        workspace,
        f"SELECT table_schema, table_name, table_type FROM {_relation(relations.tables)} "
        f"WHERE {hidden} AND (lower(table_name) LIKE {pattern} ESCAPE '!' "
        f"OR lower(table_schema) LIKE {pattern} ESCAPE '!') "
        "ORDER BY table_schema, table_name LIMIT 51",
        50,
    )
    columns = await _catalog_read(
        workspace,
        "SELECT table_schema, table_name, column_name, data_type "
        f"FROM {_relation(relations.columns)} "
        f"WHERE {hidden} AND lower(column_name) LIKE {pattern} ESCAPE '!' "
        "ORDER BY table_schema, table_name, ordinal_position LIMIT 51",
        50,
    )
    items = [
        CatalogHit(
            schema_name=str(row["table_schema"]),
            table=str(row["table_name"]),
            kind=_kind(row),
        )
        for row in tables["rows"]
    ] + [
        CatalogHit(
            schema_name=str(row["table_schema"]),
            table=str(row["table_name"]),
            kind="column",
            column=str(row["column_name"]),
            data_type=str(row["data_type"]) if row.get("data_type") is not None else None,
        )
        for row in columns["rows"]
    ]
    return CatalogSearch(
        env=env,
        catalog=workspace.scope,
        q=q,
        items=items,
        truncated=bool(tables["has_more"] or columns["has_more"]),
    )


@router.get("/query/refs", response_model=QueryRefs)
async def v1_query_refs(request: Request, env: Environment) -> QueryRefs:
    """Name the branch that queries read."""
    workspace = _workspace(request, env)
    return QueryRefs(
        env=env, items=[QueryRef(env=env, name=workspace.nessie_ref, catalog=workspace.scope)]
    )


@router.get("/query/engines", response_model=QueryEngines)
async def v1_query_engines(request: Request, env: Environment) -> QueryEngines:
    """Name the engine that runs the queries, and what it can do."""
    workspace = _workspace(request, env)
    engine = workspace.engine
    return QueryEngines(
        env=env,
        items=[
            QueryEngine(
                id=workspace.engine_name,
                status="configured",
                display_name=engine.display_name,
                sql_dialect=engine.sql_dialect,
                can_explain=isinstance(engine, ReadOnlyExplain),
                can_browse=isinstance(engine, ReadOnlyCatalog),
                can_write=resolve_sql_write(workspace.engine_name) is not None,
            )
        ],
    )


@router.get("/queries/history", response_model=QueryHistoryPage)
async def v1_query_history(
    request: Request,
    env: Environment,
    limit: int = Query(default=50, ge=1, le=100),
) -> QueryHistoryPage:
    """List the queries that finished, with your own SQL. That of others is left out."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit"}))
    if not get_process_settings().api_database_url:
        return QueryHistoryPage(
            env=env,
            status="unavailable",
            reason="durable_query_evidence_not_configured",
            items=[],
            truncated=False,
        )
    from phlo_api.query_history import list_query_executions

    records = await asyncio.to_thread(
        list_query_executions, env, target.nessie_ref, limit + 1, reader=_actor(request)
    )
    return QueryHistoryPage(
        env=env,
        status="partial",
        reason="completed_workspace_executions_only",
        items=[QueryHistoryItem.model_validate(record) for record in records[:limit]],
        truncated=len(records) > limit,
    )


def _own_work(request: Request, env: Environment, payload: QueryRequest) -> OwnWork | None:
    """What the SQL shows or changes of phlo itself, when it is about that."""
    actor = get_request_principal(request)
    if actor is None:
        return None
    work = plan_own_sql(request, actor, payload.sql, access_of(request, env))
    if work is not None and work.changes and payload.read_only:
        raise ReadOnlyQueryInvalid("This changes phlo itself, and the request was only to read.")
    return work


async def _checked_sql(
    request: Request, env: Environment, workspace: Workspace, payload: QueryRequest
) -> tuple[str, PlannedChange | None]:
    """A query that this person may run, or the change to tables that it makes."""
    from phlo_api.api.v1_assets import declared_tables

    look = read_look(payload.sql, dialect=workspace.engine.sql_dialect, scope=workspace.scope)
    if look is not None:
        relations = await _visible(request, env, workspace)
        return await look_sql(look, relations, partial(_catalog_read, workspace)), None
    sql = await rewrite_query_sql(
        payload.sql,
        workspace.engine,
        workspace.scope,
        partial(_require_tables, request, env, workspace),
    )
    target = _targets()[env]
    change = await plan_change(
        sql,
        engine_name=workspace.engine_name,
        engine=workspace.engine,
        scope=workspace.scope,
        env=env,
        nessie_ref=target.nessie_ref,
        declared=partial(declared_tables, target.dagster_location),
        access=access_of(request, env),
        read_only=payload.read_only,
    )
    if change is None:
        sql = workspace.engine.validate(sql, workspace.scope)
        _require_tables(request, env, workspace, sql)
    return sql, change


@router.post("/queries", response_model=QuerySessionView, status_code=202)
async def v1_query_submit(
    request: Request, env: Environment, payload: QueryRequest
) -> QuerySessionView:
    """Run SQL: a query, or a change to the tables that your role lets you change."""
    workspace = _prepare_query_attempt(request, env, operation="query.attempt", sql=payload.sql)
    nessie_ref = workspace.nessie_ref
    sql, change = payload.sql, None
    try:
        refuse_own_statement(payload.sql)
        if explained_query(payload.sql, workspace.engine.sql_dialect) is not None:
            return await v1_query_explain(request, env, payload)
        _check_engine(workspace, payload)
        access = _own_work(request, env, payload)
        if isinstance(access, AccessWork):
            await try_hiding(access, workspace.engine, workspace.scope)
        if access is None:
            sql, change = await _checked_sql(request, env, workspace, payload)
    except (ReadOnlyQueryInvalid, StatementInvalid, QueryDeniedError) as exc:
        _audit_query(
            request,
            operation="query.attempt",
            target=f"{env}:{nessie_ref}",
            sql=payload.sql,
            outcome="denied",
        )
        if isinstance(exc, QueryDeniedError):
            raise
        raise HTTPException(
            status_code=422, detail={"error": "invalid_query", "message": str(exc)}
        ) from exc
    query_id = uuid4().hex
    session = QuerySession(
        query_id=query_id,
        actor=_actor(request),
        name=name_of(get_request_principal(request)),
        env=env,
        nessie_ref=nessie_ref,
        sql=sql,
        workspace=workspace,
        row_limit=payload.row_limit,
        change=change,
        access=access,
        typed=payload.sql,
    )
    _remember_session(session)
    return _query_view(session)


async def _caller_left(request: Request) -> None:
    """Return when the caller hangs up. `is_disconnected` never sees it behind middleware."""
    while (await request.receive())["type"] != "http.disconnect":
        pass


@router.post("/queries/rows", response_model=QueryResult)
async def v1_query_rows(request: Request, env: Environment, payload: QueryRequest) -> Response:
    """Run a query and answer with its rows, for a program that waits. It changes nothing."""
    payload = payload.model_copy(update={"read_only": True})
    workspace = _prepare_query_attempt(
        request, env, operation="query.attempt", sql=payload.sql, sessions=False
    )
    try:
        refuse_own_statement(payload.sql)
        _check_engine(workspace, payload)
        sql, _ = await _checked_sql(request, env, workspace, payload)
    except (ReadOnlyQueryInvalid, StatementInvalid, QueryDeniedError) as exc:
        _audit_query(
            request,
            operation="query.attempt",
            target=f"{env}:{workspace.nessie_ref}",
            sql=payload.sql,
            outcome="denied",
        )
        if isinstance(exc, QueryDeniedError):
            raise
        raise UnprocessableInputError(str(exc)) from exc
    session = QuerySession(
        query_id=uuid4().hex,
        actor=_actor(request),
        env=env,
        nessie_ref=workspace.nessie_ref,
        sql=sql,
        workspace=workspace,
        row_limit=payload.row_limit,
        budget=_ROWS_BUDGET,
        keep=False,
    )
    running = asyncio.create_task(_execute_session(session))
    leaving = asyncio.create_task(_caller_left(request))
    await asyncio.wait({running, leaving}, return_when=asyncio.FIRST_COMPLETED)
    leaving.cancel()
    # Nobody waits for the answer of a chart that was closed.
    session.cancel_requested = not running.done()
    await running
    if session.status != "completed" or session.result is None:
        raise UnprocessableInputError(session.error or "The query was stopped.")
    answer = await asyncio.to_thread(QueryResult(**session.result).model_dump_json)
    return Response(answer, media_type="application/json")


@router.post("/queries/explain", response_model=QuerySessionView, status_code=202)
async def v1_query_explain(
    request: Request, env: Environment, payload: QueryRequest
) -> QuerySessionView:
    """Show how the engine would run a query, without running it."""
    workspace = _prepare_query_attempt(request, env, operation="query.explain", sql=payload.sql)
    nessie_ref = workspace.nessie_ref
    try:
        asked = explained_query(payload.sql, workspace.engine.sql_dialect) or payload.sql
        refuse_to_explain(asked)
        _check_engine(workspace, payload)
        _check_explain(workspace)
        may_read = partial(_require_tables, request, env, workspace)
        asked = await rewrite_query_sql(asked, workspace.engine, workspace.scope, may_read)
        sql = workspace.engine.validate(asked, workspace.scope)
        may_read(sql)
    except (ReadOnlyQueryInvalid, QueryDeniedError) as exc:
        _audit_query(
            request,
            operation="query.explain",
            target=f"{env}:{nessie_ref}",
            sql=payload.sql,
            outcome="denied",
        )
        if isinstance(exc, QueryDeniedError):
            raise
        raise HTTPException(
            status_code=422, detail={"error": "invalid_query", "message": str(exc)}
        ) from exc
    query_id = uuid4().hex
    session = QuerySession(
        query_id=query_id,
        actor=_actor(request),
        name=name_of(get_request_principal(request)),
        env=env,
        nessie_ref=nessie_ref,
        sql=sql,
        workspace=workspace,
        row_limit=payload.row_limit,
        explain=True,
        typed=payload.sql,
    )
    _remember_session(session)
    return _query_view(session)


def _session_for_actor(query_id: str, request: Request, env: Environment) -> QuerySession:
    session = _QUERY_SESSIONS.get(query_id)
    if session is None and get_process_settings().api_database_url:
        from phlo_api.query_history import load_query_execution

        record = load_query_execution(query_id, env, _actor(request))
        if record is not None:
            session = QuerySession(
                query_id=query_id,
                actor=_actor(request),
                env=env,
                nessie_ref=record["nessie_ref"],
                sql=record["statement"],
                workspace=None,
                row_limit=100,
                engine_name=record.get("engine"),
            )
            session.status = "completed"
            session.result = dict(record["result"])
            session.kept = session.result.pop("change", None) or {}
            session.created_at = session.updated_at = record["completed_at"]
            session.evidence_available = True
    if session is None or session.actor != _actor(request) or session.env != env:
        raise HTTPException(status_code=404, detail={"error": "query_not_found"})
    return session


@router.post("/queries/{query_id}/cancel", response_model=QuerySessionView)
async def v1_query_cancel(query_id: str, request: Request, env: Environment) -> QuerySessionView:
    """Stop a query."""
    session = _session_for_actor(query_id, request, env)
    if session.status in {"queued", "running"}:
        _audit_query(
            request,
            operation="query.cancel",
            target=f"{session.env}:{session.nessie_ref}:{query_id}",
            sql=session.sql,
            outcome="requested",
        )
        session.cancel_requested = True
        session.status = "cancelling"
        session.updated_at = datetime.now(UTC)
    return _query_view(session)


@router.get(
    "/queries/{query_id}/csv",
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def v1_query_csv(query_id: str, request: Request, env: Environment) -> Response:
    """Download the rows of a query as CSV."""
    session = _session_for_actor(query_id, request, env)
    if session.status != "completed" or session.result is None:
        raise HTTPException(status_code=409, detail={"error": "query_not_complete"})
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    columns = session.result["columns"]
    writer.writerow([column["name"] for column in columns])
    for row in session.result["rows"]:
        writer.writerow([csv_cell(row[column["name"]]) for column in columns])
    data = output.getvalue().encode("utf-8")
    if len(data) > _QUERY_BUDGET.response_bytes:
        raise HTTPException(status_code=413, detail={"error": "csv_limit_exceeded"})
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="query-{query_id}.csv"'},
    )


@router.get("/queries/saved", response_model=SavedQueryPage)
async def v1_saved_queries(request: Request, env: Environment) -> SavedQueryPage:
    """List your own saved queries and those of the workspace."""
    nessie_ref = _workspace(request, env).nessie_ref
    actor = _actor(request)
    return SavedQueryPage(
        env=env,
        personal=signed_in({"subject": actor}),
        can_share=await may_http_operation(request, _SHARE_QUERIES, {}),
        items=[item for item in _load_saved() if _is_visible(item, actor, env, nessie_ref)],
    )


@router.post("/queries/saved", response_model=SavedQuery, status_code=201)
async def v1_saved_query_create(
    request: Request, env: Environment, payload: SavedQueryRequest
) -> SavedQuery:
    """Save a query, for yourself or for the workspace."""
    if payload.env != env:
        raise HTTPException(status_code=422, detail={"error": "environment_mismatch"})
    workspace = _workspace(request, env)
    nessie_ref = workspace.nessie_ref
    actor = _actor(request)
    scope = _scope_for(payload.scope, actor)
    if scope == "workspace":
        await enforce_http_operation(request, _SHARE_QUERIES, {})
    sql = _validate_saved_sql(payload.sql, workspace)
    now = datetime.now(UTC)
    item = SavedQuery(
        id=uuid4().hex,
        scope=scope,
        owner=actor if signed_in({"subject": actor}) else None,
        env=payload.env,
        nessie_ref=nessie_ref,
        name=_saved_name(payload.name),
        sql=sql,
        version=1,
        created_at=now,
        updated_at=now,
        metadata=safe_metadata(payload.metadata),
    )

    def create() -> dict[str, Any]:
        def append(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            saved = [SavedQuery.model_validate_json(json.dumps(value)) for value in items]
            _refuse_a_full_list(saved, scope, actor=actor, env=env, nessie_ref=nessie_ref)
            _free_name(item.name, saved, item)
            return [*items, item.model_dump(mode="json")]

        mutate_collection(project_root(), _QUERY_COLLECTION, append)
        return item.model_dump(mode="json")

    result = replay_or_execute(
        idempotency_key=_idempotency_key(request),
        operation="query.saved.create",
        target=f"{payload.env}:{nessie_ref}:saved_queries:{scope}:{actor}",
        execute=create,
        audit=lambda value: _audit_saved(
            request=request,
            operation="query.saved.create",
            target=f"{payload.env}:{nessie_ref}:{item.id}",
            payload={
                "sql_sha256": hashlib.sha256(sql.encode()).hexdigest(),
                "scope": value["scope"],
            },
            result={"version": value["version"]},
        ),
    )
    return SavedQuery.model_validate_json(json.dumps(result))


@router.put("/queries/saved/{query_id}", response_model=SavedQuery)
async def v1_saved_query_update(
    query_id: str, request: Request, env: Environment, payload: SavedQueryUpdate
) -> SavedQuery:
    """Change a saved query: one of yours, or one of the workspace."""
    if payload.env != env:
        raise HTTPException(status_code=422, detail={"error": "environment_mismatch"})
    workspace = _workspace(request, env)
    nessie_ref = workspace.nessie_ref
    sql = _validate_saved_sql(payload.sql, workspace)
    name = _saved_name(payload.name)
    actor = _actor(request)
    if payload.scope is not None:
        _scope_for(payload.scope, actor)
    opened = await _require_saved_scope(request, query_id, payload.scope)

    def update(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        saved = [SavedQuery.model_validate_json(json.dumps(item)) for item in items]
        current = _changeable(
            saved,
            query_id,
            actor=actor,
            env=env,
            nessie_ref=nessie_ref,
            version=payload.expected_version,
        )
        if current.scope != opened:
            raise _saved_query_stale()
        scope = payload.scope or current.scope
        moves = scope != current.scope
        if moves and scope == "user" and current.owner != actor:
            raise MutationDeferred(
                status_code=409,
                detail={
                    "error": "saved_query_not_yours",
                    "message": "Only who saved this query first can take it back. "
                    "Save a copy of your own.",
                },
            )
        if moves:
            _refuse_a_full_list(saved, scope, actor=actor, env=env, nessie_ref=nessie_ref)
        if moves or name != current.name:
            _free_name(name, saved, current.model_copy(update={"scope": scope}))
        replacement = current.model_copy(
            update={
                "scope": scope,
                "name": name,
                "sql": sql,
                "metadata": safe_metadata(payload.metadata),
                "version": current.version + 1,
                "updated_at": datetime.now(UTC),
            }
        )
        return [
            replacement.model_dump(mode="json")
            if item.id == query_id
            else item.model_dump(mode="json")
            for item in saved
        ]

    def execute_update() -> dict[str, Any]:
        items = mutate_collection(project_root(), _QUERY_COLLECTION, update)
        return next(item for item in items if item["id"] == query_id)

    result = replay_or_execute(
        idempotency_key=_idempotency_key(request),
        operation="query.saved.update",
        target=f"{payload.env}:{nessie_ref}:{query_id}:{actor}",
        execute=execute_update,
        audit=lambda value: _audit_saved(
            request=request,
            operation="query.saved.update",
            target=f"{payload.env}:{nessie_ref}:{query_id}",
            payload={
                "sql_sha256": hashlib.sha256(sql.encode()).hexdigest(),
                "scope": value["scope"],
            },
            result={"version": value["version"]},
        ),
    )
    return SavedQuery.model_validate_json(json.dumps(result))


@router.delete("/queries/saved/{query_id}", status_code=204)
async def v1_saved_query_delete(
    query_id: str, request: Request, env: Environment, payload: SavedQueryDelete
) -> Response:
    """Delete a saved query: one of yours, or one of the workspace."""
    if payload.env != env:
        raise HTTPException(status_code=422, detail={"error": "environment_mismatch"})
    nessie_ref = _workspace(request, env).nessie_ref
    actor = _actor(request)
    opened = await _require_saved_scope(request, query_id, None)

    def delete(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        saved = [SavedQuery.model_validate_json(json.dumps(item)) for item in items]
        current = _changeable(
            saved,
            query_id,
            actor=actor,
            env=env,
            nessie_ref=nessie_ref,
            version=payload.expected_version,
        )
        if current.scope != opened:
            raise _saved_query_stale()
        return [item.model_dump(mode="json") for item in saved if item.id != query_id]

    def execute_delete() -> dict[str, Any]:
        mutate_collection(project_root(), _QUERY_COLLECTION, delete)
        return {"deleted": True}

    replay_or_execute(
        idempotency_key=_idempotency_key(request),
        operation="query.saved.delete",
        target=f"{payload.env}:{nessie_ref}:{query_id}:{actor}",
        execute=execute_delete,
        audit=lambda _: _audit_saved(
            request=request,
            operation="query.saved.delete",
            target=f"{payload.env}:{nessie_ref}:{query_id}",
            payload={"expected_version": payload.expected_version},
            result={"deleted": True},
        ),
    )
    return Response(status_code=204)


@router.get("/queries/{query_id}", response_model=QuerySessionView)
async def v1_query_result(query_id: str, request: Request, env: Environment) -> QuerySessionView:
    """Read the state and the rows of a query."""
    return _query_view(_session_for_actor(query_id, request, env))
