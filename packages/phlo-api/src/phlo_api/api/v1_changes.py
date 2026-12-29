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
import re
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
from phlo.changes.records import Change, ChangedFile, LeftOut, Outcome, PutLive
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
    # The model it belongs to.
    model: str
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


class OneLineFix(WireModel):
    """The model's file with the column that it most likely means."""

    path: str
    content: str
    column: str
    use: str


class TriedAsset(WireModel):
    key: str
    status: str
    duration_seconds: float | None
    error: str | None
    # The error in a few plain words.
    reason: str | None
    failed_checks: list[str]
    fix: OneLineFix | None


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


class HostStep(WireModel):
    """One thing the host did, or one table that it built."""

    name: str
    seconds: float
    failed: bool
    said: str


class LiveStep(WireModel):
    by: str
    at: datetime
    assets: list[str]
    left_out: list[str]
    steps: list[HostStep]
    tables: list[HostStep]
    build: Literal["running", "done", "failed"]
    said: str | None
    commit: str | None


class ModelInChange(WireModel):
    model: str
    new: bool
    # Its table can hold something else, and is not only described anew.
    builds: bool
    added: int
    removed: int
    # It went live with the change and was undone alone.
    undone: bool


class LeftOutModel(WireModel):
    model: str
    new: bool
    note: str
    # The model's own file, for a page to show.
    sql: str
    added: int
    removed: int


class ChangeSummary(WireModel):
    id: str
    model: str
    models: list[ModelInChange]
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
    # What was taken out of it, or never ticked. It can come back.
    left_out: list[LeftOutModel]
    asked: ReviewAsked | None
    decision: ReviewDecision | None
    comments: list[ChangeComment]
    tries: list[ChangeTry]
    live: LiveStep | None
    undone: LiveStep | None
    # Models that were undone while the rest stayed live.
    undone_models: dict[str, LiveStep]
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
    also: list[NewText] = Field(default_factory=list, max_length=records.MAX_MODELS - 1)
    note: str = Field(default="", max_length=4000)
    # A change that is still open, to put them in. None starts one.
    into: str | None = Field(default=None, max_length=120)


class NewModelText(WireModel):
    """A query that becomes a model of its own."""

    name: str = Field(pattern=r"^[a-z_][a-z0-9_]{0,63}$")
    sql: _Text = Field(min_length=1, pattern=r"\S")
    # What it is for: also the model's description.
    note: str = Field(default="", max_length=4000)
    # What its columns are, by name.
    columns: dict[str, str] = Field(default_factory=dict, max_length=500)


class NewModel(NewModelText):
    # Where it comes from, for the model's description.
    origin: str | None = Field(default=None, max_length=256, pattern=r"^[^\r\n{}]*$")
    # Other new models that are tried and put live with it.
    also: list[NewModelText] = Field(default_factory=list, max_length=records.MAX_MODELS - 1)
    # What was suggested beside them and not picked. It is kept with the change, left out.
    left_out: list[NewModelText] = Field(default_factory=list, max_length=records.MAX_MODELS)
    # A change that is still open, to put them in. None starts one.
    into: str | None = Field(default=None, max_length=120)


class LeaveOut(WireModel):
    model: ModelId
    # The text that was seen.
    digest: str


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


def _added_removed(files: Sequence[ChangedFile]) -> dict[str, int]:
    counts = [_lines(file) for file in files]
    return {
        "added": sum(added for added, _ in counts),
        "removed": sum(removed for _, removed in counts),
    }


def _all_new(files: Sequence[ChangedFile]) -> bool:
    return all(file.before is None for file in files)


def _models_in(change: Change, outcome: Outcome | None) -> list[dict[str, Any]]:
    building = words.models_to_build(change)
    undone = outcome.undone_models if outcome else {}
    return [
        {
            "model": model,
            "new": _all_new(files) and model in building,
            "builds": model in building,
            **_added_removed(files),
            "undone": model in undone,
        }
        for model in change.models
        for files in [change.files_of(model)]
    ]


def _left_out(item: LeftOut) -> dict[str, Any]:
    own = next((file for file in item.files if file.path.endswith(".sql")), item.files[0])
    return {
        "model": item.model,
        "new": _all_new(item.files),
        "note": item.note,
        "sql": own.content,
        **_added_removed(item.files),
    }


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
    models = _models_in(change, outcome)
    builds = any(model["builds"] for model in models)
    now = next((item for item in tries if item.digest == change.digest), None)
    return {
        **change.model_dump(include={"id", "model", "note", "by", "created_at", "updated_at"}),
        "models": models,
        "mine": change.by == person,
        "state": records.state_of(change, outcome),
        "files": len(change.files),
        "new_model": _all_new(change.files) and builds,
        "builds": builds,
        **_added_removed(change.files),
        "tried": now.status if now else None,
        "live_at": outcome.live.at if outcome else None,
    }


def _tries(change_id: str) -> list[TryRecord]:
    return [item for item in list_records() if item.change == change_id]


def _reason(asset: dict[str, Any]) -> str:
    cause = Cause(step=asset["key"], stage=None, error_type=None, message=asset["error"])
    return reason_for(cause, [asset["key"]]).title


def _fix(change: Change, asset: dict[str, Any]) -> dict[str, Any] | None:
    """The model with the column that it most likely means, as text to look at first."""
    instead = asset.get("instead")  # tries from before phlo looked for one have none
    if not instead:
        return None
    named = re.compile(rf"\b{re.escape(instead['column'])}\b", re.IGNORECASE)
    for model in change.models:
        if short_name(model) != short_name(asset["key"]):
            continue
        for file in change.files_of(model):
            if file.path.endswith(".sql") and named.search(file.content):
                content = named.sub(lambda _: instead["use"], file.content)
                return {"path": file.path, "content": content, **instead}
    return None


def _try_view(record: TryRecord, change: Change) -> dict[str, Any]:
    said = record.to_dict()
    current = record.digest == change.digest
    return {
        **{key: said[key] for key in ("name", "status", "partition", "error", "warnings")},
        "created_at": record.created_at,
        "expires_at": record.expires_at,
        "current": current,
        "left_out": record.not_run,
        "assets": [
            {
                **{key: value for key, value in asset.items() if key != "instead"},
                "reason": _reason(asset) if asset["error"] else None,
                "fix": _fix(change, asset) if current else None,
            }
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
        contents.append(
            {
                **file.model_dump(),
                "model": file.model or change.model,
                "added": added,
                "removed": removed,
                "moved": moved,
            }
        )
    decision = change.decision
    return {
        **summary,
        "digest": change.digest,
        "contents": contents,
        "left_out": [_left_out(item) for item in change.left_out],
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
        "undone_models": {
            model: _step(step, job)
            for model, step in (outcome.undone_models if outcome else {}).items()
        },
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


def _is_for(change: Change, model: str) -> bool:
    """A new model gets its full name from the provider once it is in the project."""
    return any(
        model == own or (short_name(model) == short_name(own) and _all_new(change.files_of(own)))
        for own in change.models
    )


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
        payload={"models": change.models, "digest": change.digest, **said},
    )


def _refuse_too_much(files: Sequence[ChangedFile], left_out: Sequence[LeftOut]) -> None:
    """Refuse more than a change's record can hold: it could not be read again.

    What it left out is in the same record.
    """
    files = [*files, *(file for item in left_out for file in item.files)]
    text = sum(len((file.before or "").encode()) + len(file.content.encode()) for file in files)
    if len(files) > records.MAX_FILES or text > records.MAX_TEXT:
        raise UnprocessableInputError("This is too much for one change. Make several of it.")


async def write_change(
    request: Request,
    model: str,
    files: list[ChangedFile],
    note: str,
    also: Sequence[str] = (),
    left_out: Sequence[LeftOut] = (),
    into: str | None = None,
) -> dict[str, Any]:
    """Keep a change to the project's files. The files themselves stay as they are.

    ``into`` is a change that is still open, which then holds these models too.
    """
    if into is not None:
        return await _add(request, into, [model, *also], files, note, left_out)
    auth, person = require_scope(request, _WRITES), _person(request)
    enforce_rate_limit(auth["subject"], "changes.write")
    root = project_root()
    _refuse_too_much(files, left_out)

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
            left_out=list(left_out),
        )
        records.write(root, change)
        _audit(auth, "write", change)
        return _view(root, change, person)

    async with _LOCK:
        return await asyncio.to_thread(write)


async def _add(
    request: Request,
    change_id: str,
    models: list[str],
    files: list[ChangedFile],
    note: str,
    left_out: Sequence[LeftOut],
) -> dict[str, Any]:
    root = project_root()

    def alter(change: Change, _: str) -> None:
        for file in files:
            try:
                model_files.checked_path(root, file.path)
            except PhloConfigError as exc:
                raise UnprocessableInputError(_said(exc)) from exc
        _put_in(change, models, files)
        if len(models) == 1:
            _say_of(change, models[0], note)
        elif note.strip():
            change.note = f"{change.note}\n{note.strip()}".strip()[:4000]
        now_in = set(change.models)
        kept = [item for item in change.left_out if item.model not in now_in]
        known = now_in | {item.model for item in kept}
        fresh = [item for item in left_out if item.model not in known]
        # What was there already is never pushed out by what is new.
        change.left_out = [*kept, *fresh][: records.MAX_MODELS]
        _refuse_too_much(change.files, change.left_out)

    return await _altered(request, change_id, "add", alter)


def _put_in(change: Change, models: list[str], files: list[ChangedFile]) -> None:
    """Add models to a change, or refuse when it has one of them already."""
    short = {short_name(model) for model in change.models}
    if twice := [model for model in models if short_name(model) in short]:
        raise ConflictError(f"{twice[0]} is in {change.id} already.")
    if both := {file.path for file in change.files} & {file.path for file in files}:
        raise ConflictError(f"{min(both)} is in {change.id} already.")
    if len(change.models) + len(models) > records.MAX_MODELS:
        raise UnprocessableInputError(f"A change can hold {records.MAX_MODELS} models.")
    _name_files(change)
    _refuse_too_much([*change.files, *files], change.left_out)
    change.also = [*change.also, *models]
    change.files = [*change.files, *files]


def _say_of(change: Change, model: str, note: str) -> None:
    """Write in the change's note what one of its several models is for."""
    if said := " ".join(note.split()):
        change.note = f"{change.note}\n{model}: {said}".strip()[:4000]


def _name_files(change: Change) -> None:
    """Say of each file which model it belongs to, before the change's first one can differ."""
    for file in change.files:
        file.model = file.model or change.model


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
        files.append(
            ChangedFile(
                path=source["path"], before=source["sql"], content=text.sql, model=text.model
            )
        )
    also = [text.model for text in body.also]
    return await write_change(request, body.model, files, body.note, also, into=body.into)


@router.post("/changes/new-model", response_model=ChangeView, status_code=201)
async def v1_change_new_model(
    request: Request, body: NewModel, env: Environment = Query()
) -> dict[str, Any]:
    """Keep queries as new models. Their tables are made when the change goes live.

    What is left out is kept too, but for a query that cannot be a model.
    """
    root = project_root()
    picked = [body, *body.also]
    names = [item.name for item in [*picked, *body.left_out]]
    if len(set(names)) != len(names):
        raise UnprocessableInputError("Each model needs a name of its own.")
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

    def plan(item: NewModelText) -> list[ChangedFile]:
        planned = promotion.plan(
            root,
            origin=body.origin or "a query",
            sql=item.sql,
            model=item.name,
            catalog=catalog,
            dialect=engine.sql_dialect,
            about=item.note.strip(),
            columns=item.columns,
        )
        if any(file.exists for file in planned):
            raise ModelPromotionConflict(f"There is a model called {item.name} already.")
        return [
            ChangedFile(path=file.path, before=None, content=file.content, model=item.name)
            for file in planned
        ]

    files: list[ChangedFile] = []
    for item in picked:
        # Which of several it is about, as the page has a field for each.
        about = f"{item.name}: " if body.also else ""
        try:
            files += await asyncio.to_thread(plan, item)
        except ModelPromotionInvalid as exc:
            raise UnprocessableInputError(f"{about}{exc}") from exc
        except ModelPromotionConflict as exc:
            raise ConflictError(str(exc)) from exc
    left_out = []
    for item in body.left_out:
        try:
            own = await asyncio.to_thread(plan, item)
        except (ModelPromotionInvalid, ModelPromotionConflict):
            continue
        left_out.append(LeftOut(model=item.name, note=item.note.strip(), files=own))
    note = body.note
    if body.also:
        note = "\n".join(
            f"{item.name}: {item.note.strip()}" for item in picked if item.note.strip()
        )
    return await write_change(
        request,
        body.name,
        files,
        note[:4000],
        [item.name for item in body.also],
        left_out,
        body.into,
    )


async def _altered(
    request: Request,
    change_id: str,
    what: str,
    alter: Any,
    *,
    when_finished: bool = False,
    **said: Any,
) -> dict[str, Any]:
    """Change what is written about a change, one at a time."""
    auth, person = require_scope(request, _WRITES), _person(request)
    enforce_rate_limit(auth["subject"], "changes.write")
    root = project_root()

    def write() -> dict[str, Any]:
        change = _found(root, change_id)
        if not when_finished and _is_finished(root, change):
            raise ConflictError("This change is finished. Start a new one.")
        alter(change, person)
        change.updated_at = records.now()
        records.write(root, change)
        _audit(auth, what, change, **said)
        return _view(root, change, person)

    async with _LOCK:
        return await asyncio.to_thread(write)


def _is_finished(root: FilePath, change: Change) -> bool:
    return records.outcome(root, change.id) is not None or change.thrown_away_at is not None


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
        _refuse_too_much(change.files, change.left_out)
        if body.note is not None:
            change.note = body.note.strip()

    return await _altered(request, change_id, "edit", alter)


@router.post("/changes/{change_id}/leave-out", response_model=ChangeView)
async def v1_change_leave_out(
    request: Request, change_id: str, body: LeaveOut, env: Environment = Query()
) -> dict[str, Any]:
    """Take one model out of a change. It is kept beside it and can come back."""

    def alter(change: Change, _: str) -> None:
        _same_text(change, body.digest)
        if body.model not in change.models:
            raise NotFoundError(f"{body.model} is not in this change.")
        if not change.also:
            raise ConflictError("It is the only model in this change. Throw the change away.")
        if len(change.left_out) >= records.MAX_MODELS:
            raise UnprocessableInputError("Delete something that is left out first.")
        _name_files(change)
        files = change.files_of(body.model)
        change.files = [file for file in change.files if file not in files]
        change.model, *change.also = [name for name in change.models if name != body.model]
        start = f"{body.model}: "
        lines = change.note.splitlines()
        about = next((line.removeprefix(start) for line in lines if line.startswith(start)), "")
        change.note = "\n".join(line for line in lines if not line.startswith(start))
        change.left_out = [*change.left_out, LeftOut(model=body.model, note=about, files=files)]

    return await _altered(request, change_id, "leave_out", alter, model=body.model)


def _take_out(change: Change, model: str) -> LeftOut:
    found = next((item for item in change.left_out if item.model == model), None)
    if found is None:
        raise NotFoundError(f"{model} is not among what this change left out.")
    change.left_out = [item for item in change.left_out if item is not found]
    return found


@router.post("/changes/{change_id}/left-out/{model:path}", response_model=ChangeView)
async def v1_change_take_back(
    request: Request, change_id: str, model: ModelId, env: Environment = Query()
) -> dict[str, Any]:
    """Put a model that was left out back in, or start a change with it when this one is finished."""
    root = project_root()
    finished = await asyncio.to_thread(lambda: _is_finished(root, _found(root, change_id)))
    if not finished:

        def back(change: Change, _: str) -> None:
            item = _take_out(change, model)
            _put_in(change, [item.model], item.files)
            _say_of(change, item.model, item.note)

        return await _altered(request, change_id, "take_back", back, model=model)

    # The new change is there before the old one lets go of it.
    held = await asyncio.to_thread(lambda: _take_out(_found(root, change_id), model))
    started = await write_change(request, held.model, held.files, held.note)
    await _altered(
        request, change_id, "drop", lambda change, _: _take_out(change, model), when_finished=True
    )
    return started


@router.delete("/changes/{change_id}/left-out/{model:path}", response_model=ChangeView)
async def v1_change_left_out_delete(
    request: Request, change_id: str, model: ModelId, env: Environment = Query()
) -> dict[str, Any]:
    """Delete a model that was left out. Nothing in the project moves."""
    return await _altered(
        request,
        change_id,
        "drop",
        lambda change, _: _take_out(change, model),
        when_finished=True,
        model=model,
    )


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

    def ready() -> None:
        change = _found(root, change_id)
        job = _job_of(root, change_id)
        if job is not None and job.state not in store.OVER:
            raise ConflictError("The host is still busy with this change.")
        try:
            check(root, change)
        except PhloConfigError as exc:
            raise ConflictError(_said(exc)) from exc

    await asyncio.to_thread(ready)
    return await ask_host(auth, kind, {"change": change_id, **details})


@router.post("/changes/{change_id}/try", response_model=HostJob, status_code=202)
async def v1_change_try(
    request: Request, change_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Build it and what depends on it in a copy of the lakehouse, and compare with live."""

    def check(root: FilePath, change: Change) -> None:
        if _is_finished(root, change):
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
    request: Request,
    change_id: str,
    env: Environment = Query(),
    model: ModelId | None = Query(default=None),
) -> dict[str, Any]:
    """Write back what the files said before, and build the tables again.

    With ``model``, only that one is undone and the rest of the change stays live.
    """

    def check(root: FilePath, change: Change) -> None:
        live.check_undo(root, records.outcome(root, change.id), change.id, model)

    details = {"model": model} if model else {}
    return await _ask_host(request, change_id, "changes.undo", check, **details)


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
