"""Say what a table, a job or a metric is, who looks after a table, which domain it is in
and when it is late.

The words go in the project's own files as a change (:mod:`phlo.changes`). When
nobody has to review changes, and the person may put them live, that happens at
once: nothing is built for it. Otherwise the change waits like any other.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from phlo.changes import model_files
from phlo.changes.records import ChangedFile
from phlo.description_files import PlannedFile, WordsFor
from phlo.descriptions import (
    LONGEST_DOMAIN,
    LONGEST_JOB_NAME,
    described,
    plan_job_words,
    plan_words,
)
from phlo.domains import NO_DOMAIN, same_domain
from phlo.exceptions import PhloConfigError
from phlo.semantic import edit as semantic_edit
from phlo.semantic.definitions import Dimension, Measure, Metric
from phlo.semantic.errors import SemanticError
from pydantic import Field, StringConstraints, ValidationError

from phlo_api.api import v1_assets
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1_assets import AssetDetail, v1_asset_detail
from phlo_api.api.v1_changes import (
    ChangeView,
    forget_tables,
    put_live,
    review_required,
    write_change,
)
from phlo_api.api.v1_host_jobs import finished_on_host
from phlo_api.api.v1_jobs import v1_job
from phlo_api.errors import ConflictError, PhloApiError, UnprocessableInputError
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, enforce_http_operation
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 descriptions"])

# One line: it stands in a table's row, and in a file with one line for each column.
Words = Annotated[str, StringConstraints(max_length=2000, strip_whitespace=True)]
# As long as an owner can be elsewhere, such as a data product's.
Owner = Annotated[str, StringConstraints(max_length=160, strip_whitespace=True)]

Domain = Annotated[str, StringConstraints(max_length=LONGEST_DOMAIN, strip_whitespace=True)]


class NewDescriptions(WireModel):
    """What to say about one table. An empty text takes the old one away, and so does 0."""

    asset_id: str = Field(min_length=1, max_length=512)
    description: Words | None = None
    # A team, or a person by the name or email that they sign in with.
    owner: Owner | None = None
    # What it is about, such as Shop. It wins over what phlo makes of its load or its inputs.
    domain: Domain | None = None
    # After how many hours without a load it is late.
    freshness_hours: int | None = Field(default=None, ge=0, le=87_600, strict=True)
    columns: dict[str, Words] = Field(default_factory=dict, max_length=2000)


class NewJobWords(WireModel):
    """What to say about a job. An empty text takes the old one away."""

    # What people call it, such as "Nightly shop load". Its id stays as it is.
    name: (
        Annotated[str, StringConstraints(max_length=LONGEST_JOB_NAME, strip_whitespace=True)] | None
    ) = None
    # What it does and what it is for, in a sentence or two.
    description: Words | None = None


class TurnedOff(WireModel):
    """Which assets to turn off or on: some by their id, or all of a job's."""

    asset_ids: list[str] = Field(default_factory=list, max_length=500)
    job_id: str | None = Field(default=None, min_length=1, max_length=512)
    turned_off: bool = Field(strict=True)


class SemanticWords(WireModel):
    part: semantic_edit.SemanticPart
    name: str = Field(min_length=1, max_length=64)
    # Which semantic model a dimension or a measure is part of.
    model: str | None = Field(default=None, max_length=64)
    description: Words


class NewSemanticDescriptions(WireModel):
    items: list[SemanticWords] = Field(min_length=1, max_length=500)


class NewSemanticMetrics(WireModel):
    """Metrics for one table, written the way ``domains/*/metrics/*.yml`` has them."""

    asset_id: str = Field(min_length=1, max_length=512)
    dimensions: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    measures: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    metrics: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


class SavedDescriptions(WireModel):
    # The change that has them, to undo it or to have it reviewed.
    change: str
    state: Literal["live", "waits_for_review", "waits_for_someone"]


@router.post("/descriptions", response_model=SavedDescriptions)
async def v1_descriptions_save(
    request: Request, body: NewDescriptions, env: Environment = Query()
) -> SavedDescriptions:
    """Say what a table and its columns are, who owns it, its domain and when it is late."""
    table = await _table(request, env, body.asset_id)
    words = _words_for(table, body)
    count = len(body.columns) + (body.description is not None)
    notes = []
    if count:
        notes.append(f"Describe {table.id}" + (f": {count} descriptions" if count > 1 else ""))
    if body.owner is not None:
        notes.append(f"Owner of {table.id}: {body.owner or 'nobody'}")
    if body.domain is not None:
        notes.append(f"Domain of {table.id}: {body.domain or 'as phlo finds it'}")
    if body.freshness_hours is not None:
        hours = f"after {body.freshness_hours} hours" if body.freshness_hours else "no limit"
        notes.append(f"When {table.id} is late: {hours}")
    return await save_files(
        request, env, table.id, ". ".join(notes), lambda root: plan_words(root, [words])
    )


@router.post("/jobs/{job_id}/description", response_model=SavedDescriptions)
async def v1_job_describe(
    request: Request, job_id: str, body: NewJobWords, env: Environment = Query()
) -> SavedDescriptions:
    """Give a job a name that people know, and say what it does.

    It works for every job, also for one that phlo made from a schedule. The new name shows
    everywhere at once. The job's id, its schedule and its past runs stay as they are.
    """
    await enforce_http_operation(request, HTTP_ROUTE_MANIFEST["v1_job"], {"job_id": job_id})
    scoped = Request({**request.scope, "query_string": urlencode({"env": env}).encode()})
    job = await v1_job(scoped, job_id, env)
    if body.name:
        note = f"Name a job: {body.name} (it was {job.name})"
    elif body.name is not None:
        note = f"Take the name off a job: {job.name}"
    else:
        note = f"Say what a job does: {job.name}"
    return await save_files(
        request,
        env,
        "jobs",
        note,
        lambda root: plan_job_words(root, job.id, name=body.name, description=body.description),
    )


@router.post("/turned-off", response_model=SavedDescriptions)
async def v1_turned_off_save(
    request: Request, body: TurnedOff, env: Environment = Query()
) -> SavedDescriptions:
    """Turn assets or a whole job off, so that nothing runs them, or on again."""
    asset_ids = list(dict.fromkeys(body.asset_ids))
    about = body.job_id or (asset_ids[0] if len(asset_ids) == 1 else "assets")
    if bool(asset_ids) == bool(body.job_id):
        raise UnprocessableInputError("Name the assets, or one job.")
    if body.job_id:
        await enforce_http_operation(
            request, HTTP_ROUTE_MANIFEST["v1_job"], {"job_id": body.job_id}
        )
        scoped = Request({**request.scope, "query_string": urlencode({"env": env}).encode()})
        job = await v1_job(scoped, body.job_id, env)
        asset_ids = ["/".join(key) for key in job.selected_assets]
        if not asset_ids:
            raise UnprocessableInputError("This job builds nothing that can be turned off.")
    v1_assets.forget_assets()
    reading = Request({**request.scope, "method": "GET"})
    tables = await asyncio.gather(*(_table(reading, env, asset_id) for asset_id in asset_ids))
    if sources := [table.id for table in tables if table.is_source]:
        raise UnprocessableInputError(f"phlo does not run {sources[0]}, so it is never on.")
    word = "off" if body.turned_off else "on"
    left = [table for table in tables if table.turned_off != body.turned_off]
    if not left:
        raise UnprocessableInputError(f"Already turned {word}.")
    words = [
        WordsFor(table=table.relation or table.id, asset=table.id, turned_off=body.turned_off)
        for table in left
    ]
    names = ", ".join(table.id for table in left)
    return await save_files(
        request,
        env,
        about,
        f"Turn {word} {names}"[:4000],
        lambda root: plan_words(root, words),
    )


@router.post("/semantic/descriptions", response_model=SavedDescriptions)
async def v1_semantic_descriptions_save(
    request: Request, body: NewSemanticDescriptions, env: Environment = Query()
) -> SavedDescriptions:
    """Say what semantic models, their parts and metrics are."""
    words = [
        semantic_edit.Words(part=item.part, name=item.name, model=item.model, text=item.description)
        for item in body.items
    ]
    subject = words[0].name if len(words) == 1 else f"{len(words)} metrics and their parts"
    return await save_files(
        request,
        env,
        "semantic",
        f"Describe {subject}",
        lambda root: semantic_edit.plan_words(root, words),
    )


@router.post("/semantic/metrics", response_model=ChangeView, status_code=201)
async def v1_semantic_metrics_add(
    request: Request, body: NewSemanticMetrics, env: Environment = Query()
) -> dict[str, Any]:
    """Keep new metrics for a table as a change, to look at before it goes live."""
    table = await _table(request, env, body.asset_id)
    if table.relation is None:
        raise UnprocessableInputError(f"{table.id} is not a table.")
    try:
        new = semantic_edit.NewMetrics(
            table=table.relation,
            model=table.id.replace("/", ".").split(".")[-1].lower(),
            description=table.description,
            domain=table.domain,
            dimensions=[Dimension.model_validate(item) for item in body.dimensions],
            measures=[Measure.model_validate(item) for item in body.measures],
            metrics=[Metric.model_validate(item) for item in body.metrics],
        )
    except ValidationError as exc:
        raise UnprocessableInputError(
            str(exc.errors()[0]["msg"]).removeprefix("Value error, ")
        ) from exc
    if not (new.dimensions or new.measures or new.metrics):
        raise UnprocessableInputError("Nothing is different yet.")
    names = ", ".join(metric.name for metric in new.metrics) or table.id
    files = await asyncio.to_thread(_changed, lambda root: [semantic_edit.plan_metrics(root, new)])
    return await write_change(request, "semantic", files, f"Add metrics: {names}"[:4000])


def _words_for(table: AssetDetail, said: NewDescriptions) -> WordsFor:
    if unknown := sorted(
        {name.lower() for name in said.columns} - {column.name.lower() for column in table.columns}
    ):
        raise UnprocessableInputError(f"{table.id} has no column called {unknown[0]}.")
    here = described(project_root(), table.relation, table.id)
    if said.owner == "" and table.owner and not (here and here.owner):
        raise UnprocessableInputError(
            f"{table.id} has its owner, {table.owner}, where the table is defined. "
            "Name another here, or take it out there."
        )
    if said.domain == "" and not (here and here.domain):
        raise UnprocessableInputError(
            f"Nobody set the domain of {table.id}. phlo has it from its load, or from the "
            "tables it is made from. Name another one here."
            if table.domain
            else f"{table.id} has no domain."
        )
    if said.domain and same_domain(said.domain, NO_DOMAIN):
        raise UnprocessableInputError("Leave the domain empty instead.")
    if said.freshness_hours == 0 and not (here and here.freshness_hours):
        raise UnprocessableInputError(
            f"The limit of {table.id} is not set here. Set another one, which then counts."
            if table.freshness_sla_seconds
            else f"{table.id} has no limit."
        )
    if (
        said.description is None
        and said.owner is None
        and said.domain is None
        and said.freshness_hours is None
        and not said.columns
    ):
        raise UnprocessableInputError("Nothing is different yet.")
    return WordsFor(
        table=table.relation or table.id,
        asset=table.id,
        model_file=_model_file(table),
        description=said.description,
        owner=said.owner,
        domain=said.domain,
        freshness_hours=said.freshness_hours,
        columns=said.columns,
    )


async def keep_descriptions(
    request: Request,
    env: Environment,
    several: list[NewDescriptions],
    written_for: Mapping[tuple[str, str | None], str | None],
) -> dict[str, Any]:
    """Keep words for many tables as one change.

    ``written_for`` is what each table, and each column by its name, said when the words were
    written. What someone described since then is not written over.
    """
    # They are checked against the definitions as they are now, which are read once for all.
    v1_assets.forget_assets()
    reading = Request({**request.scope, "method": "GET"})
    tables = await asyncio.gather(*(_table(reading, env, said.asset_id) for said in several))
    words = []
    for said, table in zip(several, tables, strict=True):
        words.append(_words_for(table, said))
        now = {None: table.description, **{item.name: item.description for item in table.columns}}
        for column in [*([None] if said.description is not None else []), *said.columns]:
            if (now.get(column) or None) != (written_for[said.asset_id, column] or None):
                where = f"{column} in {words[-1].table}" if column else words[-1].table
                raise ConflictError(
                    f"Someone described {where} in the meantime. Leave it out here to keep that."
                )
    count = sum(len(one.columns) + (one.description is not None) for one in several)
    files = await asyncio.to_thread(_changed, lambda root: plan_words(root, words))
    about, what = "descriptions", f"{len(words)} tables"
    if len(words) == 1:
        about, what = words[0].asset, words[0].table
    return await write_change(request, about, files, f"Describe {what}: {count} descriptions")


async def _table(request: Request, env: Environment, asset_id: str) -> AssetDetail:
    await enforce_http_operation(
        request, HTTP_ROUTE_MANIFEST["v1_asset_detail"], {"asset_id": asset_id}
    )
    scoped = Request({**request.scope, "query_string": urlencode({"env": env}).encode()})
    return await v1_asset_detail(scoped, asset_id, env)


def _model_file(table: AssetDetail) -> str | None:
    if table.transform is None or not table.transform.path:
        return None
    root = project_root().resolve()
    path = Path(table.transform.workspace or root, table.transform.path).resolve()
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else None


def _changed(plan: Callable[[Path], list[PlannedFile]]) -> list[ChangedFile]:
    """The planned files beside what they say now."""
    root = project_root()
    try:
        files = [
            ChangedFile(
                path=file.path, before=model_files.read(root, file.path), content=file.content
            )
            for file in plan(root)
        ]
    except PhloConfigError as exc:
        raise UnprocessableInputError(" ".join([f"{exc.message}.", *exc.suggestions])) from exc
    except SemanticError as exc:
        raise UnprocessableInputError(str(exc)) from exc
    files = [file for file in files if file.before != file.content]
    if not files:
        raise UnprocessableInputError("Nothing is different yet.")
    return files


async def save_files(
    request: Request,
    env: Environment,
    about: str,
    note: str,
    plan: Callable[[Path], list[PlannedFile]],
) -> SavedDescriptions:
    files = await asyncio.to_thread(_changed, plan)
    change = (await write_change(request, about, files, note))["id"]
    if await asyncio.to_thread(review_required, project_root()):
        return SavedDescriptions(change=change, state="waits_for_review")
    try:
        await enforce_http_operation(request, HTTP_ROUTE_MANIFEST["v1_change_live"], {"env": env})
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return SavedDescriptions(change=change, state="waits_for_someone")
    try:
        job = await put_live(request, change)
        done = await finished_on_host(
            job["id"], then=f"It is change {change}.", code="descriptions_wait"
        )
    except PhloApiError as exc:
        exc.message = f"{exc.message} Nothing is lost: it is kept as change {change}."
        raise
    if done.state != "done":
        raise ConflictError(
            f"{done.said or 'The files could not be written.'} It is kept as change {change}."
        )
    forget_tables()
    return SavedDescriptions(change=change, state="live")
