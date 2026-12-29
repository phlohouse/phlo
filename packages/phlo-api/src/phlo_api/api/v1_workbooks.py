"""Excel workbooks that share a layout: mark where the values are, and keep them loaded.

A layout is a file of the project that an installed ``workbook_reader`` understands.
Its workbooks are a folder, which one written workflow loads into the layout's tables.
Everything here shows or changes what is in the project's files, so it is for people
who may change the project.
"""

from __future__ import annotations

import asyncio
import base64
import mimetypes
import re
import shutil
from collections.abc import AsyncGenerator, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from phlo.application.discovery import discover_capabilities
from phlo.capabilities import list_capabilities, resolve_capability
from phlo.capabilities.workbook_readers import (
    NoLayoutFits,
    WorkbookInvalid,
    WorkbookLayout,
    WorkbookReader,
    WorkbookReading,
    WorkbookTable,
)
from phlo.logging import get_logger
from phlo.workflow_authoring import WorkflowAuthoringError, create_workflow_with_provider
from pydantic import AwareDatetime, Base64Bytes, Field

from phlo_api import activity, engine_columns
from phlo_api.api import v1_assets
from phlo_api.api import v1_file_tables as tables
from phlo_api.api import v1_uploads as uploads
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    operation_exclusion,
    project_root,
    require_scope,
)
from phlo_api.api.v1 import _target
from phlo_api.errors import (
    BackendUnavailableError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.observatory_api.observatory_workflow_wizard import source_kind_for_flow
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, may_http_operation
from phlo_api.sql_access import hidden_from, reader_of
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 workbooks"])

MAX_WORKBOOK_BYTES = 10 * 1024 * 1024
_SHOWN_ROWS = 100
_NAME = r"^[a-z][a-z0-9_]{0,40}$"
_FILE = re.compile(r"^(?!\.|~\$)[^/\\\x00\r\n]{1,250}\.xls[xm]$", re.IGNORECASE)
_LOCK = asyncio.Lock()
# Reading and drawing a workbook takes a whole processor.
_LOOKS = asyncio.Semaphore(2)

Name = Annotated[str, Field(pattern=_NAME)]
LayoutText = Annotated[str, Field(min_length=1, max_length=500_000)]


class SentWorkbook(WireModel):
    filename: str = Field(max_length=255)
    # It arrives as text, which a strict field would turn down.
    content: Base64Bytes = Field(max_length=MAX_WORKBOOK_BYTES * 4 // 3 + 8, strict=False)


class WorkbookToLookAt(SentWorkbook):
    # Without one, whichever layout of the project fits.
    layout: Name | None = None
    # A layout that is being written, in place of what its file says.
    text: LayoutText | None = None
    pictures: bool = True


class NewLayout(WireModel):
    text: LayoutText
    workbook: SentWorkbook


class LayoutChange(WireModel):
    text: LayoutText


class LeaveOut(WireModel):
    """The workbooks to load without. Each is named, so that none is left out unseen."""

    files: list[Annotated[str, Field(max_length=255)]] = Field(min_length=1, max_length=10_000)


class ProblemView(WireModel):
    field: str
    ref: str | None
    message: str


class RangeView(WireModel):
    label: str
    ref: str
    problem: str | None
    left: int
    top: int
    right: int
    bottom: int


class SheetView(WireModel):
    name: str
    # A PNG as a data address, to show at this width and height.
    picture: str
    width: int
    height: int
    cut: bool
    ranges: list[RangeView]


class ColumnView(WireModel):
    name: str
    type: str
    # What the layout calls the value or table that fills it, and the column of that table.
    mark: str | None = None
    part: str | None = None


class RowsView(WireModel):
    table: str
    columns: list[ColumnView]
    rows: list[list[str | int | float | bool | None]]
    row_count: int = Field(ge=0)


class WorkbookLook(WireModel):
    """What a workbook gives, or why no layout of the project can read it."""

    filename: str
    layout: str | None
    version: str | None
    # Why no layout fits.
    reason: str | None = None
    problems: list[ProblemView] = Field(default_factory=list)
    tables: list[RowsView] = Field(default_factory=list)
    sheets: list[SheetView] = Field(default_factory=list)


class WorkbookFile(WireModel):
    name: str
    byte_count: int
    modified_at: AwareDatetime
    problems: list[ProblemView]
    # Someone chose to load without it until it is corrected.
    left_out: bool


class TableName(WireModel):
    table: str
    asset_id: str


class LayoutName(WireModel):
    name: str
    description: str
    problem: str | None
    # Whether phlo's own folder and workflow load it, or a workflow that someone wrote.
    loaded: bool
    workbook_count: int = Field(ge=0)


class Layouts(WireModel):
    env: Environment
    items: list[LayoutName]


class Layout(LayoutName):
    env: Environment
    text: str
    folder: str
    files: list[WorkbookFile]
    tables: list[TableName]
    # The files in the project that make the tables.
    written: list[str]


class LayoutTakenBack(WireModel):
    name: str
    tables_removed: list[str]
    files_kept: list[str]


# -- the project's files ---------------------------------------------------------------------


def _reader() -> WorkbookReader:
    if not list_capabilities("workbook_reader"):
        discover_capabilities()
    resolution = resolve_capability("workbook_reader")
    if resolution is None:
        raise BackendUnavailableError(
            "No installed package can read workbooks. Add phlo-stencil: "
            "`phlo services add stencil`."
        )
    return resolution.provider


def _found(name: str) -> WorkbookLayout:
    found = next(
        (layout for layout in _reader().layouts(project_root()) if layout.name == name), None
    )
    if found is None:
        raise NotFoundError("There is no layout with that name.")
    return found


def _text(layout: WorkbookLayout) -> str:
    """Return what a layout says, once its file can be read."""
    try:
        return layout.path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UnprocessableInputError(f"{layout.path.name} cannot be read: {exc}") from exc


def _folder(name: str) -> Path:
    return project_root() / "inbox" / name


def _module(name: str) -> Path:
    return project_root() / "workflows" / "ingestion" / "workbooks" / f"{name}.py"


def _source_asset(name: str) -> str:
    return f"files_{name}_workbooks"


def _left_out_folder(name: str) -> Path:
    # Beside the folder: a source also reads the folders within its own.
    return project_root() / "inbox" / "left-out" / name


def _left_out(name: str) -> list[Path]:
    """The workbooks that are waiting to be corrected, unless a newer one took their place."""
    there = {path.name for path in _workbooks(name)}
    return [path for path in _workbooks_in(_left_out_folder(name)) if path.name not in there]


def _workbooks(name: str) -> list[Path]:
    return _workbooks_in(_folder(name))


def _workbooks_in(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.is_file() and _FILE.match(path.name))


def _filename(name: str) -> str:
    if not _FILE.match(name):
        raise UnprocessableInputError("Choose an .xlsx or .xlsm workbook.")
    return name


def _stored(name: str, filename: str) -> Path:
    _filename(filename)
    for folder in (_folder(name), _left_out_folder(name)):
        if (folder / filename).is_file():
            return folder / filename
    raise NotFoundError(f"There is no workbook called {filename} here.")


def _sent(workbook: SentWorkbook) -> bytes:
    _filename(workbook.filename)
    if len(workbook.content) > MAX_WORKBOOK_BYTES:
        raise UnprocessableInputError("The workbook is bigger than 10 MB.")
    return workbook.content


@asynccontextmanager
async def _change(env: str, name: str) -> AsyncGenerator[None]:
    """One change to a layout at a time, whichever API process it comes to."""
    async with _LOCK:
        with operation_exclusion("workbooks.change", f"{env}:{name}"):
            # A workbook copied into the folder took the place of the one of its name that was
            # left out, which must not come back when the newer one goes.
            waiting = {path.name for path in _left_out(name)}
            replaced = _workbooks_in(_left_out_folder(name))
            _keep([path for path in replaced if path.name not in waiting], name)
            yield


async def _answered[T](work: Callable[[], T]) -> T:
    """Read workbooks beside the other requests, and say what is wrong with them as an answer."""
    async with _LOOKS:
        try:
            return await asyncio.to_thread(work)
        except WorkbookInvalid as exc:
            raise UnprocessableInputError(str(exc)) from exc


# -- what a page shows -----------------------------------------------------------------------


def _cell(value: Any) -> str | int | float | bool | None:
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _columns(table: WorkbookTable) -> list[ColumnView]:
    marks = table.marks or [None] * len(table.columns)
    return [
        ColumnView(name=name, type=kind, mark=mark and mark[0], part=mark and mark[1])
        for (name, kind), mark in zip(table.columns, marks, strict=True)
    ]


def _problems(reading: WorkbookReading) -> list[ProblemView]:
    return [
        ProblemView(field=problem.field, ref=problem.ref, message=problem.message)
        for problem in reading.problems
    ]


def _look(
    filename: str,
    data: bytes,
    *,
    layout: str | None = None,
    text: str | None = None,
    draw: bool = True,
) -> WorkbookLook:
    try:
        reading = _reader().read(data, root=project_root(), layout=layout, text=text, draw=draw)
    except NoLayoutFits as exc:
        return WorkbookLook(filename=filename, layout=None, version=None, reason=str(exc))
    return WorkbookLook(
        filename=filename,
        layout=reading.layout,
        version=reading.version,
        problems=_problems(reading),
        tables=[
            RowsView(
                table=table.name,
                columns=_columns(table),
                rows=[[_cell(value) for value in row] for row in table.rows[:_SHOWN_ROWS]],
                row_count=len(table.rows),
            )
            for table in reading.tables
        ],
        sheets=[
            SheetView(
                name=sheet.name,
                picture=f"data:image/png;base64,{base64.b64encode(sheet.png).decode()}",
                width=sheet.width,
                height=sheet.height,
                cut=sheet.cut,
                ranges=[
                    RangeView(
                        label=drawn.label,
                        ref=drawn.ref,
                        problem=drawn.problem,
                        left=drawn.left,
                        top=drawn.top,
                        right=drawn.right,
                        bottom=drawn.bottom,
                    )
                    for drawn in sheet.ranges
                ],
            )
            for sheet in reading.sheets
        ],
    )


def _wrong(path: Path, layout: str, text: str) -> list[ProblemView]:
    """Everything that keeps a workbook from being loaded."""
    try:
        return _problems(
            _reader().read(path.read_bytes(), root=project_root(), layout=layout, text=text)
        )
    except WorkbookInvalid as exc:
        return [ProblemView(field="", ref=None, message=str(exc))]


def _file(path: Path, layout: str, text: str, *, said: bool, left_out: bool) -> WorkbookFile:
    """One workbook. What is wrong with it can quote it, so without ``said`` that is hidden."""
    details = path.stat()
    problems = _wrong(path, layout, text)
    if not said:
        problems = [
            problem.model_copy(update={"message": "does not fit the form"}) for problem in problems
        ]
    return WorkbookFile(
        name=path.name,
        byte_count=details.st_size,
        modified_at=datetime.fromtimestamp(details.st_mtime, UTC),
        problems=problems,
        left_out=left_out,
    )


def _summary(layout: WorkbookLayout) -> LayoutName:
    return LayoutName(
        name=layout.name,
        description=layout.description,
        problem=layout.problem,
        loaded=_module(layout.name).is_file(),
        workbook_count=len(_workbooks(layout.name)),
    )


def _view(request: Request, env: Environment, name: str, *, opens: bool = True) -> Layout:
    """A layout as its page shows it. ``opens`` is whether the caller may open its workbooks."""
    layout = _found(name)
    usable = layout.problem is None
    text = _text(layout)
    said = opens and _sees_rows(request, name)
    root = project_root()
    module = _module(name)
    return Layout(
        **_summary(layout).model_dump(),
        env=env,
        text=text,
        folder=str(_folder(name).relative_to(root)),
        files=[
            _file(path, name, text, said=said, left_out=left_out)
            for left_out, paths in ((False, _workbooks(name)), (True, _left_out(name)))
            for path in paths
        ]
        if usable
        else [],
        tables=[
            TableName(table=table, asset_id=f"files_{table}")
            for table in (_reader().tables(name, text) if usable else [])
        ],
        written=[str(path.relative_to(root)) for path in (layout.path, module) if path.is_file()],
    )


def _may_see_rows(request: Request, name: str) -> None:
    """Refuse what is in a workbook to someone from whom one of its tables hides something."""
    layout = _found(name)
    if layout.problem is not None:
        return
    reader = reader_of(request)
    for table in _reader().tables(name, _text(layout)):
        if hidden_from(reader, table):
            raise ForbiddenError(f"Some of {table} is hidden from you, so its workbooks are too.")


def _sees_rows(request: Request, name: str) -> bool:
    """Whether nothing that the workbooks of a layout hold is hidden from the caller."""
    try:
        uploads._upload_auth(request)
        _may_see_rows(request, name)
    except (HTTPException, ForbiddenError):
        return False
    return True


def _audited(
    auth: dict[str, Any], operation: str, name: str, payload: dict[str, Any], result: Any
) -> None:
    audit_operation(
        operation=operation, target=name, dry_run=False, auth=auth, payload=payload, result=result
    )


# -- routes ----------------------------------------------------------------------------------


@router.get("/workbook-editor/{path:path}", response_class=Response)
def v1_workbook_editor(path: str) -> Response:
    """A file of the page that marks the values on a workbook."""
    folder = _reader().editor.resolve()
    asked = (folder / path).resolve()
    if not asked.is_relative_to(folder) or not asked.is_file():
        raise NotFoundError("There is no such file.")
    kind = mimetypes.guess_type(asked.name)[0] or "application/octet-stream"
    # The names of its scripts change with what is in them.
    keep = "no-cache" if asked.suffix == ".html" else "private, max-age=86400"
    return Response(asked.read_bytes(), media_type=kind, headers={"Cache-Control": keep})


@router.get("/workbooks", response_model=Layouts)
def v1_workbook_layouts(request: Request, env: Environment = Query()) -> Layouts:
    """The layouts that the project knows."""
    _target(request, env)
    layouts = _reader().layouts(project_root())
    return Layouts(env=env, items=[_summary(layout) for layout in layouts])


@router.post("/workbooks/look", response_model=WorkbookLook)
async def v1_workbook_look(
    request: Request, payload: WorkbookToLookAt, env: Environment = Query()
) -> WorkbookLook:
    """Read a workbook and draw it. Nothing is kept."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    enforce_rate_limit(auth["subject"], "workbook_look")
    if payload.text is not None and payload.layout is None:
        raise UnprocessableInputError("Name the layout that is being written.")
    data = _sent(payload)
    return await _answered(
        lambda: _look(
            payload.filename,
            data,
            layout=payload.layout,
            text=payload.text,
            draw=payload.pictures,
        )
    )


@router.get("/workbooks/{name}", response_model=Layout)
async def v1_workbook_layout(request: Request, name: str, env: Environment = Query()) -> Layout:
    """One layout, with its workbooks and what is wrong with each."""
    _target(request, env)
    opens = await may_http_operation(request, HTTP_ROUTE_MANIFEST["v1_workbook_file"], {})
    return await _answered(lambda: _view(request, env, name, opens=opens))


@router.post("/workbooks/{name}", response_model=Layout, status_code=201)
async def v1_workbook_layout_create(
    request: Request, name: Name, payload: NewLayout, env: Environment = Query()
) -> Layout:
    """Keep a new layout and its first workbook, and write the workflow that loads them."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    require_scope(request, "lakehouse:operate")
    enforce_rate_limit(auth["subject"], "create_workflow")
    data = _sent(payload.workbook)
    layout = _reader().layout_path(project_root(), name)
    async with _change(env, name):
        if layout.exists():
            raise ConflictError(f"There is already a layout called {name}. Choose another name.")
        await _require_fit(name, data, payload.text)
        await asyncio.to_thread(tables.write_file, layout, payload.text.encode())
        try:
            await _start_loading(request, env, name, payload.workbook.filename, data)
        except BaseException:
            layout.unlink(missing_ok=True)
            raise
    view = await _answered(lambda: _view(request, env, name))
    _audited(
        auth,
        "workbooks.create",
        name,
        {"file": payload.workbook.filename},
        {"written": view.written},
    )
    return view


async def _require_fit(name: str, data: bytes, text: str | None = None) -> None:
    """Refuse a workbook that would stop the tables from loading."""

    def read() -> list[ProblemView]:
        return _problems(_reader().read(data, root=project_root(), layout=name, text=text))

    if problems := await _answered(read):
        said = "; ".join(
            f"{problem.field} ({problem.ref}): {problem.message}" for problem in problems[:5]
        )
        raise UnprocessableInputError(f"The workbook does not fit yet: {said}")


async def _require_free(
    request: Request, env: Environment, name: str, filled: list[str], new: Iterable[str]
) -> None:
    """Refuse a table that something else fills, since a load replaces all that it holds.

    ``new`` are the tables that this layout did not fill before.
    """
    target = _target(request, env)
    source = [_source_asset(name)]
    assets = {asset.id: asset for asset in await v1_assets._assets(request, env)}
    taken = await tables._relations_taken(env, target, new)
    for table in filled:
        there = assets.get(f"files_{table}")
        if table in taken or (there is not None and source not in there.dependencies):
            raise ConflictError(f"There is already a table called {table}. Choose another name.")


async def _start_loading(
    request: Request, env: Environment, name: str, filename: str, data: bytes
) -> None:
    """Put the first workbook in a folder of its own, with the workflow that loads the folder."""
    target = _target(request, env)
    kind = source_kind_for_flow("workbooks")
    if kind is None:
        raise BackendUnavailableError("No installed package can load a folder of workbooks.")
    filled = _reader().tables(name, _text(_found(name)))
    await _require_free(request, env, name, filled, filled)
    first = _folder(name) / _filename(filename)
    if first.exists():
        raise ConflictError(f"inbox/{name} already has a workbook called {filename}.")
    await asyncio.to_thread(tables.write_file, first, data)
    before = await tables.tables_of_project()
    try:
        await asyncio.to_thread(
            create_workflow_with_provider,
            project_root=project_root(),
            workflow_type="ingestion",
            domain="workbooks",
            table=name,
            unique_key="",
            cron="",
            provider=kind["provider"],
            contribution_id=kind["id"],
            values={"folder": f"inbox/{name}"},
        )
        await tables.reload_project(target.dagster_location, before=before)
    except BaseException as exc:
        # Nothing half made is left in the project.
        first.unlink(missing_ok=True)
        if isinstance(exc, FileExistsError):
            raise ConflictError(f"{_module(name).name} is there already.") from exc
        _module(name).unlink(missing_ok=True)
        if isinstance(exc, WorkflowAuthoringError):
            raise UnprocessableInputError(str(exc)) from exc
        raise


@router.put("/workbooks/{name}", response_model=Layout)
async def v1_workbook_layout_save(
    request: Request, name: Name, payload: LayoutChange, env: Environment = Query()
) -> Layout:
    """Change where the values are. The workbooks are all read again on the next load."""
    target = _target(request, env)
    auth = uploads._upload_auth(request)
    async with _change(env, name):
        path = _found(name).path
        before = path.read_bytes()
        known = await tables.tables_of_project()
        filled = await _answered(lambda: _reader().tables(name, payload.text))
        try:
            had = _reader().tables(name, before.decode())
        except (UnicodeDecodeError, WorkbookInvalid):
            # Somebody broke the file by hand. Which tables it filled is not known, and it
            # has to stay possible to repair it here.
            had = filled
        await _require_free(request, env, name, filled, set(filled) - set(had))
        await asyncio.to_thread(tables.write_file, path, payload.text.encode())
        try:
            new = known is not None and not {f"files_{table}" for table in filled} <= known
            await tables.reload_project(target.dagster_location, before=known if new else None)
        except BaseException:
            tables.write_file(path, before)
            raise
        await _answered(lambda: _take_in_again(name, payload.text))
    _audited(auth, "workbooks.save", name, {}, {"tables": filled})
    return await _answered(lambda: _view(request, env, name))


@router.post("/workbooks/{name}/files", response_model=Layout, status_code=201)
async def v1_workbook_add(
    request: Request,
    name: Name,
    payload: SentWorkbook,
    env: Environment = Query(),
    replace: bool = Query(default=False),
) -> Layout:
    """Put a workbook in the layout's folder. It is read on the next load."""
    _target(request, env, allowed_query=frozenset({"env", "replace"}))
    auth = uploads._upload_auth(request)
    enforce_rate_limit(auth["subject"], "csv_upload")
    data = _sent(payload)
    async with _change(env, name):
        await _require_fit(name, data, _text(_found(name)))
        if not _module(name).is_file():
            # It writes the workflow, as making a new layout does.
            require_scope(request, "lakehouse:operate")
            await _start_loading(request, env, name, payload.filename, data)
        else:
            path = _folder(name) / payload.filename
            if path.exists() and not replace:
                raise ConflictError(
                    f"inbox/{name} already has a workbook called {payload.filename}."
                )
            await asyncio.to_thread(tables.write_file, path, data)
        # The one that was waiting to be corrected is kept, but no longer waits.
        before = _left_out_folder(name) / payload.filename
        await asyncio.to_thread(_keep, [before] if before.is_file() else [], name)
    _audited(auth, "workbooks.add_file", name, {"file": payload.filename}, {"saved": True})
    return await _answered(lambda: _view(request, env, name))


@router.get("/workbooks/{name}/files/{filename}", response_model=WorkbookLook)
async def v1_workbook_file(
    request: Request, name: Name, filename: str, env: Environment = Query()
) -> WorkbookLook:
    """A workbook of the folder, drawn, with its rows or with what is wrong with it."""
    _target(request, env)
    uploads._upload_auth(request)
    _may_see_rows(request, name)
    path = _stored(name, filename)
    return await _answered(lambda: _look(filename, path.read_bytes(), layout=name))


@router.get("/workbooks/{name}/files/{filename}/content", response_class=Response)
def v1_workbook_content(
    request: Request, name: Name, filename: str, env: Environment = Query()
) -> Response:
    """The workbook itself, as it is in the folder."""
    _target(request, env)
    uploads._upload_auth(request)
    _may_see_rows(request, name)
    return Response(
        _stored(name, filename).read_bytes(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/workbooks/{name}/files/{filename}/set-aside", response_model=Layout)
async def v1_workbook_set_aside(
    request: Request, name: Name, filename: str, env: Environment = Query()
) -> Layout:
    """Move a workbook out of the folder. Its rows go with the next load; the file is kept."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    async with _change(env, name):
        kept = _keep([_stored(name, filename)], name)
    _audited(auth, "workbooks.set_aside", name, {"file": filename}, {"kept": kept})
    return await _answered(lambda: _view(request, env, name))


@router.post("/workbooks/{name}/leave-out", response_model=Layout)
async def v1_workbooks_leave_out(
    request: Request, name: Name, payload: LeaveOut, env: Environment = Query()
) -> Layout:
    """Load without these workbooks until they are corrected. They stay on the layout's page."""
    _target(request, env)
    auth = uploads._upload_auth(request)
    files = sorted(set(payload.files))
    async with _change(env, name):
        text = _text(_found(name))
        there = {path.name: path for path in _workbooks(name)}
        if missing := [file for file in files if file not in there]:
            raise NotFoundError(f"There is no workbook called {missing[0]} here.")
        if len(files) == len(there):
            raise UnprocessableInputError("That would leave no workbook to load.")

        def move() -> None:
            if fits := [file for file in files if not _wrong(there[file], name, text)]:
                raise WorkbookInvalid(f"{fits[0]} fits now, so there is no need to leave it out.")
            _move([there[file] for file in files], _left_out_folder(name))

        await _answered(move)
    _audited(auth, "workbooks.leave_out", name, {"files": files}, {"left_out": files})
    return await _answered(lambda: _view(request, env, name))


def _move(files: Iterable[Path], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for file in files:
        # In a container each folder of the project is a mount of its own, which rename refuses.
        shutil.move(file, folder / file.name)


def _take_in_again(name: str, text: str) -> None:
    """Load the workbooks that were left out and that fit a changed layout."""
    _move([path for path in _left_out(name) if not _wrong(path, name, text)], _folder(name))


def _keep(files: list[Path], name: str) -> list[str]:
    """Move files out of the way, beside those of tables that were taken back."""
    if not files:
        return []
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    beside = project_root() / "inbox" / "taken-back"
    folder = beside / f"{name}-{stamp}"
    # Two files of one name can be kept within a second.
    more = 1
    while folder.exists():
        more += 1
        folder = beside / f"{name}-{stamp}-{more}"
    _move(files, folder)
    return [str((folder / file.name).relative_to(project_root())) for file in files]


@router.post("/workbooks/{name}/load", response_model=tables.LoadStarted)
async def v1_workbook_load(
    request: Request, name: Name, env: Environment = Query()
) -> tables.LoadStarted:
    """Load the folder now, with what is built from it, once the orchestrator knows about it."""
    _target(request, env)
    asset = _source_asset(name)
    try:
        _, _, jobs = await v1_assets._action_context(request, env, asset)
    except NotFoundError:
        jobs = []
    if not jobs:
        return tables.LoadStarted(state="getting_ready", run_id=None)
    asked = v1_assets.MaterializeAssetAction(
        job_name=jobs[0],
        mode="latest",
        rebuild_downstream=True,
        dry_run=False,
        confirmed=True,
        idempotency_key=f"workbooks-{uuid4().hex}",
    )
    plan = await v1_assets._materialization_plan(request, env, asset, asked)
    asked = asked.model_copy(update={"plan_hash": v1_assets._plan_hash(plan)})
    answer = await v1_assets.v1_asset_materialize(request, asset, asked, env)
    activity.forget_tables()
    run_ids = answer.result.get("run_ids") or []
    if not run_ids:
        raise BackendUnavailableError("The orchestrator did not start the load.")
    return tables.LoadStarted(state="started", run_id=str(run_ids[0]))


@router.delete("/workbooks/{name}", response_model=LayoutTakenBack)
async def v1_workbook_layout_undo(
    request: Request, name: Name, env: Environment = Query()
) -> LayoutTakenBack:
    """Take the tables back, with the layout and the workflow. The workbooks are kept."""
    target = _target(request, env)
    require_scope(request, "lakehouse:operate")
    auth = uploads._upload_auth(request)
    async with _change(env, name):
        layout = _found(name)
        loaded = _module(name).is_file()
        filled = _reader().tables(name, _text(layout)) if loaded and layout.problem is None else []
        own = {*(f"files_{table}" for table in filled), *([_source_asset(name)] if loaded else [])}
        removed = await _removed(request, env, own, target.nessie_ref)
        kept = await asyncio.to_thread(
            _keep, [*_workbooks(name), *_left_out(name), layout.path], name
        )
        _module(name).unlink(missing_ok=True)
        await tables.reload_project(
            target.dagster_location, gone=_source_asset(name) if loaded else None
        )
    engine_columns.forget()
    result = LayoutTakenBack(name=name, tables_removed=removed, files_kept=kept)
    _audited(auth, "workbooks.undo", name, {}, result.model_dump())
    return result


async def _removed(request: Request, env: Environment, own: set[str], ref: str | None) -> list[str]:
    """Drop the tables, unless something is built from one of them."""
    assets = await v1_assets._assets(request, env)
    used = {name for asset in own for name in tables._built_from(assets, asset)} - own
    if used:
        raise ConflictError(
            f"{', '.join(sorted(used)[:3])} {'is' if len(used) == 1 else 'are'} built from these "
            "tables. Take that away first."
        )
    store = tables._removal_store()
    removed = []
    for asset in assets:
        if store is None or asset.id not in own or asset.relation is None:
            continue
        relation = ".".join(asset.relation.split(".")[-2:])
        if await asyncio.to_thread(store.drop_table, table_name=relation, override_ref=ref):
            removed.append(relation)
    return removed
