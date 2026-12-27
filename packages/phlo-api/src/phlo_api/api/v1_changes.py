"""Changes to the project's models: write one, try it, have it reviewed, put it live, undo it.

A page never writes a model's file. It keeps the new text as a change
(:mod:`phlo.changes`), and asks the host to try it on a copy or to put it live
(:mod:`phlo.hostjobs`), because only the host may write the project's files and
run its command line.
"""

from __future__ import annotations

import asyncio
import difflib
import hashlib
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path as FilePath
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from phlo.capabilities.authentication import NO_AUTH_EMAIL, NO_AUTH_USER
from phlo.capabilities.model_promotion import (
    ModelPromotionConflict,
    ModelPromotionInvalid,
    active_model_promotion,
)
from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
from phlo.changes import live, model_files, records, words
from phlo.changes.records import Change, ChangedFile, Outcome, PutLive
from phlo.config.project import load_project_model
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import store
from phlo.runs.causes import reason_for
from phlo.runs.tree import Cause
from phlo.tries.plan import short_name
from phlo.tries.records import TryRecord, list_records, read_record
from phlo.tries.session import sample_try
from pydantic import Field, StringConstraints

from phlo_api import activity
from phlo_api.api import v1_assets
from phlo_api.api.authentication import get_request_principal
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    project_root,
    require_scope,
)
from phlo_api.api.v1_assets import TransformModelView, v1_transform
from phlo_api.api.v1_host_jobs import HostJob, HostJobWithLines, ask_host, job_wire
from phlo_api.api.v1_notebooks import query_engine
from phlo_api.errors import (
    BackendUnavailableError,
    ConflictError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, enforce_http_operation
from phlo_api.sql_access import access_of
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 changes"])

# The model's asset, which is also what the command line calls it.
ModelId = Annotated[str, StringConstraints(min_length=1, max_length=512)]
_Text = Annotated[str, StringConstraints(max_length=records.MAX_FILE_BYTES)]
_WRITES = "project:write"
_LISTED = 500
# When the last change went live, as this process knows it; the pages keep lists of models.
_seen: dict[str, float] = {}


class ModelSource(WireModel):
    env: Environment
    model: str
    # Where the file is in the project.
    path: str
    sql: str
    digest: str
    # Why it cannot be changed from here; None when it can.
    fixed_because: str | None


class ChangeFile(WireModel):
    path: str
    before: str | None
    content: str
    added: int
    removed: int
    # The live file says something else than this change was written against.
    moved: bool


class ReviewAsked(WireModel):
    by: str
    at: datetime


class ReviewDecision(WireModel):
    by: str
    at: datetime
    approved: bool
    said: str | None
    # It was about an earlier text of the change.
    outdated: bool


class ChangeComment(WireModel):
    by: str
    at: datetime
    text: str


class TriedAsset(WireModel):
    key: str
    status: str
    duration_seconds: float | None
    error: str | None
    # The error in a few plain words.
    reason: str | None
    failed_checks: list[str]


class TriedTable(WireModel):
    table: str
    same: bool
    rows_before: int | None
    rows_after: int | None
    added: int
    removed: int
    changed: int | None
    key: list[str]
    changed_columns: dict[str, int]
    columns_added: list[str]
    columns_removed: list[str]
    columns_retyped: dict[str, list[str]]
    note: str | None


class ChangeTry(WireModel):
    name: str
    status: Literal["running", "success", "failed", "interrupted"]
    created_at: datetime
    expires_at: datetime
    # It tried exactly the text the change has now.
    current: bool
    partition: str | None
    error: str | None
    assets: list[TriedAsset]
    left_out: list[str]
    tables: list[TriedTable]
    warnings: list[str]


class LiveStep(WireModel):
    by: str
    at: datetime
    assets: list[str]
    left_out: list[str]
    build: Literal["running", "done", "failed"]
    said: str | None
    commit: str | None


class ChangeSummary(WireModel):
    id: str
    model: str
    note: str
    by: str
    # The person asking wrote it.
    mine: bool
    created_at: datetime
    updated_at: datetime
    state: records.State
    files: int
    new_model: bool
    # It changes what a table holds, and not only what is said about it.
    builds: bool
    added: int
    removed: int
    # How its text of now did when it was tried.
    tried: Literal["running", "success", "failed", "interrupted"] | None
    live_at: datetime | None


class ChangeView(ChangeSummary):
    # Names exactly this text.
    digest: str
    contents: list[ChangeFile]
    asked: ReviewAsked | None
    decision: ReviewDecision | None
    comments: list[ChangeComment]
    tries: list[ChangeTry]
    live: LiveStep | None
    undone: LiveStep | None
    # What the host is doing with it, or did last.
    job: HostJobWithLines | None
    # Someone else has to approve it first; and why the person asking cannot.
    review_required: bool
    cannot_approve: str | None


class ChangePage(WireModel):
    items: list[ChangeSummary]
    total: int = Field(ge=0)
    review_required: bool


class NewText(WireModel):
    # The model to change, and its new text.
    model: ModelId
    sql: _Text = Field(min_length=1, pattern=r"\S")


class NewChange(NewText):
    # Other models that have to change with it.
    also: list[NewText] = Field(default_factory=list, max_length=19)
    note: str = Field(default="", max_length=4000)


class NewModel(WireModel):
    """A query that becomes a model of its own."""

    name: str = Field(pattern=r"^[a-z_][a-z0-9_]{0,63}$")
    sql: _Text = Field(min_length=1, pattern=r"\S")
    note: str = Field(default="", max_length=4000)
    # Where it comes from, for the model's description.
    origin: str | None = Field(default=None, max_length=256, pattern=r"^[^\r\n{}]*$")
    # What its columns are, by name.
    columns: dict[str, str] = Field(default_factory=dict, max_length=500)


class ChangeEdit(WireModel):
    # The text it was based on, so that two people do not overwrite each other.
    digest: str
    note: str | None = Field(default=None, max_length=4000)
    contents: dict[str, _Text] | None = Field(
        default=None, min_length=1, max_length=records.MAX_FILES
    )
    # Take what the live files say now as the text this change starts from.
    take_live: bool = False


class Review(WireModel):
    approved: bool
    # The text the reviewer saw.
    digest: str
    said: str | None = Field(default=None, max_length=4000)


class NewComment(WireModel):
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")


class ChangedRow(WireModel):
    key: dict[str, Any]
    # Column: [before, after].
    changes: dict[str, list[Any]]


class TriedRows(WireModel):
    table: str
    added: list[dict[str, Any]]
    removed: list[dict[str, Any]]
    changed: list[ChangedRow]
    note: str | None


# -- the models' files ---------------------------------------------------------------------


async def _selected(request: Request, env: Environment, model: str) -> TransformModelView:
    scoped = Request({**request.scope, "query_string": urlencode({"env": env}).encode()})
    workspace = await v1_transform(scoped, env)
    found = next((item for item in workspace.models if item.asset_id == model), None)
    if found is None:
        # The lists of models show the short name too, which two folders can share.
        called = [item for item in workspace.models if item.model == model]
        if len(called) > 1:
            raise UnprocessableInputError(
                "More than one model has that name. Use one of "
                + ", ".join(sorted(item.asset_id for item in called))
                + "."
            )
        found = called[0] if called else None
    if found is None:
        raise NotFoundError("There is no model with that name.")
    await enforce_http_operation(
        request, HTTP_ROUTE_MANIFEST["v1_asset_detail"], {"asset_id": found.asset_id}
    )
    return found


def _file_of(model: TransformModelView) -> FilePath:
    """The model's file, relative to the project."""
    if not model.path:
        raise NotFoundError("The transformation provider does not say which file this model is in.")
    root = project_root().resolve()
    path = FilePath(model.workspace or root, model.path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise NotFoundError(f"{model.path} was not found in this project's files.")
    return path.relative_to(root)


def _source(model: TransformModelView) -> dict[str, Any]:
    path = _file_of(model)
    root = project_root().resolve()
    content = (root / path).read_bytes()
    if len(content) > records.MAX_FILE_BYTES:
        raise UnprocessableInputError(f"{path} is too large to show here.")
    try:
        sql = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnprocessableInputError(f"{path} is not a text file.") from exc
    fixed = None
    try:
        model_files.checked_path(root, path.as_posix())
    except PhloConfigError as exc:
        fixed = _said(exc)
    return {
        "path": path.as_posix(),
        "sql": sql,
        "digest": hashlib.sha256(content).hexdigest(),
        "fixed_because": fixed,
    }


def _said(exc: PhloConfigError) -> str:
    """The reason alone: the page has a heading that says what did not work."""
    return (exc.suggestions[0] if exc.suggestions else exc.message).rstrip(".") + "."


@router.get("/transform/models/{model_id:path}/source", response_model=ModelSource)
async def v1_transform_model_source(
    request: Request, model_id: ModelId, env: Environment = Query()
) -> ModelSource:
    """A model's file as it is live."""
    selected = await _selected(request, env, model_id)
    payload = await asyncio.to_thread(_source, selected)
    return ModelSource(env=env, model=selected.asset_id, **payload)


# -- what a page shows -----------------------------------------------------------------------


def _lines(file: ChangedFile) -> tuple[int, int]:
    before, after = (file.before or "").splitlines(), file.content.splitlines()
    added = removed = 0
    for tag, a, b, c, d in difflib.SequenceMatcher(None, before, after, False).get_opcodes():
        if tag != "equal":
            removed, added = removed + b - a, added + d - c
    return added, removed


def _summary(
    change: Change, outcome: Outcome | None, tries: list[TryRecord], person: str
) -> dict[str, Any]:
    counts = [_lines(file) for file in change.files]
    now = next((item for item in tries if item.digest == change.digest), None)
    return {
        **change.model_dump(include={"id", "model", "note", "by", "created_at", "updated_at"}),
        "mine": change.by == person,
        "state": records.state_of(change, outcome),
        "files": len(change.files),
        "new_model": _is_new(change) and words.builds(change),
        "builds": words.builds(change),
        "added": sum(added for added, _ in counts),
        "removed": sum(removed for _, removed in counts),
        "tried": now.status if now else None,
        "live_at": outcome.live.at if outcome else None,
    }


def _tries(change_id: str) -> list[TryRecord]:
    return [item for item in list_records() if item.change == change_id]


def _reason(asset: dict[str, Any]) -> str:
    cause = Cause(step=asset["key"], stage=None, error_type=None, message=asset["error"])
    return reason_for(cause, [asset["key"]]).title


def _try_view(record: TryRecord, change: Change) -> dict[str, Any]:
    said = record.to_dict()
    return {
        **{key: said[key] for key in ("name", "status", "partition", "error", "warnings")},
        "created_at": record.created_at,
        "expires_at": record.expires_at,
        "current": record.digest == change.digest,
        "left_out": record.not_run,
        "assets": [
            {**asset, "reason": _reason(asset) if asset["error"] else None}
            for asset in said["assets"]
        ],
        "tables": [
            {**table, "same": item.same}
            for table, item in zip(said["comparisons"], record.comparisons, strict=True)
        ],
    }


def _step(step: PutLive | None, job: store.Job | None) -> dict[str, Any] | None:
    if step is None:
        return None
    said = step.model_dump(exclude={"files", "digest"})
    if step.build == "running" and (job is None or job.state in store.OVER):
        said.update(build="failed", said="It was cut off before the tables were built.")
    return said


def _job_of(root: FilePath, change_id: str) -> store.Job | None:
    return next(
        (
            job
            for job in store.recent(root, 200)
            if job.kind.startswith("changes.") and job.details.get("change") == change_id
        ),
        None,
    )


def _person(request: Request) -> str:
    """Whoever asks, by the name that others know them by."""
    principal = get_request_principal(request)
    if principal is None:
        return NO_AUTH_USER
    return principal.email or principal.subject


def _cannot_approve(change: Change, person: str) -> str | None:
    # Without sign-in everyone is the same person, so there is nobody else to wait for.
    if change.by == person and person not in (NO_AUTH_USER, NO_AUTH_EMAIL):
        return "Someone else has to look at it, because you wrote it."
    return None


def _view(root: FilePath, change: Change, person: str) -> dict[str, Any]:
    outcome, tries, job = (
        records.outcome(root, change.id),
        _tries(change.id),
        _job_of(root, change.id),
    )
    summary = _summary(change, outcome, tries, person)
    settled = outcome is not None or change.thrown_away_at is not None
    contents = []
    for file in change.files:
        added, removed = _lines(file)
        moved = False
        if not settled:
            try:
                moved = model_files.read(root, file.path) != file.before
            except PhloConfigError:
                moved = True
        contents.append({**file.model_dump(), "added": added, "removed": removed, "moved": moved})
    decision = change.decision
    return {
        **summary,
        "digest": change.digest,
        "contents": contents,
        "asked": change.asked.model_dump(exclude={"digest"}) if change.asked else None,
        "decision": {
            **decision.model_dump(exclude={"digest"}),
            "outdated": decision.digest != change.digest,
        }
        if decision
        else None,
        "comments": [comment.model_dump() for comment in change.comments],
        "tries": [_try_view(item, change) for item in tries],
        "live": _step(outcome.live, job) if outcome else None,
        "undone": _step(outcome.undone, job) if outcome else None,
        "job": {
            **job_wire(job, store.helper_state(root)),
            "lines": store.lines(root, job.id, 40),
        }
        if job
        else None,
        "review_required": review_required(root),
        "cannot_approve": _cannot_approve(change, person),
    }


def review_required(root: FilePath) -> bool:
    return load_project_model(root).changes.review == "required"


def _forget_when_it_moved(root: FilePath) -> None:
    """The kept lists of tables and models are old once a change went live or was undone."""
    folder = root / records.DONE
    newest = max((path.stat().st_mtime for path in folder.glob("*.json")), default=0.0)
    # The first change that is seen counts too: it may have gone live after the lists were read.
    if _seen.get(str(root), 0.0) != newest:
        _seen[str(root)] = newest
        forget_tables()


def forget_tables() -> None:
    """Read the tables and models again on the next request: they have just changed."""
    v1_assets.forget_assets()
    activity.forget_tables()


def _found(root: FilePath, change_id: str) -> Change:
    change = records.find(root, change_id)
    if change is None:
        raise NotFoundError("There is no such change.")
    return change


@router.get("/changes", response_model=ChangePage)
async def v1_changes(
    request: Request,
    env: Environment = Query(),
    model: str | None = Query(default=None, max_length=512),
) -> dict[str, Any]:
    """Every change, or those to one model. The one that was touched last is first."""
    person = _person(request)
    root = project_root()

    def look() -> dict[str, Any]:
        _forget_when_it_moved(root)
        found = [item for item in records.everything(root) if model is None or _is_for(item, model)]
        by_change: dict[str, list[TryRecord]] = {}
        for item in list_records():
            if item.change:
                by_change.setdefault(item.change, []).append(item)
        return {
            "items": [
                _summary(item, records.outcome(root, item.id), by_change.get(item.id, []), person)
                for item in found[:_LISTED]
            ],
            "total": len(found),
            "review_required": review_required(root),
        }

    return await asyncio.to_thread(look)


def _is_new(change: Change) -> bool:
    return all(file.before is None for file in change.files)


def _is_for(change: Change, model: str) -> bool:
    """A new model gets its full name from the provider once it is in the project."""
    if model in (change.model, *change.also):
        return True
    return _is_new(change) and short_name(change.model) == short_name(model)


@router.get("/changes/{change_id}", response_model=ChangeView)
async def v1_change(request: Request, change_id: str, env: Environment = Query()) -> dict[str, Any]:
    """One change: its text, its tries, its review and what the host did with it."""
    person = _person(request)
    root = project_root()

    def look() -> dict[str, Any]:
        _forget_when_it_moved(root)
        return _view(root, _found(root, change_id), person)

    return await asyncio.to_thread(look)


# -- writing one ------------------------------------------------------------------------------


_LOCK = asyncio.Lock()


def _audit(auth: dict[str, Any], what: str, change: Change, **said: Any) -> None:
    audit_operation(
        operation=f"change.{what}",
        target=change.id,
        dry_run=False,
        auth=auth,
        payload={"model": change.model, "digest": change.digest, **said},
    )


def _refuse_too_much(files: list[ChangedFile]) -> None:
    """Refuse more than a change's record can hold: it could not be read again."""
    text = sum(len((file.before or "").encode()) + len(file.content.encode()) for file in files)
    if len(files) > records.MAX_FILES or text > records.MAX_TEXT:
        raise UnprocessableInputError("This is too much for one change. Make several of it.")


async def write_change(
    request: Request, model: str, files: list[ChangedFile], note: str, also: Sequence[str] = ()
) -> dict[str, Any]:
    """Keep a change to the project's files. The files themselves stay as they are."""
    auth, person = require_scope(request, _WRITES), _person(request)
    enforce_rate_limit(auth["subject"], "changes.write")
    root = project_root()
    _refuse_too_much(files)

    def write() -> dict[str, Any]:
        for file in files:
            try:
                model_files.checked_path(root, file.path)
            except PhloConfigError as exc:
                raise UnprocessableInputError(_said(exc)) from exc
        now = records.now()
        change = Change(
            id=records.new_id(root, model),
            model=model,
            also=list(also),
            note=note.strip(),
            by=person,
            created_at=now,
            updated_at=now,
            files=files,
        )
        records.write(root, change)
        _audit(auth, "write", change)
        return _view(root, change, person)

    async with _LOCK:
        return await asyncio.to_thread(write)


@router.post("/changes", response_model=ChangeView, status_code=201)
async def v1_change_create(
    request: Request, body: NewChange, env: Environment = Query()
) -> dict[str, Any]:
    """Keep a new text for a model, or for several at once. The models themselves stay as they are."""
    return await keep_change(request, body, env)


async def keep_change(
    request: Request,
    body: NewChange,
    env: Environment,
    *,
    written_for: Mapping[str, str | None] | None = None,
) -> dict[str, Any]:
    """Keep new texts. ``written_for`` is what each model said when they were written: one
    that says something else by now is refused, so that nobody's newer work is lost."""
    texts = [body, *body.also]
    if len({text.model for text in texts}) != len(texts):
        raise UnprocessableInputError("Each model can be in a change once.")
    files = []
    for text in texts:
        selected = await _selected(request, env, text.model)
        source = await asyncio.to_thread(_source, selected)
        if written_for is not None and source["sql"] != written_for[text.model]:
            raise ConflictError(
                f"{source['path']} changed since this was written. Ask for it again."
            )
        if source["sql"] == text.sql:
            raise UnprocessableInputError(
                "Nothing is different yet." if text is body else f"{text.model} is not different."
            )
        files.append(ChangedFile(path=source["path"], before=source["sql"], content=text.sql))
    also = [text.model for text in body.also]
    return await write_change(request, body.model, files, body.note, also)


@router.post("/changes/new-model", response_model=ChangeView, status_code=201)
async def v1_change_new_model(
    request: Request, body: NewModel, env: Environment = Query()
) -> dict[str, Any]:
    """Keep a query as a new model. Its table is made when the change goes live."""
    root = project_root()
    try:
        _, engine, catalog = await asyncio.to_thread(query_engine, env)
    except ReadOnlyQueryUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc
    promotion = await asyncio.to_thread(active_model_promotion, root)
    if promotion is None:
        raise UnprocessableInputError(
            "This project has no way to turn a query into a model. "
            "Choose one with `phlo transform use`."
        )
    try:
        planned = await asyncio.to_thread(
            promotion.plan,
            root,
            origin=body.origin or "a query",
            sql=body.sql,
            model=body.name,
            catalog=catalog,
            dialect=engine.sql_dialect,
            about=body.note.strip(),
            columns=body.columns,
        )
    except ModelPromotionInvalid as exc:
        raise UnprocessableInputError(str(exc)) from exc
    except ModelPromotionConflict as exc:
        raise ConflictError(str(exc)) from exc
    if any(item.exists for item in planned):
        raise ConflictError(f"There is a model called {body.name} already.")
    files = [ChangedFile(path=item.path, before=None, content=item.content) for item in planned]
    return await write_change(request, body.name, files, body.note)


async def _altered(
    request: Request, change_id: str, what: str, alter: Any, **said: Any
) -> dict[str, Any]:
    """Change what is written about a change, one at a time."""
    auth, person = require_scope(request, _WRITES), _person(request)
    enforce_rate_limit(auth["subject"], "changes.write")
    root = project_root()

    def write() -> dict[str, Any]:
        change = _found(root, change_id)
        if records.outcome(root, change_id) or change.thrown_away_at:
            raise ConflictError("This change is finished. Start a new one.")
        alter(change, person)
        change.updated_at = records.now()
        records.write(root, change)
        _audit(auth, what, change, **said)
        return _view(root, change, person)

    async with _LOCK:
        return await asyncio.to_thread(write)


def _same_text(change: Change, digest: str) -> None:
    if change.digest != digest:
        raise ConflictError("Someone changed this in the meantime. Look at it again first.")


@router.put("/changes/{change_id}", response_model=ChangeView)
async def v1_change_edit(
    request: Request, change_id: str, body: ChangeEdit, env: Environment = Query()
) -> dict[str, Any]:
    """Change its text or what it is for."""

    def alter(change: Change, _: str) -> None:
        _same_text(change, body.digest)
        root = project_root()
        if unknown := sorted(set(body.contents or {}) - {file.path for file in change.files}):
            raise UnprocessableInputError(f"{', '.join(unknown)} is not in this change.")
        for file in change.files:
            if body.take_live:
                try:
                    file.before = model_files.read(root, file.path)
                except PhloConfigError as exc:
                    raise ConflictError(_said(exc)) from exc
            file.content = (body.contents or {}).get(file.path, file.content)
        _refuse_too_much(change.files)
        if body.note is not None:
            change.note = body.note.strip()

    return await _altered(request, change_id, "edit", alter)


@router.post("/changes/{change_id}/ask", response_model=ChangeView)
async def v1_change_ask(
    request: Request, change_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Ask for a review."""

    def alter(change: Change, person: str) -> None:
        change.asked = records.Asked(by=person, at=records.now(), digest=change.digest)
        change.decision = None

    return await _altered(request, change_id, "ask", alter)


@router.post("/changes/{change_id}/review", response_model=ChangeView)
async def v1_change_review(
    request: Request, change_id: str, body: Review, env: Environment = Query()
) -> dict[str, Any]:
    """Approve exactly this text, or say what has to be different."""

    def alter(change: Change, person: str) -> None:
        _same_text(change, body.digest)
        if body.approved and (why := _cannot_approve(change, person)):
            raise ConflictError(why)
        change.decision = records.Decision(
            by=person,
            at=records.now(),
            digest=change.digest,
            approved=body.approved,
            said=body.said,
        )

    return await _altered(request, change_id, "review", alter, approved=body.approved)


@router.post("/changes/{change_id}/comments", response_model=ChangeView)
async def v1_change_comment(
    request: Request, change_id: str, body: NewComment, env: Environment = Query()
) -> dict[str, Any]:
    """Write something under it."""

    def alter(change: Change, person: str) -> None:
        if len(change.comments) >= 500:
            raise UnprocessableInputError("There are 500 comments already.")
        change.comments.append(records.Comment(by=person, at=records.now(), text=body.text.strip()))

    return await _altered(request, change_id, "comment", alter)


@router.post("/changes/{change_id}/throw-away", response_model=ChangeView)
async def v1_change_throw_away(
    request: Request, change_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Close it without putting it live. Nothing in the project moves."""

    def alter(change: Change, _: str) -> None:
        change.thrown_away_at = records.now()

    return await _altered(request, change_id, "throw_away", alter)


# -- what the host does with it ------------------------------------------------------------------


async def _ask_host(
    request: Request, change_id: str, kind: str, check: Any, **details: Any
) -> dict[str, Any]:
    auth = {**require_scope(request, _WRITES), "subject": _person(request)}
    root = project_root()

    def ready() -> Change:
        change = _found(root, change_id)
        job = _job_of(root, change_id)
        if job is not None and job.state not in store.OVER:
            raise ConflictError("The host is still busy with this change.")
        try:
            check(root, change)
        except PhloConfigError as exc:
            raise ConflictError(_said(exc)) from exc
        return change

    change = await asyncio.to_thread(ready)
    told = {"change": change_id, **details}
    if kind == "changes.try":
        told["model"] = change.model
    return await ask_host(auth, kind, told)


@router.post("/changes/{change_id}/try", response_model=HostJob, status_code=202)
async def v1_change_try(
    request: Request, change_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Build it and what depends on it in a copy of the lake, and compare with live."""

    def check(root: FilePath, change: Change) -> None:
        if records.outcome(root, change.id) or change.thrown_away_at:
            raise ConflictError("This change is finished. Start a new one.")
        if not words.builds(change):
            raise ConflictError("It only says something about tables, so there is nothing to try.")

    return await _ask_host(request, change_id, "changes.try", check)


@router.post("/changes/{change_id}/live", response_model=HostJob, status_code=202)
async def v1_change_live(
    request: Request, change_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Write its files into the project and build the tables it changes."""

    return await put_live(request, change_id)


async def put_live(request: Request, change_id: str) -> dict[str, Any]:
    """Ask the host to put a change live, when it is ready for that."""

    def check(root: FilePath, change: Change) -> None:
        live.check_ready(root, change, review_required=review_required(root))

    return await _ask_host(request, change_id, "changes.live", check)


@router.post("/changes/{change_id}/undo", response_model=HostJob, status_code=202)
async def v1_change_undo(
    request: Request, change_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Write back what the files said before, and build the tables again."""

    def check(root: FilePath, change: Change) -> None:
        live.check_undo(root, records.outcome(root, change.id), change.id)

    return await _ask_host(request, change_id, "changes.undo", check)


@router.get("/changes/{change_id}/tries/{name}/rows", response_model=TriedRows)
async def v1_change_try_rows(
    request: Request,
    change_id: str,
    name: str,
    env: Environment = Query(),
    table: str = Query(min_length=1, max_length=512),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    """Some rows of one table that a try made different."""
    access_of(request, env).require_read([table])

    def look() -> dict[str, Any]:
        record = _try_of(change_id, name)
        found = sample_try(record, [table], limit=limit).get(table)
        return {
            "table": table,
            "note": None,
            "added": [],
            "removed": [],
            "changed": [],
            **(found or {}),
        }

    try:
        return await asyncio.to_thread(look)
    except PhloConfigError as exc:
        raise BackendUnavailableError(str(exc)) from exc


def _try_of(change_id: str, name: str) -> TryRecord:
    try:
        record = read_record(name)
    except PhloConfigError as exc:
        raise NotFoundError("There is no such try.") from exc
    if record.change != change_id:
        raise NotFoundError("There is no such try.")
    return record


@router.delete("/changes/{change_id}/tries/{name}", response_model=HostJob, status_code=202)
async def v1_change_try_delete(
    request: Request, change_id: str, name: str, env: Environment = Query()
) -> dict[str, Any]:
    """Delete a try's copy before its seven days are over."""
    auth = require_scope(request, _WRITES)
    await asyncio.to_thread(_try_of, change_id, name)
    return await ask_host(auth, "tries.discard", {"name": name})
