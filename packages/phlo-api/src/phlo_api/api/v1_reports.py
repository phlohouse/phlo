"""Reports for Observatory: write them, share them, and open what was built.

A report has its own list of people who may open it, which its author keeps, and
that list alone decides here: a reader needs no access to the tables. What a page
shows was read with the access of whoever saved the report, by the orchestrator.
Only a preview runs SQL here, and it reads with the access of whoever asks.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Query, Request, Response
from phlo.capabilities.report_renderers import ReportInvalid, ReportOutline, ReportRenderer
from phlo.exceptions import PhloConfigError
from phlo.project_layout import REPORTS, part_of
from phlo.rbac.config import RBACConfigLoader
from phlo.rbac.models import CanonicalAction
from phlo.reports import builds as built
from phlo.reports import files
from phlo.reports.access import (
    Person,
    ReportAccess,
    Save,
    access_to,
    builds_as,
    content_digest,
    forget_save,
    read_save,
    record_save,
)
from phlo.reports.queries import ReportQueries, queries_for, tables_named
from phlo.security.reader import reading_as
from phlo.table_exports import file_destinations
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from phlo_api.api import v1_assets
from phlo_api.api.authentication import get_request_principal
from phlo_api.api.known_domains import KnownDomains, known_domains
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.api.v1 import _target, is_allowed
from phlo_api.api.v1_file_tables import LoadStarted, reload_project
from phlo_api.errors import (
    BackendUnavailableError,
    BadInputError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.page_words import words_of
from phlo_api.sql_access import access_of, reader_of
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 reports"])

# So that an agent gets it whole.
_MOST_WORDS = 100_000
_BUILD_QUERY = frozenset({"env", "build"})
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Text = Annotated[str, Field(max_length=files.MAX_REPORT_BYTES)]
# Each preview runs all the queries of a report.
_PREVIEWS = asyncio.Semaphore(4)


class PeopleView(WireModel):
    users: list[str]
    roles: list[str]
    everyone: bool = False


class ReportSettingsView(WireModel):
    """Who a report is for, when it is built, and where it goes."""

    readers: PeopleView
    editors: PeopleView
    cron: str | None = None
    deliver_to: list[str] = Field(default_factory=list)
    pdf: bool = False


class ReportBuildView(WireModel):
    """One build that people can open."""

    id: str
    run_id: str
    built_at: str
    # Whose access it was read with, or null when every rule applied.
    built_as: str | None
    current: bool
    # Whether it has a PDF beside its page.
    pdf: bool


class ReportSummary(WireModel):
    name: str
    title: str
    # The domain that it belongs to, or null when its tables are in several.
    domain: str | None = None
    author: str | None
    built_at: str | None
    tables: list[str]
    can_edit: bool
    can_manage: bool
    # What is wrong with its files.
    problem: str | None = None


class ReportList(WireModel):
    env: Environment
    # Why reports cannot be written or built here, or null when they can.
    unavailable: str | None
    can_write: bool
    items: list[ReportSummary]


class ReportView(WireModel):
    """A report. Its text and settings are only for those who may edit it."""

    env: Environment
    summary: ReportSummary
    # The asset that builds it.
    asset: str
    # A change to the report itself that the current build does not have yet.
    waiting_for_build: bool
    warnings: list[str]
    parameters: dict[str, JsonValue]
    builds: list[ReportBuildView]
    text: str | None = None
    digest: str | None = None
    settings: ReportSettingsView | None = None
    saved_by: str | None = None
    # Its files are not what somebody saved here, so no one's access is used.
    changed_elsewhere: bool = False


class ReportPage(WireModel):
    """A page that holds everything it shows. Open it where it can do nothing else."""

    build: str
    html: str


class ReportWords(WireModel):
    """What a build says, without its page."""

    build: str
    built_at: str
    title: str
    # Its text, and the rows of its charts and tables.
    words: str
    # Whether there was more than fits here.
    cut: bool


class ReportDrawn(WireModel):
    """A preview. Its page is opened as a built one is."""

    html: str
    # What it says, when somebody asked for that. Then there is no page.
    words: str | None = None
    warnings: list[str]
    # What the report can be drawn with, and the value that each has when nobody gives one.
    parameters: dict[str, JsonValue]


class ReportWrite(WireModel):
    # As /reports/format says it is written.
    text: Text
    settings: ReportSettingsView
    # The digest that was opened, or null for a new report.
    expected_digest: Digest | None = None


class ReportPreview(BaseModel):
    """A report as it is on somebody's screen. Not strict, since a value can be a whole number."""

    model_config = ConfigDict(extra="forbid")

    text: Text
    values: dict[str, JsonValue] = Field(default_factory=dict, max_length=100)
    # Give what the report says as text, without its page.
    as_words: bool = False


class ReportStart(WireModel):
    title: str = Field(min_length=1, max_length=200)
    sql: str = Field(min_length=1, max_length=100_000)


class ReportStarter(WireModel):
    text: str


class ReportFormat(WireModel):
    """How to write a report, in Markdown."""

    guide: str


class ReportPeople(WireModel):
    """Names to choose from. Others can be written too."""

    users: list[str]
    roles: list[str]
    # The destinations of phlo.yaml that a report can be sent to.
    destinations: list[str]


@router.get("/reports", response_model=ReportList)
async def v1_reports(request: Request, env: Environment) -> ReportList:
    """The reports that you may open."""
    _target(request, env)
    known = await known_domains(request, env)
    items = await asyncio.to_thread(_listed, request, known)
    return ReportList(
        env=env,
        unavailable=await asyncio.to_thread(_unavailable),
        can_write=is_allowed(request, env, CanonicalAction.OBJECT_WRITE.value, "project"),
        items=items,
    )


# Before the routes with a name in them, which would take these for one.
@router.get("/reports/people", response_model=ReportPeople)
async def v1_report_people(request: Request, env: Environment) -> ReportPeople:
    """Who a report can be shared with, by the names that the project's files have."""
    _target(request, env)
    return await asyncio.to_thread(_people)


@router.get("/reports/format", response_model=ReportFormat)
async def v1_report_format(request: Request, env: Environment) -> ReportFormat:
    """How a report is written: its parts, with an example. Read it before you write one."""
    _target(request, env)
    return ReportFormat(guide=_renderer().guide)


@router.post("/reports/starter", response_model=ReportStarter)
async def v1_report_starter(
    request: Request, env: Environment, payload: ReportStart
) -> ReportStarter:
    """The text of a new report that shows the rows of one query. Saves nothing."""
    _target(request, env)
    return ReportStarter(text=_renderer().starter(payload.title.strip(), payload.sql))


@router.post("/reports/preview", response_model=ReportDrawn)
async def v1_report_preview(
    request: Request, env: Environment, payload: ReportPreview
) -> ReportDrawn:
    """Draw a report from what is on the screen, with your own access to its tables."""
    target = _target(request, env)
    drawer = _renderer()
    root = project_root()
    loop = asyncio.get_running_loop()
    folder = _folder(root)

    def draw() -> ReportDrawn:
        outline = drawer.outline(folder / "preview.md", payload.text, root=folder)
        queries = _queries(env, target.nessie_ref, access_of(request, env).require_read, loop)
        with reading_as(lambda: reader_of(request)):
            page = drawer.render(
                folder / "preview.md",
                payload.text,
                root=folder,
                values=payload.values,
                run=queries.run,
                sources=queries.sources,
            )
        _audit(request, "report.preview", env, {"tables": sorted(queries.tables)}, "drawn")
        return ReportDrawn(
            html="" if payload.as_words else page.html,
            words=words_of(page.html)[:_MOST_WORDS] if payload.as_words else None,
            warnings=list(page.warnings),
            parameters=_as_json(outline),
        )

    async with _PREVIEWS:
        return await _answered(draw)


@router.get("/reports/{name}", response_model=ReportView)
async def v1_report(request: Request, name: str, env: Environment) -> ReportView:
    """One report, with the builds of it that you may open."""
    _target(request, env)
    known = await known_domains(request, env)
    return await asyncio.to_thread(_view, request, env, name, known)


@router.put("/reports/{name}", response_model=ReportView)
async def v1_report_save(
    request: Request, name: str, env: Environment, payload: ReportWrite
) -> ReportView:
    """Save a report, in the folder of the domain that its tables are in. It is then built with your access to its tables."""
    target = _target(request, env)
    loop = asyncio.get_running_loop()
    known = await known_domains(request, env)

    def save() -> bool:
        return _save(request, env, target.nessie_ref, name, payload, loop, known)

    try:
        reads_again = await _answered(save)
    except ConflictError:
        _audit(request, "report.save", f"{env}:{name}", {}, "conflict")
        raise
    if reads_again:
        await reload_project(target.dagster_location)
    known = await known_domains(request, env)
    return await asyncio.to_thread(_view, request, env, name, known)


@router.delete("/reports/{name}", status_code=204)
async def v1_report_delete(request: Request, name: str, env: Environment, digest: str) -> Response:
    """Delete a report and everything that was built of it."""
    target = _target(request, env, allowed_query=frozenset({"env", "digest"}))

    def delete() -> None:
        _require(_opened(request, name)[1].manage, "delete it")
        root = project_root()
        files.delete_report(root, name, expected=digest)
        forget_save(root, name)
        built.forget_builds(root, name)

    await _answered(delete)
    _audit(request, "report.delete", f"{env}:{name}", {"digest": digest}, "deleted")
    await reload_project(target.dagster_location)
    return Response(status_code=204)


@router.get("/reports/{name}/page", response_model=ReportPage)
async def v1_report_page(
    request: Request, name: str, env: Environment, build: str | None = Query(default=None)
) -> ReportPage:
    """What a build shows: the current one, or an older one by its id."""
    _target(request, env, allowed_query=_BUILD_QUERY)

    def read() -> ReportPage:
        found = _build(request, name, build)
        page = found.page.read_text(encoding="utf-8")
        return ReportPage(build=found.key, html=page)

    return await _answered(read)


@router.get("/reports/{name}/words", response_model=ReportWords)
async def v1_report_words(
    request: Request, name: str, env: Environment, build: str | None = Query(default=None)
) -> ReportWords:
    """What a build says as text, with the rows of its charts and tables."""
    _target(request, env, allowed_query=_BUILD_QUERY)

    def read() -> ReportWords:
        found = _build(request, name, build)
        words = words_of(found.page.read_text(encoding="utf-8"))
        return ReportWords(
            build=found.key,
            built_at=found.built_at,
            title=found.title,
            words=words[:_MOST_WORDS],
            cut=len(words) > _MOST_WORDS,
        )

    return await _answered(read)


@router.get(
    "/reports/{name}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def v1_report_pdf(
    request: Request, name: str, env: Environment, build: str | None = Query(default=None)
) -> Response:
    """A build as a PDF: the one made with it, or else printed now."""
    _target(request, env, allowed_query=_BUILD_QUERY)

    def read() -> bytes:
        found = _build(request, name, build)
        if found.printed is not None:
            return found.printed.read_bytes()
        return _renderer().pdf(found.page.read_text(encoding="utf-8"))

    return Response(
        await _answered(read),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'},
    )


@router.post("/reports/{name}/build", response_model=LoadStarted)
async def v1_report_build(request: Request, name: str, env: Environment) -> LoadStarted:
    """Build a report now, once the orchestrator knows about it."""
    _target(request, env)
    await asyncio.to_thread(
        lambda: _require(_opened(request, name)[1].edit, "build it"),
    )
    asset = built.asset_name(name)
    try:
        _, _, jobs = await v1_assets._action_context(request, env, asset)
    except NotFoundError:
        jobs = []
    if not jobs:
        return LoadStarted(state="getting_ready", run_id=None)
    answer = await v1_assets.v1_asset_run(
        request,
        asset,
        v1_assets.MaterializeAssetAction(
            job_name=jobs[0], dry_run=False, idempotency_key=f"report-{uuid4().hex}"
        ),
        env,
    )
    run_id = answer.result.get("run_id")
    if not isinstance(run_id, str):
        raise BackendUnavailableError(
            str(answer.result.get("message") or "The orchestrator did not start the build.")
        )
    return LoadStarted(state="started", run_id=run_id)


async def _answered[Answered](work: Callable[[], Answered]) -> Answered:
    """Do ``work`` in a thread, and say what is wrong with a report as its author can read it."""
    try:
        return await asyncio.to_thread(work)
    except files.ReportNotFound as exc:
        raise _not_found() from exc
    except files.ReportChanged as exc:
        raise ConflictError(exc.message, code="report_changed") from exc
    except files.ReportRefused as exc:
        raise UnprocessableInputError(exc.message, code="report_invalid") from exc
    except ReportInvalid as exc:
        raise UnprocessableInputError(str(exc), code="report_invalid") from exc


def _listed(request: Request, known: KnownDomains) -> list[ReportSummary]:
    root = project_root()
    found = []
    for name in files.report_names(root):
        try:
            file, access, save, outline = _opened(request, name)
        except NotFoundError:
            continue
        found.append(
            _summary(name, file, access, save, outline, _seen(name, access, file, outline), known)
        )
    return sorted(found, key=lambda item: item.title.lower())


type _Read = tuple[files.ReportFile | str, ReportAccess, Save | None, ReportOutline | None]


def _opened(request: Request, name: str) -> _Read:
    """A report that the caller may open, or what is wrong with its files.

    Somebody who may not open it gets the same answer as for one that is not there.
    """
    root = project_root()
    env = request.query_params["env"]
    reader = reader_of(request)
    manages_all = access_of(request, env).may_give_access()
    try:
        there = files.report_path(root, name).is_file()
    except files.ReportRefused as exc:
        raise _not_found() from exc
    save = read_save(root, name) if there else None
    try:
        file = files.read_report(root, name)
    except files.ReportNotFound as exc:
        raise _not_found() from exc
    except files.ReportRefused as exc:
        # Nobody can tell who may open it, apart from those who can put it right.
        author = save is not None and reader is not None and save.author.names & reader.names
        if not (manages_all or author):
            raise _not_found() from exc
        return exc.message, ReportAccess(open=True, edit=True, manage=True), save, None
    access = access_to(file, save, reader, manages_all=manages_all)
    if not access.open:
        raise _not_found()
    try:
        outline = built.outline_of(root, file)
    except (ReportInvalid, PhloConfigError):
        outline = None
    return file, access, save, outline


def _seen(
    name: str, access: ReportAccess, file: files.ReportFile | str, outline: ReportOutline | None
) -> list[built.Build]:
    root = project_root()
    as_saved = (
        isinstance(file, files.ReportFile)
        and outline is not None
        and builds_as(read_save(root, name), file, outline) is not None
    )
    return [
        one
        for one in built.builds(root, name)
        if built.may_see_build(one, saved_as_it_is=as_saved, manage=access.manage)
    ]


def _summary(
    name: str,
    file: files.ReportFile | str,
    access: ReportAccess,
    save: Save | None,
    outline: ReportOutline | None,
    seen: list[built.Build],
    known: KnownDomains,
) -> ReportSummary:
    current = next((one for one in seen if one.current), None)
    title = outline.title if outline is not None else current.title if current else name
    problem = file if isinstance(file, str) else None
    if outline is None and problem is None and access.edit:
        problem = _problem(file)
    return ReportSummary(
        name=name,
        title=title,
        domain=known.by_asset.get(built.asset_name(name)) or _folder_domain(name, known),
        author=_called(save.author) if save is not None else None,
        built_at=current.built_at if current else None,
        tables=list(current.tables) if current and access.edit else [],
        can_edit=access.edit,
        can_manage=access.manage,
        problem=problem,
    )


def _folder_domain(name: str, known: KnownDomains) -> str | None:
    root = project_root()
    return known.of_file(files.report_path(root, name).relative_to(root).as_posix(), [])


def _problem(file: files.ReportFile | str) -> str | None:
    assert isinstance(file, files.ReportFile)
    try:
        built.outline_of(project_root(), file)
    except ReportInvalid as exc:
        return str(exc)
    except PhloConfigError as exc:
        return exc.message
    return None


def _view(request: Request, env: Environment, name: str, known: KnownDomains) -> ReportView:
    file, access, save, outline = _opened(request, name)
    seen = _seen(name, access, file, outline)
    current = next((one for one in seen if one.current), None)
    root = project_root()
    names = {one.subject: _called(one) for one in ((save.author, save.saved_by) if save else ())}
    view = ReportView(
        env=env,
        summary=_summary(name, file, access, save, outline, seen, known),
        asset=built.asset_name(name),
        waiting_for_build=False,
        warnings=list(current.warnings) if current and access.edit else [],
        parameters=_as_json(outline) if outline is not None else {},
        builds=[
            ReportBuildView(
                id=one.key,
                run_id=one.run_id,
                built_at=one.built_at,
                built_as=names.get(one.built_as, one.built_as) if one.built_as else None,
                current=one.current,
                pdf=one.printed is not None,
            )
            for one in seen
        ],
    )
    if isinstance(file, files.ReportFile):
        content = content_digest(file, outline) if outline is not None else None
        view.waiting_for_build = content is not None and (
            current is None or current.content != content
        )
        view.changed_elsewhere = save is None or save.content != content
    if not access.edit:
        return view
    view.digest = files.current_digest(root, name)
    view.saved_by = _called(save.saved_by) if save is not None else None
    if isinstance(file, files.ReportFile):
        view.text = file.text
        view.settings = _settings_view(file.settings)
    else:
        view.text = files.report_path(root, name).read_text(encoding="utf-8", errors="replace")
    return view


def _as_json(outline: ReportOutline) -> dict[str, JsonValue]:
    return {
        name: value if isinstance(value, (bool, int, float, str, list)) else str(value)
        for name, value in outline.parameters.items()
        if value is not None
    }


def _save(
    request: Request,
    env: Environment,
    ref: str,
    name: str,
    payload: ReportWrite,
    loop: asyncio.AbstractEventLoop,
    known: KnownDomains,
) -> bool:
    """Write the report, and say whether the orchestrator has to read the project again."""
    root = project_root()
    actor = get_request_principal(request)
    if actor is None:
        raise BackendUnavailableError("Authorization is unavailable.")
    path = files.report_path(root, name)
    settings = files.parse_settings(
        name, files.settings_as_text(_settings_of(name, payload.settings))
    )
    before: files.ReportFile | str | None = None
    author = me = Person.of(actor)
    if path.is_file():
        before, access, save, outline = _opened(request, name)
        if payload.expected_digest is None:
            raise ConflictError(f"There already is a report {name!r}.", code="report_exists")
        _require(access.edit, "change it")
        if not access.manage:
            as_saved = (
                isinstance(before, files.ReportFile)
                and outline is not None
                and builds_as(save, before, outline) is not None
            )
            if not as_saved:
                raise ForbiddenError(
                    "Its file was changed outside Observatory, so its author has to save it first.",
                    code="report_changed_elsewhere",
                )
            if not isinstance(before, files.ReportFile) or settings != before.settings:
                raise ForbiddenError(
                    "Only its author may change who it is for, when it is built and where it goes.",
                    code="report_not_yours",
                )
        if save is not None:
            author = save.author
    was = before.settings if isinstance(before, files.ReportFile) else files.ReportSettings()
    if (settings.cron, settings.deliver_to) != (was.cron, was.deliver_to) and (
        settings.cron or settings.deliver_to
    ):
        if not is_allowed(request, env, CanonicalAction.RUN_MANAGE.value, "project"):
            raise ForbiddenError(
                "Giving a report a time or a destination takes the right to manage runs."
            )
        _check_destinations(settings.deliver_to)
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = files.ReportFile(name, path, payload.text, settings, "")
    outline = built.outline_of(root, draft)
    tables = _check_tables(_queries(env, ref, access_of(request, env).require_read, loop), outline)
    saved = files.write_report(
        root,
        name,
        payload.text,
        settings,
        expected=payload.expected_digest,
        domain=known.of_tables(tables),
    )
    # As it is on disk now, which its builds compare it with.
    record_save(root, saved, built.outline_of(root, saved), author=author, saved_by=me)
    _audit(
        request,
        "report.save",
        f"{env}:{name}",
        {"digest": saved.digest, "tables": sorted(tables)},
        "saved",
    )
    return not isinstance(before, files.ReportFile) or before.digest != saved.digest


def _folder(root: Path) -> Path:
    """Where a preview is drawn, which a renderer wants to be there also before any report is."""
    folder = root / part_of(None, REPORTS)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _check_tables(queries: ReportQueries, outline: ReportOutline) -> set[str]:
    """The tables that a report reads, each of which whoever saves it must be able to query."""
    found: set[str] = set()
    for query, sql in outline.queries.items():
        try:
            found |= tables_named(queries, sql, outline.parameters)
        except ValueError as exc:
            raise ReportInvalid(f"The query {query}: {exc}") from exc
    queries.allow(found)
    return found


def _queries(
    env: Environment, ref: str, allow: Callable[..., None], loop: asyncio.AbstractEventLoop
) -> ReportQueries:
    from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable

    try:
        queries = queries_for(project_root(), env=env, ref=ref, allow=allow)
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc
    queries.loop = loop
    return queries


def _check_destinations(names: tuple[str, ...]) -> None:
    unknown = sorted(set(names) - set(file_destinations(project_root())))
    if unknown:
        raise UnprocessableInputError(
            f"phlo.yaml has no destination for files called {', '.join(unknown)} under "
            "exports.destinations."
        )


def _people() -> ReportPeople:
    destinations = file_destinations(project_root())
    try:
        rbac = RBACConfigLoader(project_root()).load()
    except FileNotFoundError:
        return ReportPeople(users=[], roles=[], destinations=destinations)
    return ReportPeople(
        users=sorted(rbac.roles.subjects.users),
        roles=sorted(rbac.roles.roles),
        destinations=destinations,
    )


def _build(request: Request, name: str, key: str | None) -> built.Build:
    file, access, _, outline = _opened(request, name)
    for one in _seen(name, access, file, outline):
        if one.key == key if key is not None else one.current:
            return one
    raise NotFoundError("This report has no such build.", code="report_not_built")


def _renderer() -> ReportRenderer:
    try:
        return built.renderer()
    except PhloConfigError as exc:
        raise BackendUnavailableError(exc.message) from exc


def _unavailable() -> str | None:
    try:
        built.renderer()
    except PhloConfigError as exc:
        return exc.message
    return None


def _settings_of(name: str, view: ReportSettingsView) -> files.ReportSettings:
    try:
        return files.ReportSettings.model_validate(view.model_dump())
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        said = first["msg"].removeprefix("Value error, ")
        raise BadInputError(f"{name}: {where}: {said}") from exc


def _settings_view(settings: files.ReportSettings) -> ReportSettingsView:
    def people(who: files.People) -> PeopleView:
        return PeopleView(users=list(who.users), roles=list(who.roles), everyone=who.everyone)

    return ReportSettingsView(
        readers=people(settings.readers),
        editors=people(settings.editors),
        cron=settings.cron,
        deliver_to=list(settings.deliver_to),
        pdf=settings.pdf,
    )


def _called(person: Person) -> str:
    return person.email or person.subject


def _require(allowed: bool, what: str) -> None:
    if not allowed:
        raise ForbiddenError(f"You may open this report, but not {what}.")


def _not_found() -> NotFoundError:
    return NotFoundError("There is no such report, or it is not shared with you.")


def _audit(
    request: Request, operation: str, target: str, payload: dict[str, Any], outcome: str
) -> None:
    principal = get_request_principal(request)
    audit_operation(
        operation=operation,
        target=target,
        dry_run=False,
        auth={"subject": principal.subject if principal else "unknown", "scopes": []},
        payload=payload,
        result={"outcome": outcome},
        # A preview only reads.
        seal=operation != "report.preview",
    )
