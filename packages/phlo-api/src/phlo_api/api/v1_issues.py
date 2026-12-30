"""Issues for what is not solved in phlo: a problem that others have to fix, or a wish.

An installed package makes them where the team keeps its work. phlo remembers the address
of a problem's issue, and nothing about it afterwards.
"""

from __future__ import annotations

from typing import Any

from anyio.to_thread import run_sync
from fastapi import APIRouter, Query, Request
from phlo.capabilities.issue_trackers import MadeIssue
from phlo.config.project import project_timezone
from pydantic import Field

from phlo_api.activity import NO_DOMAIN, inventory
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _target
from phlo_api.api.v1_problems import (
    IdempotencyKey,
    Issue,
    ProblemDetail,
    _answer,
    _tables,
)
from phlo_api.database import actor_of, keep_result, replayed, transaction
from phlo_api.errors import ConflictError, NotFoundError, UnprocessableInputError
from phlo_api.problems import issues, store
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 issues"])
_ENV = frozenset({"env"})


class Tracker(WireModel):
    """Where issues can be made."""

    name: str
    # What people call it, such as GitHub Issues.
    title: str
    # Who can read an issue there.
    readers: str
    # What it still needs before it can make issues, and the secrets that are missing.
    needs: str | None
    missing_secrets: list[str]


class TrackerList(WireModel):
    env: Environment
    items: list[Tracker]


class Place(WireModel):
    id: str
    label: str


class PlaceList(WireModel):
    env: Environment
    tracker: str
    # The usual one first.
    items: list[Place]


class IssueDraft(WireModel):
    """What phlo would write about a problem. Whoever makes the issue changes it as they like."""

    env: Environment
    problem_id: str
    title: str
    text: str
    # What it gives away to whoever reads the issue.
    holds: str


class IssueInput(WireModel):
    tracker: str = Field(min_length=1, max_length=100, description="The name of the tracker.")
    place: str = Field(
        min_length=1, max_length=512, description="The id of the repository or project it goes to."
    )
    title: str = Field(min_length=1, max_length=250)
    text: str = Field(
        default="", max_length=50_000, description="What it says, in Markdown. Others read it."
    )


class WishInput(IssueInput):
    asset_id: str = Field(
        min_length=1, max_length=512, description="The table that it is about. The issue names it."
    )


@router.get("/issue-trackers", response_model=TrackerList)
def v1_issue_trackers(request: Request, env: Environment = Query()) -> TrackerList:
    """List the issue trackers that the project's packages bring, with what each still needs."""
    actor_of(request)
    root = project_root()
    items = []
    for name, tracker in issues.trackers().items():
        needs = tracker.setup(root)
        items.append(
            Tracker(
                name=name,
                title=tracker.title,
                readers=tracker.readers,
                needs=needs.message if needs else None,
                missing_secrets=list(needs.secrets) if needs else [],
            )
        )
    return TrackerList(env=env, items=items)


@router.get("/issue-trackers/{tracker}/places", response_model=PlaceList)
def v1_issue_places(request: Request, tracker: str, env: Environment = Query()) -> PlaceList:
    """List the repositories or projects that issues can go to, the usual one first."""
    actor_of(request)
    return PlaceList(
        env=env,
        tracker=tracker,
        items=[Place(id=one.id, label=one.label) for one in issues.places(tracker)],
    )


@router.get("/problems/{problem_id}/issue", response_model=IssueDraft)
async def v1_problem_issue_draft(
    request: Request, problem_id: str, env: Environment = Query()
) -> IssueDraft:
    """Write what an issue about a problem could say, to be read before it is made."""
    actor_of(request)
    tables = await _tables(request, env)

    def write() -> IssueDraft:
        with transaction() as connection, connection.cursor() as cur:
            problem = store.one(cur, env, problem_id)
        domains = {tables[one].domain for one in problem.asset_ids if one in tables} - {NO_DOMAIN}
        return IssueDraft(
            env=env,
            problem_id=problem_id,
            title=problem.title,
            text=issues.draft(problem, sorted(domains), project_timezone(project_root())),
            holds=issues.holds(problem),
        )

    return await run_sync(write)


@router.post("/problems/{problem_id}/issue", response_model=ProblemDetail, status_code=201)
async def v1_problem_issue_create(
    request: Request,
    problem_id: str,
    body: IssueInput,
    key: IdempotencyKey,
    env: Environment = Query(),
) -> ProblemDetail:
    """Make an issue about a problem, so that people outside phlo can follow it."""
    actor = actor_of(request)
    title = _title(body.title)

    def make() -> None:
        with transaction() as connection, connection.cursor() as cur:
            # The tracker can take a while, and the problem itself stays free for others.
            cur.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", (f"issue:{problem_id}",))
            if not cur.fetchone()[0]:
                raise ConflictError("Somebody is making an issue for it right now.")
            target, given = f"problem:{problem_id}:issue", body.model_dump(mode="json")
            if replayed(cur, env, request, target, key, given) is not None:
                return
            problem = store.one(cur, env, problem_id)
            if problem.issue:
                raise ConflictError(f"It has an issue already: {problem.issue['label']}.")
            if problem.ended_at is not None:
                raise ConflictError("It is over already.")
            made = issues.create(body.tracker, body.place, title, body.text)
            store.set_issue(cur, env, problem_id, _kept(body.tracker, made))
            store.note_event(cur, env, problem_id, actor, "issue", {"url": made.url})
            keep_result(cur, env, actor, target, key, {"problem_id": problem_id})

    await run_sync(make)
    return await _answer(request, env, problem_id)


@router.post("/issues", response_model=Issue, status_code=201)
async def v1_issue_create(
    request: Request, body: WishInput, key: IdempotencyKey, env: Environment = Query()
) -> Issue:
    """Ask for something new about a table, such as a column or a report, in an issue."""
    actor = actor_of(request)
    title = _title(body.title)
    tables = await inventory(request, env, _target(request, env, allowed_query=_ENV), _ENV)
    if body.asset_id not in tables:
        raise NotFoundError("Table was not found.")

    def make() -> dict[str, Any]:
        with transaction() as connection, connection.cursor() as cur:
            given = body.model_dump(mode="json")
            if done := replayed(cur, env, request, "issue", key, given):
                return done
            text = issues.about_table(body.text, body.asset_id)
            kept = _kept(body.tracker, issues.create(body.tracker, body.place, title, text))
            keep_result(cur, env, actor, "issue", key, kept)
            return kept

    return Issue.model_validate(await run_sync(make))


def _title(words: str) -> str:
    title = " ".join(words.split())
    if not title:
        raise UnprocessableInputError("The issue needs a title.")
    return title


def _kept(tracker: str, made: MadeIssue) -> dict[str, Any]:
    title = issues.trackers()[tracker].title
    return {"tracker": title, "label": made.label, "url": made.url}
