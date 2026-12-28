"""Tables made from CSV files: make one, check it, keep it up to date, take it back.

A file table is a folder of CSV files and one readable description in the
project (:mod:`phlo.operations.csv_table`), written by whichever installed
package offers the ``csv-table`` source. Any orchestrator runs it and any table
store holds it. A page can show the exact row that stopped a load because the
API reads the same files by the same rules.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
from collections import Counter
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from phlo.application.discovery import discover_capabilities
from phlo.capabilities import (
    DefinitionsReloader,
    ProjectReadTimes,
    TableRemovalStore,
    list_capabilities,
    resolve_capability,
)
from phlo.logging import get_logger
from phlo.operations.csv_table import (
    MAX_FILE_BYTES,
    CheckIdea,
    CsvColumn,
    CsvContents,
    CsvTable,
    DateFormat,
    Rule,
    SetAside,
    contract_path,
    contract_text,
    files_late,
    folder_path,
    read_contract,
    read_csv_table,
    row_digest,
    suggest_checks,
)
from phlo.operations.csv_upload import parse_csv
from phlo.workflow_authoring import WorkflowAuthoringError, create_workflow_with_provider
from pydantic import AwareDatetime, Field, ValidationError, model_validator

from phlo_api import activity, engine_columns, sample_orders
from phlo_api.api import v1_assets
from phlo_api.api import v1_uploads as uploads
from phlo_api.api.authorization import get_authorization_backend
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    operation_exclusion,
    project_root,
    require_scope,
)
from phlo_api.api.v1 import _target, is_allowed
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    ConflictError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.observatory_api.observatory_workflow_wizard import source_kind_for_flow
from phlo_api.orchestrator_reads import active_read_model, call
from phlo_api.sql_access import hidden_from, reader_of
from phlo_api.v1_contract import Environment, EnvironmentTarget, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 file tables"])

_LOCK = asyncio.Lock()
_SHOWN_PROBLEMS = 20
_NOTICED_WITHIN = 20.0  # seconds
_TABLE = r"^[a-z][a-z0-9_]{0,62}$"
CheckRule = Literal["required", "unique", "minimum", "maximum", "one_of"]
_SWITCHES: tuple[CheckRule, ...] = ("required", "unique")
_LIMITS: tuple[CheckRule, ...] = ("minimum", "maximum", "one_of")


class NewColumn(WireModel):
    source: str = Field(min_length=1, max_length=256)
    name: str = Field(pattern=r"^[a-z_][a-z0-9_]{0,62}$")
    type: Literal["string", "integer", "number", "boolean", "date"]
    dates: DateFormat | None = None
    left_out: bool = False


class NewFileTable(WireModel):
    upload_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    table: str = Field(pattern=_TABLE)
    columns: list[NewColumn] = Field(min_length=1, max_length=100)


class Check(WireModel):
    column: str
    rule: CheckRule
    value: float | list[str] | None = None

    @model_validator(mode="after")
    def _value_fits(self) -> Check:
        wanted: dict[str, type | tuple[type, ...]] = {
            "minimum": (int, float),
            "maximum": (int, float),
            "one_of": list,
        }
        kind = wanted.get(self.rule, type(None))
        if not isinstance(self.value, kind):
            raise ValueError(f"The value does not fit the {self.rule} check.")
        return self


class SuggestedCheck(Check):
    # Whether it is worth turning on without being asked, and what was seen in the rows.
    worth_it: bool
    seen: float | None


class CheckChange(WireModel):
    checks: list[Check] = Field(max_length=500)
    # Answer how it would be without changing anything.
    try_it: bool = False


class ScheduleChange(WireModel):
    schedule: str | None = Field(default=None, max_length=100)


class ExpectationChange(WireModel):
    within_hours: int | None = Field(ge=1, le=24 * 366)


class BadRow(WireModel):
    file: str
    row: int = Field(ge=2)


class RowsAside(WireModel):
    # Every row with something wrong, when none are named.
    rows: list[BadRow] | None = Field(default=None, min_length=1, max_length=1000)


class FileTableColumn(WireModel):
    name: str
    source: str
    type: Literal["string", "integer", "number", "boolean", "date"]
    dates: DateFormat | None
    # What the rows hold now. Unknown to someone who may not read the project's files.
    different: int | None = Field(default=None, ge=0)
    lowest: str | None = None
    highest: str | None = None


class LoadedFile(WireModel):
    name: str
    rows: int
    byte_count: int
    modified_at: AwareDatetime
    new_columns: list[str]


class RowProblem(WireModel):
    file: str
    row: int | None
    column: str | None
    rule: Rule
    message: str
    values: dict[str, str]


class FileTable(WireModel):
    env: Environment
    table: str
    asset_id: str
    folder: str
    owner: str | None
    schedule: str | None
    # A new file is due this often, and whether one is overdue now.
    expect_within_hours: int | None
    files_late: bool
    columns: list[FileTableColumn]
    left_out: list[str]
    files: list[LoadedFile]
    row_count: int = Field(ge=0)
    problem_count: int = Field(ge=0)
    bad_row_count: int = Field(ge=0)
    # Empty for someone who may not read the project's files.
    problems: list[RowProblem]
    set_aside_count: int = Field(ge=0)
    checks: list[Check]
    suggested: list[SuggestedCheck]
    # The files in the project that make the table, and what the description says.
    written: list[str]
    description: str
    is_sample: bool
    # The sample's next file, with the mistake in it, has not been added yet.
    can_practise: bool


class FileTableName(WireModel):
    table: str
    asset_id: str


class FileTables(WireModel):
    env: Environment
    items: list[FileTableName]


class LoadStarted(WireModel):
    # The orchestrator has not seen the table yet; ask again.
    state: Literal["getting_ready", "started"]
    run_id: str | None


class TakenBack(WireModel):
    table: str
    # False when the table store cannot remove tables, or the table had not been made yet.
    table_removed: bool
    files_kept: list[str]


# -- the project's files ---------------------------------------------------------------------


@asynccontextmanager
async def _change(env: str, table: str) -> AsyncGenerator[None]:
    """One change to a table at a time, whichever API process it comes to."""
    async with _LOCK:
        with operation_exclusion("file_table.change", f"{env}:{table}"):
            yield


def _spec(table: str) -> CsvTable:
    try:
        path = project_root() / contract_path(table)
    except ValueError as exc:
        raise NotFoundError("There is no table made from files with that name.") from exc
    if not path.is_file():
        raise NotFoundError("There is no table made from files with that name.")
    try:
        return read_contract(path)
    except (OSError, ValueError) as exc:
        raise ConflictError(f"{contract_path(table)} cannot be read: {_said(exc)}") from exc


def _said(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(str(error["msg"]) for error in exc.errors()[:3])
    return str(exc)


def write_file(path: Path, data: bytes) -> None:
    """Put the whole file there at once: a load may be reading it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # In the same folder, because the API may see each folder as a disk of its own.
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        # The orchestrator may run as someone else than the API.
        Path(name).chmod(0o644)
        Path(name).replace(path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _save(spec: CsvTable) -> None:
    write_file(project_root() / contract_path(spec.table), contract_text(spec).encode())


def _changed(spec: CsvTable, **changes: Any) -> CsvTable:
    try:
        return CsvTable.model_validate({**spec.model_dump(by_alias=True), **changes})
    except ValidationError as exc:
        raise UnprocessableInputError(_said(exc)) from exc


# -- what a page shows -----------------------------------------------------------------------


def _checks(spec: CsvTable) -> list[Check]:
    found = []
    for column in spec.columns:
        for rule in _SWITCHES:
            if getattr(column, rule):
                found.append(Check(column=column.name, rule=rule))
        for rule in _LIMITS:
            if (value := getattr(column, rule)) is not None:
                found.append(Check(column=column.name, rule=rule, value=value))
    return found


def _with_checks(spec: CsvTable, checks: list[Check]) -> CsvTable:
    known = {column.name for column in spec.columns}
    if unknown := sorted({check.column for check in checks} - known):
        raise UnprocessableInputError(f"There is no column called {', '.join(unknown)}.")
    kept = Counter((check.column, check.rule) for check in checks)
    if any(count > 1 for count in kept.values()):
        raise UnprocessableInputError("Give each column at most one check of a kind.")
    columns = []
    for column in spec.columns:
        rules: dict[str, Any] = {
            check.rule: True if check.value is None else check.value
            for check in checks
            if check.column == column.name
        }
        plain = {"name": column.name, "from": column.source, "type": column.type}
        columns.append({**plain, "dates": column.dates, **rules})
    return _changed(spec, columns=columns)


def _suggested(idea: CheckIdea) -> SuggestedCheck:
    # Validated, because a column can also have trouble that is not a check.
    return SuggestedCheck.model_validate(
        {
            "column": idea.column,
            "rule": idea.rule,
            "value": idea.value,
            "worth_it": idea.worth_it,
            "seen": idea.seen,
        }
    )


def _may_read_rows(request: Request, env: Environment) -> bool:
    """Whether someone may see what is in the files: those who may ask questions of the data."""
    if get_authorization_backend() is not None:
        return is_allowed(request, env, "dataset.query", "project")
    try:
        require_scope(request, "project:write")
    except HTTPException:
        return False
    return True


def _column(column: CsvColumn, contents: CsvContents, *, may_read: bool) -> FileTableColumn:
    shown = FileTableColumn(
        name=column.name, source=column.source, type=column.type, dates=column.dates
    )
    values = {row[column.name] for row in contents.rows} - {None}
    if not may_read or not values:
        return shown
    ordered = column.type in {"integer", "number", "date"}
    return shown.model_copy(
        update={
            "different": len(values),
            "lowest": str(min(values)) if ordered else None,
            "highest": str(max(values)) if ordered else None,
        }
    )


def _is_sample(contents: CsvContents) -> bool:
    first = hashlib.sha256(sample_orders.first_file()).hexdigest()
    return any(file.checksum == first for file in contents.files)


def _view(request: Request, env: Environment, spec: CsvTable) -> FileTable:
    try:
        contents = read_csv_table(project_root(), spec)
    except (OSError, ValueError) as exc:
        raise ConflictError(str(exc)) from exc
    kind = source_kind_for_flow("csv-table")
    provider = kind["provider"] if kind else ""
    contract = contract_path(spec.table)
    names = {file.name for file in contents.files}
    may_read = _may_read_rows(request, env) and not hidden_from(reader_of(request), spec.table)
    sample = _is_sample(contents)
    return FileTable(
        env=env,
        table=spec.table,
        asset_id=f"{provider}_{spec.table}",
        folder=spec.folder,
        owner=spec.owner,
        schedule=spec.schedule,
        expect_within_hours=spec.expect_within_hours,
        files_late=files_late(project_root(), spec, datetime.now(UTC)) is not None,
        columns=[_column(column, contents, may_read=may_read) for column in spec.columns],
        left_out=spec.left_out,
        files=[
            LoadedFile(
                name=file.name,
                rows=file.rows,
                byte_count=file.byte_count,
                modified_at=datetime.fromtimestamp(file.modified, UTC),
                new_columns=list(file.new_columns),
            )
            for file in contents.files
        ],
        row_count=len(contents.rows),
        problem_count=contents.problem_count,
        bad_row_count=len(contents.bad_rows),
        problems=[
            RowProblem(
                file=problem.file,
                row=problem.row,
                column=problem.column,
                rule=problem.rule,
                message=problem.message,
                values=dict(problem.values),
            )
            for problem in contents.problems[:_SHOWN_PROBLEMS]
        ]
        if may_read
        else [],
        set_aside_count=contents.set_aside,
        checks=_checks(spec),
        suggested=[_suggested(idea) for idea in suggest_checks(spec, contents.rows)]
        if may_read
        else [],
        written=[str(contract), str(contract.with_suffix(".py"))],
        description=contract_text(spec),
        is_sample=sample,
        can_practise=sample and sample_orders.NEXT_FILE not in names,
    )


# -- the orchestrator and the table store ----------------------------------------------------


async def tables_of_project() -> frozenset[str] | None:
    """The tables that an orchestrator which watches the files knows now. None for another."""
    model = active_read_model()
    if model is None:
        return None
    return frozenset("/".join(asset.key) for asset in await call(model.list_assets()))


async def reload_project(
    location: str,
    *,
    gone: str | None = None,
    written: datetime | None = None,
    before: frozenset[str] | None = None,
) -> bool:
    """Have the orchestrator read the project again, and what is kept here with it.

    An orchestrator that watches the files itself needs a moment. With ``gone`` that
    is waited for, so that the next page does not show the table again. With a file
    ``written`` it is waited for until the files were read after that. Where the
    orchestrator does not tell when it read them, other tables than ``before`` show it.
    False when it took too long.
    """
    model = active_read_model()

    async def noticed() -> bool:
        if gone is not None and gone in (await tables_of_project() or ()):
            return False
        if written is not None and isinstance(model, ProjectReadTimes):
            read_at = await call(model.project_read_at())
            return read_at is not None and read_at >= written
        return before is None or await tables_of_project() != before

    try:
        if model is not None:
            until = monotonic() + _NOTICED_WITHIN
            while not (seen := await noticed()) and monotonic() < until:
                await asyncio.sleep(0.5)
            return seen
        from phlo_api.observatory_api.orchestrator_operations import (
            resolve_orchestrator_operations,
        )

        provider = resolve_orchestrator_operations()
        if isinstance(provider, DefinitionsReloader):
            await provider.reload_definitions(location)
        return True
    finally:
        v1_assets.forget_assets()
        activity.forget_tables()


def _removal_store() -> TableRemovalStore | None:
    if not list_capabilities("table_store"):
        discover_capabilities()
    resolution = resolve_capability("table_store")
    provider = None if resolution is None else resolution.provider
    return provider if isinstance(provider, TableRemovalStore) else None


async def _asset(request: Request, env: Environment, asset_id: str) -> v1_assets.AssetView | None:
    assets = await v1_assets._assets(request, env)
    return next((asset for asset in assets if asset.id == asset_id), None)


async def _shown(request: Request, env: Environment, spec: CsvTable) -> FileTable:
    """The table as its page shows it. Nobody waits for files while it is turned off."""
    view = await asyncio.to_thread(_view, request, env, spec)
    if not view.files_late:
        return view
    try:
        asset = await _asset(request, env, view.asset_id)
    except (BackendUnavailableError, BadGatewayError, NotFoundError):
        logger.warning("turned_off_not_known", table=spec.table, exc_info=True)
        return view
    off = asset is not None and asset.turned_off
    return view.model_copy(update={"files_late": not off})


async def _relation_taken(env: Environment, target: EnvironmentTarget, table: str) -> bool:
    async def listed() -> bool:
        known = await engine_columns.read_columns(env, target)
        return any(relation.split(".")[-1] == table for relation in known)

    taken = False
    try:
        taken = await listed()
        if taken:
            # The list is kept for minutes, and the table may have been dropped since.
            engine_columns.forget()
            taken = await listed()
    # reason: the assets are asked too, so this only finds tables made by hand.
    except Exception:  # noqa: BLE001
        logger.info("relations_not_known", exc_info=True)
    return taken


# -- routes ----------------------------------------------------------------------------------


def _audited(
    auth: dict[str, Any], operation: str, table: str, payload: dict[str, Any], result: Any
) -> None:
    audit_operation(
        operation=operation,
        target=table,
        dry_run=False,
        auth=auth,
        payload=payload,
        result=result,
    )


@router.get("/file-tables", response_model=FileTables)
def v1_file_tables(request: Request, env: Environment = Query()) -> FileTables:
    """The tables made from files."""
    _target(request, env)
    kind = source_kind_for_flow("csv-table")
    provider = kind["provider"] if kind else ""
    folder = (project_root() / contract_path("x")).parent
    names = sorted(path.stem for path in folder.glob("*.yml"))
    return FileTables(
        env=env,
        items=[FileTableName(table=name, asset_id=f"{provider}_{name}") for name in names],
    )


@router.get("/file-tables/{table}", response_model=FileTable)
async def v1_file_table(request: Request, table: str, env: Environment = Query()) -> FileTable:
    """One table made from files, with every row checked against its rules again."""
    _target(request, env)
    return await _shown(request, env, await asyncio.to_thread(_spec, table))


@router.post("/uploads/samples/orders", response_model=uploads.CsvUploadView, status_code=201)
async def v1_sample_orders(request: Request, env: Environment = Query()) -> uploads.CsvUploadView:
    """Keep the made-up orders as if someone had uploaded them."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    enforce_rate_limit(auth["subject"], "csv_upload")
    data = sample_orders.first_file()
    for record in uploads._records():
        mine = record.env == env and record.actor == auth["subject"]
        same = record.checksum == hashlib.sha256(data).hexdigest()
        if mine and same and not (record.archived_at or record.reclaimed_at):
            return uploads._view(record, uploads._verified_bytes(record))
    return await uploads.keep_upload(env, auth, sample_orders.FIRST_FILE, _one(data))


async def _one(data: bytes) -> AsyncIterator[bytes]:
    yield data


@router.post("/file-tables", response_model=FileTable, status_code=201)
async def v1_file_table_create(
    request: Request, payload: NewFileTable, env: Environment = Query()
) -> FileTable:
    """Write a table's description and its first file to the project. Loading comes next."""
    target = _target(request, env)
    auth = uploads._upload_auth(request)
    require_scope(request, "lakehouse:operate")
    enforce_rate_limit(auth["subject"], "create_workflow")
    kind = source_kind_for_flow("csv-table")
    if kind is None:
        raise BackendUnavailableError(
            "No installed package can make a table from a file. Install phlo-dlt, or another "
            "package that offers it."
        )
    record = uploads._record(request, env, payload.upload_id)
    data = uploads._verified_bytes(record)
    header, rows, errors = parse_csv(data)
    if errors or not rows:
        raise UnprocessableInputError(errors[0] if errors else "The file has no rows.")
    if {column.source for column in payload.columns} != set(header):
        raise UnprocessableInputError("Say what to do with every column of the file.")
    try:
        spec = CsvTable(
            table=payload.table,
            folder=f"inbox/{payload.table}",
            owner=auth["subject"],
            columns=[
                CsvColumn(
                    name=column.name, source=column.source, type=column.type, dates=column.dates
                )
                for column in payload.columns
                if not column.left_out
            ],
            left_out=[column.source for column in payload.columns if column.left_out],
        )
    except ValidationError as exc:
        raise UnprocessableInputError(_said(exc)) from exc
    async with _change(env, spec.table):
        asset_id = f"{kind['provider']}_{spec.table}"
        taken = f"There is already a table called {spec.table}. Choose another name."
        if (
            (project_root() / contract_path(spec.table)).exists()
            or await _asset(request, env, asset_id) is not None
            or await _relation_taken(env, target, spec.table)
        ):
            raise ConflictError(taken)
        folder = folder_path(project_root(), spec)
        if folder.is_dir() and any(folder.glob("*.csv")):
            raise ConflictError(
                f"{spec.folder} already has files in it. Move them, or choose another name."
            )
        first = folder / record.filename
        await asyncio.to_thread(write_file, first, data)
        try:
            contents = await asyncio.to_thread(read_csv_table, project_root(), spec)
            if contents.problem_count:
                raise UnprocessableInputError(contents.problems[0].message)
            await asyncio.to_thread(
                create_workflow_with_provider,
                project_root=project_root(),
                workflow_type="ingestion",
                domain="files",
                table=spec.table,
                unique_key="",
                cron="",
                provider=kind["provider"],
                contribution_id=kind["id"],
                values={"csv_table": spec.model_dump(by_alias=True, mode="json")},
            )
            await reload_project(target.dagster_location)
        except BaseException as exc:
            # Nothing half made is left in the project.
            first.unlink(missing_ok=True)
            _forget(spec.table)
            if isinstance(exc, FileExistsError):
                raise ConflictError(taken) from exc
            if isinstance(exc, WorkflowAuthoringError):
                raise UnprocessableInputError(str(exc)) from exc
            raise
    view = await _shown(request, env, spec)
    _audited(
        auth,
        "file_table.create",
        spec.table,
        {"upload_id": record.upload_id, "checksum": record.checksum},
        {"written": view.written, "folder": spec.folder},
    )
    return view


def _forget(table: str) -> None:
    contract = project_root() / contract_path(table)
    # The module goes first: without it nobody reads the description.
    contract.with_suffix(".py").unlink(missing_ok=True)
    contract.unlink(missing_ok=True)


@router.post("/file-tables/{table}/load", response_model=LoadStarted)
async def v1_file_table_load(
    request: Request, table: str, env: Environment = Query()
) -> LoadStarted:
    """Read the folder again and load the table, once the orchestrator knows about it."""
    _target(request, env)
    spec = _spec(table)
    kind = source_kind_for_flow("csv-table")
    asset_id = f"{kind['provider'] if kind else ''}_{spec.table}"
    asset = await _asset(request, env, asset_id)
    if asset is None:
        return LoadStarted(state="getting_ready", run_id=None)
    _, _, jobs = await v1_assets._action_context(request, env, asset_id)
    if not jobs:
        return LoadStarted(state="getting_ready", run_id=None)
    answer = await v1_assets.v1_asset_materialize(
        request,
        asset_id,
        v1_assets.MaterializeAssetAction(
            job_name=jobs[0], dry_run=False, idempotency_key=f"file-table-{uuid4().hex}"
        ),
        env,
    )
    # The list may be from before there was this table.
    activity.forget_tables()
    run_id = answer.result.get("run_id")
    if not isinstance(run_id, str):
        raise BackendUnavailableError(
            str(answer.result.get("message") or "The orchestrator did not start the load.")
        )
    return LoadStarted(state="started", run_id=run_id)


@router.put("/file-tables/{table}/checks", response_model=FileTable)
async def v1_file_table_checks(
    request: Request, table: str, payload: CheckChange, env: Environment = Query()
) -> FileTable:
    """Say what must always be true. It counts from the next load."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    if payload.try_it:
        tried = _with_checks(_spec(table), payload.checks)
        return await _shown(request, env, tried)
    async with _change(env, table):
        spec = _with_checks(_spec(table), payload.checks)
        view = await _shown(request, env, spec)
        _save(spec)
    checks = [check.model_dump() for check in payload.checks]
    _audited(auth, "file_table.checks", table, {"checks": checks}, {"saved": True})
    return view


@router.put("/file-tables/{table}/schedule", response_model=FileTable)
async def v1_file_table_schedule(
    request: Request, table: str, payload: ScheduleChange, env: Environment = Query()
) -> FileTable:
    """Say when phlo looks in the folder for new files, or that it should not."""
    target = _target(request, env)
    auth = uploads._upload_auth(request)
    if payload.schedule is not None:
        _require_cron(payload.schedule)
    async with _change(env, table):
        before = _spec(table)
        spec = _changed(before, schedule=payload.schedule)
        _save(spec)
        try:
            await reload_project(target.dagster_location)
        except BaseException:
            _save(before)
            raise
    _audited(auth, "file_table.schedule", table, payload.model_dump(), {"saved": True})
    return await _shown(request, env, spec)


@router.put("/file-tables/{table}/expectation", response_model=FileTable)
async def v1_file_table_expectation(
    request: Request, table: str, payload: ExpectationChange, env: Environment = Query()
) -> FileTable:
    """Say how often a new file is due. When none arrives in that time, alerts say so."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    async with _change(env, table):
        spec = _changed(_spec(table), expect_within_hours=payload.within_hours)
        _save(spec)
    _audited(auth, "file_table.expectation", table, payload.model_dump(), {"saved": True})
    return await _shown(request, env, spec)


def _require_cron(value: str) -> None:
    from croniter import croniter

    if len(value.split()) != 5 or not croniter.is_valid(value):
        raise UnprocessableInputError(f"{value!r} is not a time phlo understands.")


@router.post("/file-tables/{table}/files", response_model=FileTable, status_code=201)
async def v1_file_table_file(
    request: Request, table: str, env: Environment = Query(), replace: bool = Query(default=False)
) -> FileTable:
    """Put a file in the table's folder. It is read on the next load."""
    _target(request, env, allowed_query=frozenset({"env", "replace"}))
    auth = uploads._upload_auth(request)
    enforce_rate_limit(auth["subject"], "csv_upload")
    spec = _spec(table)
    name = uploads.upload_filename(request)
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(413, "The file is bigger than 10 MB.")
    return await _add_file(request, auth, env, spec, name, data, replace=replace)


async def _add_file(
    request: Request,
    auth: dict[str, Any],
    env: Environment,
    spec: CsvTable,
    name: str,
    data: bytes,
    *,
    replace: bool,
) -> FileTable:
    header, _, errors = parse_csv(data)
    missing = [column.source for column in spec.columns if column.source not in header]
    if errors or missing:
        raise UnprocessableInputError(
            errors[0] if errors else f"The file has no column called {', '.join(missing)}."
        )
    async with _change(env, spec.table):
        path = folder_path(project_root(), spec) / name
        if path.exists() and not replace:
            raise ConflictError(f"{spec.folder} already has a file called {name}.")
        await asyncio.to_thread(write_file, path, data)
    _audited(
        auth,
        "file_table.add_file",
        spec.table,
        {"file": name, "checksum": hashlib.sha256(data).hexdigest(), "replace": replace},
        {"saved": True},
    )
    return await _shown(request, env, spec)


@router.post("/file-tables/{table}/practice", response_model=FileTable, status_code=201)
async def v1_file_table_practice(
    request: Request, table: str, env: Environment = Query()
) -> FileTable:
    """Add the sample's next file, which has one order without a country."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    async with _change(env, table):
        spec = _spec(table)
        view = await _shown(request, env, spec)
        if not view.can_practise:
            raise ConflictError(
                "Only a table made from the sample orders has a file to practise on."
            )
        # Without this check the mistake would load without a word.
        if not any(check.rule == "required" and check.column == "country" for check in view.checks):
            spec = _with_checks(spec, [*view.checks, Check(column="country", rule="required")])
            _save(spec)
    return await _add_file(
        request, auth, env, spec, sample_orders.NEXT_FILE, sample_orders.next_file(), replace=False
    )


@router.post("/file-tables/{table}/set-aside", response_model=FileTable)
async def v1_file_table_set_aside(
    request: Request, table: str, payload: RowsAside, env: Environment = Query()
) -> FileTable:
    """Leave these rows out until their file is corrected, so the others can load."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    async with _change(env, table):
        spec = await asyncio.to_thread(_with_aside, _spec(table), payload.rows)
        _save(spec)
    _audited(auth, "file_table.set_aside", table, payload.model_dump(), {"saved": True})
    return await _shown(request, env, spec)


def _with_aside(spec: CsvTable, given: list[BadRow] | None) -> CsvTable:
    folder = folder_path(project_root(), spec)
    aside = {(item.file, item.row): item for item in spec.set_aside}
    rows = given or [
        BadRow(file=file, row=row)
        for file, row in sorted(read_csv_table(project_root(), spec).bad_rows)
    ]
    for name in {item.file for item in rows}:
        if name != Path(name).name or not (folder / name).is_file():
            raise UnprocessableInputError(f"There is no file called {name}.")
        _, records, errors = parse_csv((folder / name).read_bytes())
        for row in (item.row for item in rows if item.file == name):
            if errors or row - 2 >= len(records):
                raise UnprocessableInputError(f"{name} has no row {row}.")
            aside[(name, row)] = SetAside(file=name, row=row, digest=row_digest(records[row - 2]))
    return _changed(spec, set_aside=[item.model_dump() for item in aside.values()])


@router.delete("/file-tables/{table}", response_model=TakenBack)
async def v1_file_table_undo(request: Request, table: str, env: Environment = Query()) -> TakenBack:
    """Take the table back: it goes, with what phlo wrote to the project. The files are kept."""
    target = _target(request, env)
    require_scope(request, "lakehouse:operate")
    auth = uploads._upload_auth(request)
    spec = _spec(table)
    kind = source_kind_for_flow("csv-table")
    asset_id = f"{kind['provider'] if kind else ''}_{spec.table}"
    async with _change(env, table):
        assets = await v1_assets._assets(request, env)
        asset = next((item for item in assets if item.id == asset_id), None)
        if used := sorted(_built_from(assets, asset_id)):
            raise ConflictError(
                f"{', '.join(used[:3])} {'is' if len(used) == 1 else 'are'} built from {table}. "
                "Take that away first."
            )
        relation = None if asset is None else asset.relation
        removed = False
        store = _removal_store()
        if relation is not None and store is not None:
            removed = await asyncio.to_thread(
                store.drop_table,
                table_name=".".join(relation.split(".")[-2:]),
                override_ref=target.nessie_ref,
            )
        kept = await asyncio.to_thread(_keep_files, spec)
        _forget(table)
        await reload_project(target.dagster_location, gone=asset_id)
    engine_columns.forget()
    result = TakenBack(table=table, table_removed=removed, files_kept=kept)
    _audited(auth, "file_table.undo", table, {}, result.model_dump())
    return result


def _keep_files(spec: CsvTable) -> list[str]:
    """Move the files out of the way, so the name can be used again."""
    folder = folder_path(project_root(), spec)
    if not folder.is_dir():
        return []
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    kept = project_root() / "inbox" / "taken-back" / f"{spec.table}-{stamp}"
    kept.parent.mkdir(parents=True, exist_ok=True)
    folder.rename(kept)
    return [str(path.relative_to(project_root())) for path in sorted(kept.iterdir())]


def _built_from(assets: list[v1_assets.AssetView], asset_id: str) -> list[str]:
    parents = ((item.id, item.dependencies) for item in assets)
    return [name for name, built_from in parents if asset_id.split("/") in built_from]
