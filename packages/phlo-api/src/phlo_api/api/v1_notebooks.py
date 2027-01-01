"""Notebook files, Jupyter kernels, schedules and publishing for the Observatory Notebooks page.

Files are plain ``.ipynb`` documents under ``<project>/notebooks``. Kernels run
Python on the API host, so they are off unless the operator sets
``PHLO_NOTEBOOK_KERNELS=1`` on a single-process API.
Lakehouse SQL never runs in a kernel: the API checks each table that it names
and runs it on a query engine (the one the cell picks from those installed, else
the selected one). The rows of a query are bound into the kernel under the
cell's result name. A change to tables returns no rows, so it needs no name.

Cells run in the background: starting a run returns at once and the page polls
it, seeing output as it arrives. Each cell's last output is kept outside git so
reopening a notebook shows its results.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from phlo.ai_functions.statements import Asker, OnProgress, fetch_with, with_answers
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import list_capabilities, resolve_read_only_query
from phlo.capabilities.sql_write import GivenRows
from phlo.config.project import runs_without_containers
from phlo.identity.bridge import ROLE_IN_USE, RoleNotHeldError, checked_email
from phlo.rbac.models import CanonicalAction
from phlo.rbac.statements import is_own_sql
from phlo.security.reader import reading_as
from phlo.sql_changes import tables_read
from pydantic import Field

from phlo_api import notebook_files as files
from phlo_api import notebook_git
from phlo_api import notebook_signing as signing
from phlo_api import notebook_state as state
from phlo_api.access_sql import AccessWork, try_hiding
from phlo_api.api.authentication import get_request_principal
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.api.v1 import _target, _targets, is_allowed
from phlo_api.api.v1_assets import declared_tables
from phlo_api.data_changes import GivenByName, PlannedChange, make_change, plan_change, told
from phlo_api.errors import (
    BackendUnavailableError,
    BadInputError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PhloApiError,
    UnprocessableInputError,
)
from phlo_api.notebook_kernels import (
    REGISTRY,
    ExecutionResult,
    FrameNotShared,
    KernelBusy,
    KernelLimitReached,
    KernelNotFound,
    KernelNotReady,
    KernelOutput,
    KernelRecord,
    KernelsUnavailable,
    PackagesDisabled,
    PackagesInvalid,
    RunRecord,
    normalize_packages,
)
from phlo_api.notebook_runner import CellWork, is_use_role, run_cell, run_notebook
from phlo_api.observatory_api.v1_preview import PreviewBudget
from phlo_api.own_sql import OwnWork, plan_own_sql, run_own_sql
from phlo_api.semantic_sql import rewrite_query_sql
from phlo_api.settings import ApiDeploymentSettings, get_deployment_settings
from phlo_api.sql_access import (
    DataAccess,
    access_of,
    access_without_request,
)
from phlo_api.sql_statements import StatementInvalid, use_role
from phlo_api.trino_read_only import TrinoReadOnlyQuery
from phlo_api.v1_contract import Environment, RoleChoice, WireModel

router = APIRouter(tags=["v1 notebooks"])
_PATH_QUERY = frozenset({"env", "path"})
_DELETE_QUERY = frozenset({"env", "path", "digest"})
ResultName = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
EngineName = Field(default=None, pattern=files.QUERY_ENGINE_NAME.pattern)
Digest = Field(pattern=r"^[a-f0-9]{64}$")


# -- wire models ----------------------------------------------------------------


class NotebookSummary(WireModel):
    path: str
    size: int
    modified_at: datetime


class QueryEngineInfo(WireModel):
    """The engine SQL cells run on, or why none can."""

    name: str | None
    label: str | None
    dialect: str | None
    available: bool
    reason: str | None = None
    # The catalog browser is the Query page's, which reads the preview Trino.
    # Notebooks only offer it when SQL cells run on that engine too.
    catalog_browser: bool = False


class NotebookList(WireModel):
    env: Environment
    root: str
    items: list[NotebookSummary]
    truncated: bool
    # The selected engine: what a SQL cell that picks none runs on.
    query_engine: QueryEngineInfo
    # Every installed engine with a read-only path, for a cell to pick from.
    query_engines: list[QueryEngineInfo] = Field(default_factory=list)
    # Why no notebook can run here, whoever asks. Null when kernels can start.
    kernels_off: str | None = None


class NotebookCell(WireModel):
    id: str = Field(min_length=1, max_length=64)
    kind: Literal["markdown", "python", "sql"]
    source: str = Field(max_length=256 * 1024)
    name: str | None = ResultName
    engine: Literal["lakehouse", "trino", "duckdb"] | None = None
    query_engine: str | None = EngineName


class NotebookScheduleView(WireModel):
    cron: str
    env: Environment
    owner: str
    role: str | None = None
    enabled: bool
    # False when the notebook changed since it was scheduled (or the file was
    # edited outside Observatory): it will not run until it is set again.
    approved: bool = True


class NotebookAccess(WireModel):
    edit: bool
    run: bool
    schedule: bool
    publish: bool


class Notebook(WireModel):
    env: Environment
    path: str
    digest: str
    nessie_ref: str
    cells: list[NotebookCell]
    packages: list[str]
    schedule: NotebookScheduleView | None
    # The role that its SQL works in, or null for the role of whoever runs it.
    role: str | None = None
    access: NotebookAccess


class NotebookWrite(WireModel):
    cells: list[NotebookCell] = Field(max_length=500)
    expected_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    packages: list[str] = Field(default_factory=list, max_length=50)
    role: str | None = Field(default=None, pattern=files.ROLE_NAME.pattern)


class NotebookMove(WireModel):
    to: str = Field(min_length=1, max_length=512)
    expected_digest: str = Digest


class NotebookScheduleWrite(WireModel):
    cron: str | None = Field(default=None, max_length=120)
    env: Environment | None = None
    enabled: bool = True
    expected_digest: str = Digest


class KernelStart(WireModel):
    path: str = Field(min_length=1, max_length=512)


class KernelView(WireModel):
    id: str
    env: Environment
    path: str
    status: Literal["installing", "starting", "failed", "idle", "busy"]
    message: str | None
    packages: list[str]
    execution_count: int


class CellOutput(WireModel):
    type: Literal["stream", "result", "image", "error"]
    text: str | None = None
    name: str | None = None
    png: str | None = None
    ename: str | None = None


class TableColumn(WireModel):
    name: str
    type: str | None = None


class TablePreview(WireModel):
    columns: list[TableColumn]
    rows: list[dict[str, Any]]
    row_count: int


class CellRun(WireModel):
    status: Literal["running", "ok", "error", "timeout", "cancelled"]
    execution_count: int | None
    duration_ms: int
    outputs: list[CellOutput]
    truncated: bool
    table: TablePreview | None = None
    # After USE ROLE: the role to send with the cells that follow.
    use_role: RoleChoice | None = None


class RunStart(WireModel):
    kind: Literal["python", "duckdb", "sql", "trino"]
    source: str = Field(max_length=256 * 1024)
    name: str | None = ResultName
    query_engine: str | None = EngineName
    cell_id: str | None = Field(default=None, min_length=1, max_length=64)
    path: str | None = Field(default=None, max_length=512)


class RunView(WireModel):
    id: str
    kernel: str
    status: Literal["running", "ok", "error", "timeout", "cancelled"]
    result: CellRun | None


class KernelVariable(WireModel):
    name: str
    type: str
    shape: str | None = None
    preview: str | None = None


class KernelVariables(WireModel):
    items: list[KernelVariable]


class KernelPackage(WireModel):
    name: str
    version: str
    source: Literal["notebook", "base"]


class KernelPackages(WireModel):
    requested: list[str]
    items: list[KernelPackage]


class CompleteRequest(WireModel):
    code: str = Field(max_length=256 * 1024)
    cursor: int = Field(ge=0)


class Completions(WireModel):
    matches: list[str]
    cursor_start: int
    cursor_end: int


class SavedOutput(WireModel):
    cell_id: str
    source_sha256: str
    actor: str
    finished_at: datetime
    run: CellRun


class NotebookOutputs(WireModel):
    items: list[SavedOutput]
    retention_days: int


class NotebookRunCell(WireModel):
    cell_id: str
    status: str
    duration_ms: int
    error: str | None = None


class NotebookRun(WireModel):
    id: str
    trigger: Literal["manual", "schedule"]
    actor: str
    env: Environment
    status: Literal["running", "ok", "failed"]
    started_at: datetime
    finished_at: datetime | None
    message: str | None
    cells: list[NotebookRunCell]


class NotebookRuns(WireModel):
    items: list[NotebookRun]
    schedules_enabled: bool


class GitState(WireModel):
    enabled: bool
    branch: str | None
    protected: bool
    changed: list[str]
    message: str | None = None


class GitCommitRequest(WireModel):
    paths: list[str] = Field(min_length=1, max_length=50)
    message: str = Field(min_length=1, max_length=2000)


class GitCommitView(WireModel):
    branch: str
    commit: str


# -- helpers --------------------------------------------------------------------


def _actor(request: Request) -> str:
    principal = get_request_principal(request)
    return principal.subject if principal is not None else "development:anonymous"


def _author(request: Request) -> str:
    principal = get_request_principal(request)
    subject = principal.subject if principal is not None else "observatory"
    email = getattr(principal, "email", None) or f"{subject}@users.phlo.invalid"
    name = subject.replace("<", "").replace(">", "")[:120]
    return f"{name} <{str(email).replace('<', '').replace('>', '')}>"


def _audit(
    request: Request, operation: str, target: str, payload: dict[str, Any], outcome: str
) -> None:
    audit_operation(
        operation=operation,
        target=target,
        dry_run=False,
        auth={"subject": _actor(request), "scopes": []},
        payload=payload,
        result={"outcome": outcome},
    )


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _deployment() -> ApiDeploymentSettings:
    try:
        return get_deployment_settings()
    except ValueError as exc:
        raise BackendUnavailableError("Notebook settings are invalid.") from exc


def _registry(deployment: ApiDeploymentSettings) -> Any:
    REGISTRY.configure(
        root=Path(deployment.notebook_kernel_dir) if deployment.notebook_kernel_dir else None,
        gateway_url=deployment.notebook_gateway_url,
        gateway_token=deployment.notebook_gateway_token(),
    )
    return REGISTRY


def _kernels_off(deployment: ApiDeploymentSettings) -> str | None:
    """Why no notebook can run in this deployment, or None when kernels can start."""
    if not deployment.notebook_kernels:
        needs = (
            " They run in a container, so this needs Docker or Podman."
            if runs_without_containers(project_root())
            else ""
        )
        return (
            f"Notebook kernels are not installed.{needs} "
            "Add them with: uv run phlo services add notebooks"
        )
    if not deployment.query_single_process or deployment.web_concurrency != 1:
        return (
            "Notebook kernels need one API process (PHLO_V1_QUERY_SINGLE_PROCESS=1, "
            "WEB_CONCURRENCY=1)."
        )
    return None


def _require_kernels() -> ApiDeploymentSettings:
    deployment = _deployment()
    if off := _kernels_off(deployment):
        raise BackendUnavailableError(off, code="notebook_kernels_disabled")
    _registry(deployment)
    return deployment


def _schedule_key() -> str:
    key = _deployment().notebook_schedule_key()
    if key is None:
        raise BackendUnavailableError(
            "Notebook schedules need PHLO_NOTEBOOK_SCHEDULE_KEY (at least 32 characters). "
            "Run phlo services init to generate it.",
            code="notebook_schedules_unavailable",
        )
    return key


def _resign_for(
    request: Request,
    env: Environment,
    path: str,
    schedule: files.NotebookSchedule,
    cells: list[files.NotebookCell],
    settings: files.NotebookSettings,
) -> files.NotebookSchedule:
    """Re-sign a schedule for new code only when its owner, still allowed to run it, saves."""
    key = _deployment().notebook_schedule_key()
    draft = files.NotebookDocument(path=path, digest="", cells=tuple(cells), settings=settings)
    query = signing.needs_query(draft)
    if (
        key is None
        or schedule.owner != _actor(request)
        or not is_allowed(request, schedule.env, CanonicalAction.RUN_MANAGE.value, "project")
        or not is_allowed(request, schedule.env, CanonicalAction.RUN_EXECUTE.value, "project")
        or (query and not access_of(request, schedule.env).may_query_something())
    ):
        return schedule
    return signing.sign(
        key, path, replace(_as_owner(request, schedule, settings.role), query=query), draft
    )


def _as_owner(
    request: Request, schedule: files.NotebookSchedule, notebook_role: str | None
) -> files.NotebookSchedule:
    """The schedule with its caller as the person whom its runs work as."""
    actor = get_request_principal(request)
    if actor is None:
        return schedule
    return replace(
        schedule,
        owner=actor.subject,
        owner_type=actor.principal_type,
        owner_groups=tuple(actor.groups),
        owner_email=checked_email(actor),
        # The SQL of a notebook with a role of its own does not work in this one, so
        # losing it must not stop the schedule.
        role=None if notebook_role else actor.attributes.get(ROLE_IN_USE),
    )


def _carry_schedule(
    project: Path, old_path: str, document: files.NotebookDocument
) -> files.NotebookDocument:
    """Keep a moved notebook's valid schedule valid at its new path."""
    schedule = document.settings.schedule
    key = _deployment().notebook_schedule_key()
    if schedule is None or key is None:
        return document
    before = replace(document, path=old_path)
    if not signing.verify(key, before):
        return document
    moved = signing.sign(key, document.path, replace(schedule, signature=None), document)
    return files.write_notebook(
        project,
        document.path,
        list(document.cells),
        document.digest,
        replace(document.settings, schedule=moved),
    )


def _engine_info(env: str, name: str | None = None) -> QueryEngineInfo:
    try:
        name, engine, _ = query_engine(env, name)
    except ReadOnlyQueryUnavailable as exc:
        return QueryEngineInfo(
            name=name, label=None, dialect=None, available=False, reason=str(exc)
        )
    return QueryEngineInfo(
        name=name,
        label=engine.display_name,
        dialect=engine.sql_dialect,
        available=True,
        catalog_browser=isinstance(engine, TrinoReadOnlyQuery),
    )


def _require_query(request: Request, env: Environment) -> None:
    """SQL cells work with lakehouse data: the same permission as the Query page."""
    if not access_of(request, env).may_query_something():
        raise ForbiddenError(
            "You can run Python here but not query the lakehouse.", code="notebook_query_denied"
        )


async def _kernel(request: Request, env: Environment, kernel_id: str) -> KernelRecord:
    _target(request, env)
    _require_kernels()
    try:
        record = await REGISTRY.get(kernel_id, _actor(request))
    except KernelNotFound as exc:
        raise NotFoundError("This kernel has stopped. Start it again from the notebook.") from exc
    except KernelsUnavailable as exc:
        raise BackendUnavailableError(str(exc), code="notebook_kernels_unavailable") from exc
    if record.env != env:
        raise NotFoundError("This kernel has stopped. Start it again from the notebook.")
    return record


def _kernel_view(record: KernelRecord) -> KernelView:
    return KernelView.model_validate(
        {
            "id": record.id,
            "env": record.env,
            "path": record.path,
            "status": REGISTRY.status(record),
            "message": record.message,
            "packages": record.packages,
            "execution_count": record.execution_count,
        }
    )


def _cell_run(result: dict[str, Any] | None) -> CellRun | None:
    return CellRun.model_validate(result) if result else None


def _run_view(run: RunRecord) -> RunView:
    return RunView(id=run.id, kernel=run.kernel, status=run.status, result=_cell_run(run.result))


def _access(request: Request, env: Environment) -> NotebookAccess:
    def allowed(action: CanonicalAction) -> bool:
        return is_allowed(request, env, action.value, "project")

    return NotebookAccess(
        edit=allowed(CanonicalAction.OBJECT_WRITE),
        run=allowed(CanonicalAction.RUN_EXECUTE),
        schedule=allowed(CanonicalAction.RUN_MANAGE),
        publish=allowed(CanonicalAction.ASSET_MANAGE),
    )


def _document(
    request: Request, env: Environment, nessie_ref: str, document: files.NotebookDocument
) -> Notebook:
    schedule = document.settings.schedule
    return Notebook(
        env=env,
        path=document.path,
        digest=document.digest,
        nessie_ref=nessie_ref,
        cells=[NotebookCell(**vars(cell)) for cell in document.cells],
        packages=list(document.settings.packages),
        role=document.settings.role,
        schedule=(
            NotebookScheduleView(
                cron=schedule.cron,
                env=schedule.env,
                owner=schedule.owner,
                role=document.settings.role or schedule.role,
                enabled=schedule.enabled,
                approved=signing.verify(_deployment().notebook_schedule_key(), document),
            )
            if schedule
            else None
        ),
        access=_access(request, env),
    )


def _read(path: str) -> files.NotebookDocument:
    try:
        return files.read_notebook(project_root(), path)
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    except FileNotFoundError as exc:
        raise NotFoundError("No notebook at that path.") from exc
    except files.NotebookInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc


def _changed() -> ConflictError:
    return ConflictError(
        "This notebook changed since you opened it. Reload it before saving.",
        code="notebook_changed",
    )


def notebook_budget(deployment: ApiDeploymentSettings) -> PreviewBudget:
    return PreviewBudget(
        rows=deployment.notebook_max_rows,
        response_bytes=64 * 1024 * 1024,
        page_bytes=32 * 1024 * 1024,
        seconds=min(float(deployment.notebook_cell_timeout), 600.0),
        admission_wait=30.0,
    )


def query_engine(env: str, name: str | None = None) -> tuple[str, ReadOnlyQueryEngine, str]:
    """A query engine's read-only path (``name``, else the selected one) and its scope for ``env``.

    A named engine that is not installed is an error, never the selected engine.
    """
    targets = _targets()
    if env not in targets:
        raise ReadOnlyQueryUnavailable("Environment is not configured.")
    name, engine = resolve_read_only_query(name) if name else resolve_read_only_query()
    return name, engine, engine.scope(env, targets[env].nessie_ref)


def _engines(env: str) -> list[QueryEngineInfo]:
    """Every installed engine with a read-only path, as it stands for ``env``."""
    return [_engine_info(env, name) for name in sorted(list_capabilities("read_only_query"))]


def scheduled_sql(
    deployment: ApiDeploymentSettings,
    document: files.NotebookDocument,
    schedule: files.NotebookSchedule,
) -> Callable[..., Any]:
    """SQL for a scheduled run, with the roles that its owner has when it runs."""
    actor = AuthPrincipal(
        subject=schedule.owner,
        principal_type=schedule.owner_type,
        email=schedule.owner_email,
        groups=schedule.owner_groups,
        attributes={ROLE_IN_USE: schedule.role} if schedule.role else {},
    )
    access = access_without_request(actor, schedule.env)
    if not access.may_in_project(CanonicalAction.RUN_EXECUTE.value):
        raise ForbiddenError(f"{schedule.owner} may no longer run notebooks here.")
    return sql_rows(deployment, _in_notebook_role(access, document))


def _in_notebook_role(access: DataAccess, document: files.NotebookDocument) -> DataAccess:
    role = document.settings.role
    return access.working_as(role) if role else access


async def _checked_sql(
    env: str,
    sql: str,
    engine_name: str | None,
    access: DataAccess,
    given_by_name: GivenByName | None = None,
) -> tuple[ReadOnlyQueryEngine, str, str | PlannedChange]:
    """The engine and its scope, with a query or a change that this person may run."""
    name, engine, scope = query_engine(env, engine_name)

    def require_read(checked: str) -> None:
        access.require_read(tables_read(checked, dialect=engine.sql_dialect, catalog=scope))

    sql = await rewrite_query_sql(sql, engine, scope, require_read)
    target = _targets()[env]
    change = await plan_change(
        sql,
        engine_name=name,
        engine=engine,
        scope=scope,
        env=env,
        nessie_ref=target.nessie_ref,
        declared=partial(declared_tables, target.dagster_location),
        access=access,
        given_by_name=given_by_name,
    )
    if change is not None:
        return engine, scope, change
    checked = engine.validate(sql, scope)
    require_read(checked)
    return engine, scope, checked


def _own_work(request: Request | None, sql: str, access: DataAccess) -> OwnWork | None:
    if not is_own_sql(sql):
        return None
    actor = None if request is None else get_request_principal(request)
    if request is None or actor is None:
        raise StatementInvalid(
            "A scheduled run cannot show or change settings, or who may do what."
        )
    return plan_own_sql(request, actor, sql, access)


def sql_rows(
    deployment: ApiDeploymentSettings, access: DataAccess, request: Request | None = None
) -> Callable[..., Any]:
    """Run notebook SQL: a query on an engine's read-only path, or a change to tables.

    ``access`` says whose roles count. USE ROLE changes that for the SQL after it.
    Without a ``request`` nobody is there, and then SQL cannot change who may do what.
    """
    budget = notebook_budget(deployment)

    async def run(
        env: str,
        sql: str,
        cancelled: Callable[[], bool],
        engine_name: str | None = None,
        given_by_name: GivenByName | None = None,
        on_progress: OnProgress | None = None,
    ) -> dict[str, Any]:
        nonlocal access
        if chosen := use_role(sql):
            access = access.working_as(chosen.role)
            return {"use_role": {"role": chosen.role, "roles": list(access.principal.roles)}}
        if work := _own_work(request, sql, access):
            if isinstance(work, AccessWork) and work.hides:
                _, engine, scope = query_engine(env, engine_name)
                await try_hiding(work, engine, scope)
            await run_own_sql(work)
            if work.view is None:
                return work.rows
            return {
                "said": " ".join(work.view.did),
                "warning": " ".join(work.view.notes) or None,
            }
        with reading_as(access.reader):
            return await query_or_change(
                env, sql, cancelled, engine_name, given_by_name, on_progress
            )

    async def query_or_change(
        env: str,
        sql: str,
        cancelled: Callable[[], bool],
        engine_name: str | None,
        given_by_name: GivenByName | None,
        on_progress: OnProgress | None,
    ) -> dict[str, Any]:
        engine, scope, checked = await _checked_sql(env, sql, engine_name, access, given_by_name)
        if isinstance(checked, PlannedChange):
            await make_change(
                checked,
                seconds=budget.seconds,
                should_cancel=cancelled,
                on_progress=on_progress,
            )
            did, look = told(checked)
            return {"said": did, "warning": look}
        roles = access.principal.roles
        answered = await with_answers(
            checked,
            dialect=engine.sql_dialect,
            fetch=fetch_with(engine, scope, cancelled),
            root=project_root(),
            asker=Asker(access.principal.subject, env, roles[0] if len(roles) == 1 else None),
            should_cancel=cancelled,
            on_progress=on_progress,
        )
        rows = await engine.run(
            answered.sql,
            scope=scope,
            limit=budget.rows,
            budget=budget,
            should_cancel=cancelled,
        )
        return rows | ({"warning": answered.warning} if answered.warning else {})

    return run


# -- files ----------------------------------------------------------------------


@router.get("/notebooks", response_model=NotebookList)
async def v1_notebooks(request: Request, env: Environment) -> NotebookList:
    """List the notebooks."""
    _target(request, env)
    items, truncated = files.list_notebooks(project_root())
    return NotebookList(
        env=env,
        root=files.NOTEBOOK_DIR,
        items=[NotebookSummary(**vars(item)) for item in items],
        truncated=truncated,
        query_engine=_engine_info(env),
        query_engines=_engines(env),
        kernels_off=_kernels_off(_deployment()),
    )


@router.get("/notebooks/content", response_model=Notebook)
async def v1_notebook(request: Request, env: Environment, path: str) -> Notebook:
    """Read one notebook."""
    target = _target(request, env, allowed_query=_PATH_QUERY)
    return _document(request, env, target.nessie_ref, _read(path))


@router.put("/notebooks/content", response_model=Notebook)
async def v1_notebook_save(
    request: Request, env: Environment, path: str, payload: NotebookWrite
) -> Notebook:
    """Save cells and packages; the schedule is kept as it is (it has its own route)."""
    target = _target(request, env, allowed_query=_PATH_QUERY)
    cells = [files.NotebookCell(**cell.model_dump()) for cell in payload.cells]
    try:
        packages = tuple(normalize_packages(payload.packages))
    except PackagesInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc
    settings = files.NotebookSettings(packages=packages, role=payload.role)
    schedule = None
    if payload.expected_digest is not None:
        with suppress(FileNotFoundError, files.NotebookInvalid, files.NotebookPathError):
            schedule = files.read_notebook(project_root(), path).settings.schedule
    if schedule is not None:
        # Its owner saving keeps it running; anyone else's edit pauses it until
        # someone who may schedule it sets it again (see notebook_signing).
        schedule = _resign_for(request, env, path, schedule, cells, settings)
    settings = replace(settings, schedule=schedule)
    try:
        document = files.write_notebook(
            project_root(), path, cells, payload.expected_digest, settings
        )
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    except files.NotebookConflict as exc:
        _audit(request, "notebook.save", f"{env}:{path}", {"cells": len(cells)}, "conflict")
        raise _changed() from exc
    except files.NotebookInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc
    _audit(
        request,
        "notebook.save",
        f"{env}:{path}",
        {"cells": len(cells), "digest": document.digest, "packages": list(packages)},
        "saved",
    )
    return _document(request, env, target.nessie_ref, document)


@router.post("/notebooks/move", response_model=Notebook)
async def v1_notebook_move(
    request: Request, env: Environment, path: str, payload: NotebookMove
) -> Notebook:
    """Rename or move a notebook; its saved outputs and run history move with it."""
    target = _target(request, env, allowed_query=_PATH_QUERY)
    project = project_root()
    try:
        document = files.move_notebook(project, path, payload.to, payload.expected_digest)
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    except FileNotFoundError as exc:
        raise NotFoundError("No notebook at that path.") from exc
    except files.NotebookConflict as exc:
        raise ConflictError(
            "A notebook already exists there, or this one changed since you opened it.",
            code="notebook_changed",
        ) from exc
    except files.NotebookInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc
    state.move_state(project, path, payload.to)
    document = _carry_schedule(project, path, document)
    _audit(request, "notebook.move", f"{env}:{path}", {"to": payload.to}, "moved")
    return _document(request, env, target.nessie_ref, document)


@router.delete("/notebooks/content", status_code=204)
async def v1_notebook_delete(
    request: Request, env: Environment, path: str, digest: str
) -> Response:
    """Delete a notebook, only if it is still the version the caller last saw."""
    _target(request, env, allowed_query=_DELETE_QUERY)
    project = project_root()
    try:
        files.delete_notebook(project, path, digest)
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    except FileNotFoundError as exc:
        raise NotFoundError("No notebook at that path.") from exc
    except files.NotebookConflict as exc:
        raise _changed() from exc
    state.delete_state(project, path)
    _audit(request, "notebook.delete", f"{env}:{path}", {"digest": digest}, "deleted")
    return Response(status_code=204)


@router.put("/notebooks/schedule", response_model=Notebook)
async def v1_notebook_schedule(
    request: Request, env: Environment, path: str, payload: NotebookScheduleWrite
) -> Notebook:
    """Set or clear a notebook's cron schedule; runs execute as the person who set it."""
    target = _target(request, env, allowed_query=_PATH_QUERY)
    current = _read(path)
    schedule = None
    if payload.cron:
        run_env = payload.env or env
        if run_env not in _targets():
            raise UnprocessableInputError("Environment is not configured.", code="notebook_invalid")
        try:
            cron = files.validate_cron(payload.cron)
        except files.NotebookInvalid as exc:
            raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc
        key = _schedule_key()
        query = signing.needs_query(current)
        if query:
            _require_query(request, run_env)
        if not is_allowed(request, run_env, CanonicalAction.RUN_EXECUTE.value, "project"):
            raise ForbiddenError(
                "Scheduling runs the notebook as you, and you may not run notebooks here.",
                code="notebook_run_denied",
            )
        schedule = signing.sign(
            key,
            current.path,
            _as_owner(
                request,
                files.NotebookSchedule(
                    cron=cron,
                    env=run_env,
                    owner=_actor(request),
                    enabled=payload.enabled,
                    since=int(time.time()),
                    query=query,
                ),
                current.settings.role,
            ),
            current,
        )
    settings = replace(current.settings, schedule=schedule)
    try:
        document = files.write_notebook(
            project_root(), path, list(current.cells), payload.expected_digest, settings
        )
    except files.NotebookConflict as exc:
        raise _changed() from exc
    except files.NotebookInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc
    _audit(
        request,
        "notebook.schedule",
        f"{env}:{path}",
        {"cron": schedule.cron if schedule else None, "enabled": payload.enabled},
        "scheduled" if schedule else "cleared",
    )
    return _document(request, env, target.nessie_ref, document)


@router.get("/notebooks/outputs", response_model=NotebookOutputs)
async def v1_notebook_outputs(request: Request, env: Environment, path: str) -> NotebookOutputs:
    """Each cell's last output, with the hash of the source that produced it.

    What somebody else ran can hold rows of any table, so it is for people who
    may read all of them. Your own you always see.
    """
    _target(request, env, allowed_query=_PATH_QUERY)
    try:
        files.resolve_notebook_path(project_root(), path)
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    days = _deployment().notebook_output_days
    actor, sees_all = _actor(request), access_of(request, env).may_know_everything()
    items = []
    for cell_id, value in state.read_outputs(project_root(), path, days).items():
        if not sees_all and value.get("actor") != actor:
            continue
        try:
            items.append(
                SavedOutput(
                    cell_id=cell_id,
                    source_sha256=value["source_sha256"],
                    actor=value["actor"],
                    finished_at=datetime.fromtimestamp(float(value["finished_at"]), UTC),
                    run=CellRun.model_validate(value["run"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return NotebookOutputs(items=items, retention_days=days)


@router.get("/notebooks/runs", response_model=NotebookRuns)
async def v1_notebook_runs(request: Request, env: Environment, path: str) -> NotebookRuns:
    """Whole-notebook runs, newest first: Run in background and scheduled runs."""
    _target(request, env, allowed_query=_PATH_QUERY)
    try:
        files.resolve_notebook_path(project_root(), path)
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    items = []
    for raw in state.read_runs(project_root(), path):
        try:
            items.append(
                NotebookRun.model_validate(
                    {
                        **raw,
                        "started_at": datetime.fromtimestamp(float(raw["started_at"]), UTC),
                        "finished_at": datetime.fromtimestamp(float(raw["finished_at"]), UTC)
                        if raw.get("finished_at")
                        else None,
                    }
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return NotebookRuns(items=items, schedules_enabled=_deployment().notebook_schedules)


@router.post("/notebooks/runs", response_model=NotebookRun, status_code=202)
async def v1_notebook_run_start(request: Request, env: Environment, path: str) -> NotebookRun:
    """Run the saved notebook top to bottom in its own kernel, in the background."""
    _target(request, env, allowed_query=_PATH_QUERY)
    deployment = _require_kernels()
    document = _read(path)
    if any(cell.on_lakehouse for cell in document.cells):
        _require_query(request, env)
    try:
        access = _in_notebook_role(access_of(request, env), document)
    except RoleNotHeldError as exc:
        raise ForbiddenError(str(exc), code="role_not_held") from exc
    actor = _actor(request)
    run_id = uuid4().hex
    started = time.time()
    REGISTRY.spawn(
        run_notebook(
            REGISTRY,
            project=project_root(),
            path=document.path,
            env=env,
            actor=actor,
            trigger="manual",
            query=sql_rows(deployment, access, request),
            timeout=float(deployment.notebook_cell_timeout),
            output_days=deployment.notebook_output_days,
            allow_packages=deployment.notebook_packages,
            run_id=run_id,
        )
    )
    _audit(request, "notebook.run", f"{env}:{path}", {"run": run_id}, "started")
    return NotebookRun(
        id=run_id,
        trigger="manual",
        actor=actor,
        env=env,
        status="running",
        started_at=datetime.fromtimestamp(started, UTC),
        finished_at=None,
        message=None,
        cells=[],
    )


# -- publishing -----------------------------------------------------------------


def _protected(deployment: ApiDeploymentSettings) -> set[str]:
    return {
        branch.strip()
        for branch in deployment.notebook_git_protected_branches.split(",")
        if branch.strip()
    }


@router.get("/notebooks/git", response_model=GitState)
async def v1_notebook_git(request: Request, env: Environment) -> GitState:
    """Say which notebooks changed since the last Git commit."""
    _target(request, env)
    deployment = _deployment()
    if not deployment.notebook_git_commit:
        return GitState(
            enabled=False,
            branch=None,
            protected=True,
            changed=[],
            message="An operator can allow commits from Observatory with PHLO_NOTEBOOK_GIT_COMMIT=1.",
        )
    try:
        current = await notebook_git.status(project_root(), _protected(deployment))
    except notebook_git.GitUnavailable as exc:
        return GitState(enabled=False, branch=None, protected=True, changed=[], message=str(exc))
    return GitState(
        enabled=True,
        branch=current.branch,
        protected=current.protected,
        changed=current.changed,
    )


@router.post("/notebooks/git/commit", response_model=GitCommitView)
async def v1_notebook_git_commit(
    request: Request, env: Environment, payload: GitCommitRequest
) -> GitCommitView:
    """Commit changed notebooks to Git."""
    _target(request, env)
    deployment = _deployment()
    if not deployment.notebook_git_commit:
        raise BackendUnavailableError(
            "Commits from Observatory are off. An operator can allow them with "
            "PHLO_NOTEBOOK_GIT_COMMIT=1.",
            code="notebook_git_disabled",
        )
    try:
        branch, sha = await notebook_git.commit(
            project_root(),
            payload.paths,
            payload.message,
            author=_author(request),
            protected=_protected(deployment),
        )
    except files.NotebookPathError as exc:
        raise BadInputError(str(exc)) from exc
    except notebook_git.GitRefused as exc:
        raise ConflictError(str(exc), code="notebook_git_refused") from exc
    except notebook_git.GitUnavailable as exc:
        raise BackendUnavailableError(str(exc), code="notebook_git_unavailable") from exc
    _audit(
        request,
        "notebook.git.commit",
        f"{env}:{branch}",
        {"paths": sorted(payload.paths), "commit": sha},
        "committed",
    )
    return GitCommitView(branch=branch, commit=sha)


# -- kernels --------------------------------------------------------------------


@router.get("/notebooks/kernels", response_model=list[KernelView])
async def v1_notebook_kernels(request: Request, env: Environment) -> list[KernelView]:
    """List your running kernels. A kernel is the process that runs a notebook's cells."""
    _target(request, env)
    _require_kernels()
    try:
        records = REGISTRY.for_actor(_actor(request))
    except KernelsUnavailable as exc:
        raise BackendUnavailableError(str(exc), code="notebook_kernels_unavailable") from exc
    return [_kernel_view(record) for record in records if record.env == env]


@router.post("/notebooks/kernels", response_model=KernelView, status_code=201)
async def v1_notebook_kernel_start(
    request: Request, env: Environment, payload: KernelStart
) -> KernelView:
    """Start this person's kernel for a notebook, with the packages its file lists."""
    _target(request, env)
    deployment = _require_kernels()
    document = _read(payload.path)
    try:
        record = await REGISTRY.start(
            actor=_actor(request),
            env=env,
            path=payload.path,
            packages=list(document.settings.packages),
            allow_packages=deployment.notebook_packages,
        )
    except KernelsUnavailable as exc:
        raise BackendUnavailableError(str(exc), code="notebook_kernels_unavailable") from exc
    except KernelLimitReached as exc:
        raise ConflictError(str(exc), code="notebook_kernel_limit") from exc
    except PackagesDisabled as exc:
        raise ConflictError(str(exc), code="notebook_packages_disabled") from exc
    except PackagesInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid") from exc
    _audit(
        request,
        "notebook.kernel.start",
        f"{env}:{payload.path}",
        {"kernel": record.id, "packages": record.packages},
        record.state,
    )
    return _kernel_view(record)


_NO_NAME = "SQL cells need a result name."


def _work(payload: RunStart) -> CellWork:
    # SQL on the lakehouse needs a name only when it is a query, which is checked with its tables.
    # ast-grep-ignore: no-tool-name-check, reason: a kind of notebook cell, run in its kernel
    if payload.kind == "duckdb" and not payload.name and not is_use_role(payload.source):
        raise UnprocessableInputError(_NO_NAME, code="notebook_invalid")
    if payload.kind != "python" and not payload.source.strip():
        raise UnprocessableInputError("Write some SQL first.", code="notebook_invalid")
    # ast-grep-ignore: no-tool-name-check, reason: the old name of a kind of notebook cell
    kind = "sql" if payload.kind == "trino" else payload.kind  # "trino" is the old name
    return CellWork(
        kind, payload.source, payload.name, payload.query_engine if kind == "sql" else None
    )


async def _any_frame(name: str) -> GivenRows:
    """Stands in for a data frame that is only read from the kernel when the cell runs."""
    return GivenRows((("value", "varchar"),), "[]")


async def _check_cell(
    request: Request, env: Environment, work: CellWork, access: DataAccess
) -> bool:
    """Refuse a cell that cannot run, before it starts. True when it changes tables."""
    try:
        chosen = use_role(work.source) if work.kind != "python" else None
        if chosen is not None:
            access.working_as(chosen.role)
    except StatementInvalid as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid_query") from exc
    except RoleNotHeldError as exc:
        raise ForbiddenError(str(exc), code="role_not_held") from exc
    if work.kind != "sql" or chosen is not None:
        return False
    _require_query(request, env)
    try:
        if own := _own_work(request, work.source, access):
            changes = own.changes
            if not work.name and not changes:
                raise UnprocessableInputError(_NO_NAME, code="notebook_invalid")
            return changes
        _, _, checked = await _checked_sql(env, work.source, work.engine, access, _any_frame)
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError(
            str(exc)
            if work.engine
            else "The lakehouse query engine is not set up for this environment."
        ) from exc
    except (ReadOnlyQueryInvalid, StatementInvalid) as exc:
        raise UnprocessableInputError(str(exc), code="notebook_invalid_query") from exc
    changes = isinstance(checked, PlannedChange)
    if not work.name and not changes:
        raise UnprocessableInputError(_NO_NAME, code="notebook_invalid")
    return changes


@router.post("/notebooks/kernels/{kernel_id}/runs", response_model=RunView, status_code=202)
async def v1_notebook_kernel_run(
    request: Request, env: Environment, kernel_id: str, payload: RunStart
) -> RunView:
    """Start running a cell. Poll the run for output; it keeps going if the page leaves."""
    record = await _kernel(request, env, kernel_id)
    deployment = _deployment()
    work = _work(payload)
    access = access_of(request, env)
    changes = await _check_cell(request, env, work, access)
    project, actor = project_root(), _actor(request)
    path = payload.path or record.path
    query = sql_rows(deployment, access, request)

    async def body(progress: Callable[[ExecutionResult], None]) -> ExecutionResult:
        try:
            return await run_cell(
                REGISTRY,
                record,
                work,
                env=env,
                query=query,
                timeout=float(deployment.notebook_cell_timeout),
                progress=progress,
            )
        except ReadOnlyQueryRejected as exc:
            return _error(str(exc), exc.error_name or "QueryRejected")
        except ReadOnlyQueryLimitExceeded as exc:
            if changes:
                return _error(str(exc), "ChangeStopped")
            return _error(
                f"{exc} Narrow the query, or ask an operator to raise PHLO_NOTEBOOK_MAX_ROWS.",
                "QueryLimit",
            )
        except ReadOnlyQueryUnavailable as exc:
            return _error(str(exc), "QueryUnavailable")
        except (StatementInvalid, ReadOnlyQueryInvalid, FrameNotShared, PhloApiError) as exc:
            return _error(str(exc), "NotChanged")

    async def keep(run: RunRecord) -> None:
        if payload.cell_id and run.result is not None and run.status != "cancelled":
            state.record_output(
                project,
                path,
                payload.cell_id,
                source_sha256=state.source_hash(payload.source),
                actor=actor,
                run=run.result,
                retention_days=deployment.notebook_output_days,
            )

    try:
        run = await REGISTRY.start_run(record, work.kind, body, on_finish=keep)
    except KernelBusy as exc:
        raise ConflictError(str(exc), code="notebook_kernel_busy") from exc
    except KernelNotReady as exc:
        raise ConflictError(str(exc), code="notebook_kernel_starting") from exc
    _audit(
        request,
        f"notebook.cell.{work.kind}",
        f"{env}:{record.path}",
        {"kernel": kernel_id, "run": run.id, "source_sha256": _sha(payload.source)},
        "started",
    )
    return _run_view(run)


def _error(message: str, name: str) -> ExecutionResult:
    return ExecutionResult("error", None, 0, [KernelOutput(type="error", ename=name, text=message)])


@router.get("/notebooks/kernels/{kernel_id}/runs/{run_id}", response_model=RunView)
async def v1_notebook_kernel_run_status(
    request: Request, env: Environment, kernel_id: str, run_id: str
) -> RunView:
    """Read the output of a cell that is running or has finished."""
    record = await _kernel(request, env, kernel_id)
    try:
        return _run_view(REGISTRY.get_run(record, run_id))
    except KernelNotFound as exc:
        raise NotFoundError("That run is no longer available.") from exc


def _busy() -> ConflictError:
    return ConflictError("The kernel is still running a cell.", code="notebook_kernel_busy")


@router.get("/notebooks/kernels/{kernel_id}/variables", response_model=KernelVariables)
async def v1_notebook_kernel_variables(
    request: Request, env: Environment, kernel_id: str
) -> KernelVariables:
    """List the variables in a kernel's memory."""
    record = await _kernel(request, env, kernel_id)
    try:
        items = await REGISTRY.variables(record)
    except (KernelBusy, KernelNotReady) as exc:
        raise _busy() from exc
    return KernelVariables(items=[KernelVariable.model_validate(item) for item in items])


@router.get("/notebooks/kernels/{kernel_id}/packages", response_model=KernelPackages)
async def v1_notebook_kernel_packages(
    request: Request, env: Environment, kernel_id: str
) -> KernelPackages:
    """Every importable distribution in the kernel, marking the notebook's own."""
    record = await _kernel(request, env, kernel_id)
    try:
        items = await REGISTRY.packages(record)
    except (KernelBusy, KernelNotReady) as exc:
        raise _busy() from exc
    return KernelPackages(
        requested=record.packages, items=[KernelPackage.model_validate(item) for item in items]
    )


@router.post("/notebooks/kernels/{kernel_id}/complete", response_model=Completions)
async def v1_notebook_kernel_complete(
    request: Request, env: Environment, kernel_id: str, payload: CompleteRequest
) -> Completions:
    """Python completions from the live kernel; empty while it runs a cell."""
    record = await _kernel(request, env, kernel_id)
    cursor = min(payload.cursor, len(payload.code))
    return Completions.model_validate(await REGISTRY.complete(record, payload.code, cursor))


@router.post("/notebooks/kernels/{kernel_id}/interrupt", response_model=KernelView)
async def v1_notebook_kernel_interrupt(
    request: Request, env: Environment, kernel_id: str
) -> KernelView:
    """Stop the cell that a kernel is running."""
    record = await _kernel(request, env, kernel_id)
    await REGISTRY.interrupt(record)
    _audit(
        request,
        "notebook.kernel.interrupt",
        f"{env}:{record.path}",
        {"kernel": kernel_id},
        "interrupted",
    )
    return _kernel_view(record)


@router.post("/notebooks/kernels/{kernel_id}/restart", response_model=KernelView)
async def v1_notebook_kernel_restart(
    request: Request, env: Environment, kernel_id: str
) -> KernelView:
    """Start a kernel again, with nothing in its memory."""
    record = await _kernel(request, env, kernel_id)
    try:
        record = await REGISTRY.restart(record)
    except Exception as exc:  # reason: a failed restart leaves a failed kernel to report
        raise BackendUnavailableError(f"The kernel did not restart: {exc}") from exc
    _audit(
        request,
        "notebook.kernel.restart",
        f"{env}:{record.path}",
        {"kernel": kernel_id},
        "restarted",
    )
    return _kernel_view(record)


@router.delete("/notebooks/kernels/{kernel_id}", status_code=204)
async def v1_notebook_kernel_stop(request: Request, env: Environment, kernel_id: str) -> Response:
    """Stop a kernel."""
    record = await _kernel(request, env, kernel_id)
    await REGISTRY.shutdown(record)
    _audit(
        request, "notebook.kernel.stop", f"{env}:{record.path}", {"kernel": kernel_id}, "stopped"
    )
    return Response(status_code=204)
