"""What needs someone, and what people do about it.

phlo finds loads that fail, checks that fail and tables that are late, and closes them itself.
Anyone who can read a table can report what phlo cannot see. Every problem has who is on it,
notes for whoever looks next, and the schedules that wait until it is over.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Annotated, Any, Literal

from anyio.to_thread import run_sync
from fastapi import APIRouter, Header, Query, Request
from phlo.alerts import AlertDeliveryError, AlertEvent, AlertsConfigError, deliver
from phlo.compliance.signatures.types import SignatureMeaning, SignatureRequest
from phlo.identity.authority import IdentityAuthority
from phlo.logging import get_logger
from phlo.security import is_regulated
from pydantic import AwareDatetime, Field

from phlo_api.activity import NO_DOMAIN, Table, inventory
from phlo_api.api.authentication import FLO
from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.api.v1 import _target
from phlo_api.assistant.abilities import has_scope
from phlo_api.database import (
    actor_of,
    decode_cursor,
    encode_cursor,
    keep_result,
    own_names,
    replayed,
    transaction,
)
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    ConflictError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.problems import again, changes, pauses, store, watching
from phlo_api.problems.finding import Found, Kind
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 problems"], lifespan=watching.lifespan)

_ENV = frozenset({"env"})
_LIST = frozenset({"env", "state", "asset", "kind", "reason", "limit", "after"})
_LISTED_TABLES = 5
_LISTED_CHANGES = 20
_LONGEST_LINES = 4000
_CHANGES = frozenset({"env", "when", "lines", "asset"})
_CHANGED_TABLES = 50
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]


class Person(WireModel):
    id: str
    name: str
    you: bool


class ProblemNote(WireModel):
    id: str
    by: Person
    # An assistant wrote it for them.
    by_assistant: bool
    at: AwareDatetime
    text: str


class Issue(WireModel):
    """Where it is followed outside phlo."""

    tracker: str
    # What the tracker calls it, such as #482.
    label: str
    url: str


class Source(WireModel):
    """Where something can be seen."""

    # A run, a table, a file of the project, an earlier problem, a commit, or a query.
    kind: Literal["run", "table", "file", "problem", "change", "query"]
    # Its id, name or path. For a query, its SQL.
    of: str = Field(min_length=1, max_length=20_000)


class Evidence(WireModel):
    says: str = Field(min_length=1, max_length=1000)
    source: Source | None = None


class Finding(WireModel):
    """What Flo, an agent or a person found out about a problem."""

    by: Person
    at: AwareDatetime
    headline: str
    why: str
    evidence: list[Evidence]
    # What only a person can say, such as a new address. Empty when nothing is missing.
    needs: str
    # What it asked to do about it, by the ids of those requests.
    requests: list[str]
    from_assistant: bool
    # The question to Flo behind it, for the person who asked it.
    ask: str | None
    # It rests on rows, which not everyone may see, so only you see it.
    only_you: bool


class Problem(WireModel):
    """One time that something was wrong."""

    id: str
    # Loads that fail, a check that fails, a table that is late, or what a person reported.
    kind: Kind
    title: str
    says: str
    # The reason that its loads fail for, as the pages about failures name it.
    reason_id: str | None
    # The check that fails, how many rows fail it and of how many, and in how many loads.
    check: str | None
    failed_rows: int | None
    all_rows: int | None
    times: int | None
    # When a table that is late should have been there, and what it shows data from.
    due_at: AwareDatetime | None
    updated_at: AwareDatetime | None
    # A few of the tables that it is about, how many there are, and their domains.
    tables: list[str]
    table_count: int = Field(ge=0)
    domains: list[str]
    run_id: str | None
    began_at: AwareDatetime
    reporter: Person | None
    taker: Person | None
    taken_at: AwareDatetime | None
    # When it was over, who said so where phlo did not see it itself, and what it was.
    ended_at: AwareDatetime | None
    ended_by: Person | None
    solved: str | None
    issue: Issue | None
    notes: int = Field(ge=0)
    paused: int = Field(ge=0)
    # Whether you hear when it is over.
    watching: bool


class ProblemPage(WireModel):
    env: Environment
    # When phlo last looked at what is wrong.
    observed_at: AwareDatetime | None
    items: list[Problem]
    next_cursor: str | None


class EarlierProblem(WireModel):
    """An earlier time that the same thing was wrong, with what people wrote then."""

    id: str
    began_at: AwareDatetime
    ended_at: AwareDatetime | None
    taker: Person | None
    solved: str | None
    notes: list[ProblemNote]


class PausedSchedule(WireModel):
    schedule_id: str
    by: Person
    at: AwareDatetime
    # Why phlo could not pause or start it.
    error: str | None


class ProblemDetail(Problem):
    env: Environment
    all_tables: list[str]
    # Who looks after its table, where that is one person or team.
    owner: str | None
    all_notes: list[ProblemNote]
    paused_schedules: list[PausedSchedule]
    earlier: list[EarlierProblem]
    # Closing it takes a signature. What to sign it as is then in ``version``.
    signature_needed: bool
    version: str
    finding: Finding | None
    # The rows that fail its check, as SQL. None for a check that only a load can run.
    check_sql: str | None = None


class WaitingSchedule(WireModel):
    """A schedule that builds from what the problem holds up."""

    schedule_id: str
    job_id: str
    running: bool
    next_at: AwareDatetime | None
    tables: list[str]


class WaitingSchedules(WireModel):
    env: Environment
    problem_id: str
    items: list[WaitingSchedule]


class CodeChange(WireModel):
    """A change to a file that makes or describes a table."""

    commit: str
    at: AwareDatetime
    by: str
    # What whoever made it wrote about it.
    about: str
    path: str
    asset_id: str
    # The lines that it took out and put in, when they are asked for.
    lines: str | None = None


class CodeChanges(WireModel):
    env: Environment
    items: list[CodeChange]


class ChangesBefore(WireModel):
    env: Environment
    problem_id: str
    items: list[CodeChange]


class PeoplePage(WireModel):
    env: Environment
    items: list[Person]


class ReportInput(WireModel):
    asset_id: str = Field(min_length=1, max_length=512)
    title: str = Field(min_length=1, max_length=200, description="What is wrong, in one line.")
    says: str = Field(default="", max_length=10_000, description="What you saw.")
    facts: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        default_factory=list,
        max_length=10,
        description="What an assistant looked up about it. They become a note.",
    )


class TakeInput(WireModel):
    to: str | None = Field(
        default=None,
        min_length=1,
        max_length=320,
        description="The id of who takes it over. Leave it out to take it yourself.",
    )
    instead_of: str | None = Field(
        default=None,
        max_length=320,
        description="The id of who is on it now, as you saw it. Leave it out when nobody is.",
    )


class NoteInput(WireModel):
    text: str = Field(min_length=1, max_length=10_000)
    by_assistant: bool = Field(
        default=False, description="Whether an assistant wrote it, and not the person."
    )


class FindingInput(WireModel):
    headline: str = Field(
        min_length=1, max_length=300, description="What the problem is, in one sentence."
    )
    why: str = Field(default="", max_length=4000, description="Why, in a few short sentences.")
    evidence: list[Evidence] = Field(
        default_factory=list, max_length=10, description="What that rests on."
    )
    needs: str = Field(
        default="", max_length=300, description="What only a person can say, or nothing."
    )
    requests: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="The ids of the action requests that would put it right.",
    )
    ask: str | None = Field(
        default=None, max_length=64, description="The question to Flo that this answers."
    )
    only_me: bool = Field(
        default=False, description="Keep it to yourself, for example because it has rows in it."
    )


class WatchInput(WireModel):
    watching: bool = True


class PauseInput(WireModel):
    schedule_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=500,
        description="Which of the schedules that build from it. Leave it out for all of them.",
    )


class SolveInput(WireModel):
    what_it_was: str = Field(default="", max_length=10_000)
    signature_id: str | None = Field(default=None, min_length=1, max_length=100)


# -- putting it into words -----------------------------------------------------------------------


class _People:
    """The people that a page names, as whoever reads it knows them."""

    def __init__(self, cur: Any, request: Request, ids: Iterable[str | None]) -> None:
        self._names = store.names_of(cur, ids)
        self._you = set(own_names(request))
        # What Flo looked into by itself belongs to everyone who may change the project.
        self._may_change = has_scope(request, "project:write")

    def __call__(self, subject: str | None) -> Person | None:
        return None if subject is None else self.of(subject)

    def owns(self, subject: str) -> bool:
        return subject in self._you or (subject == FLO and self._may_change)

    def of(self, subject: str) -> Person:
        name = self._names.get(subject, subject)
        return Person(id=subject, name=name, you=subject in self._you)


Tables = Mapping[str, Table]


def _moment(kept: str | None) -> datetime | None:
    return None if kept is None else datetime.fromisoformat(kept)


def _issue(kept: Mapping[str, Any] | None) -> Issue | None:
    if kept is None:
        return None
    return Issue.model_validate({name: kept[name] for name in Issue.model_fields if name in kept})


def _problem(
    problem: store.Problem,
    tables: Tables,
    who: _People,
    *,
    notes: int,
    paused: int,
    watched: bool,
) -> Problem:
    facts = problem.facts
    return Problem(
        id=problem.problem_id,
        kind=problem.kind,
        title=problem.title,
        says=problem.says,
        reason_id=problem.about if problem.kind == "load" else None,
        check=facts.get("check"),
        failed_rows=facts.get("failed_rows"),
        all_rows=facts.get("all_rows"),
        times=facts.get("times"),
        due_at=_moment(facts.get("due_at")),
        updated_at=_moment(facts.get("updated_at")),
        tables=problem.asset_ids[:_LISTED_TABLES],
        table_count=len(problem.asset_ids),
        domains=sorted(
            {tables[one].domain if one in tables else NO_DOMAIN for one in problem.asset_ids}
        ),
        run_id=problem.run_id,
        began_at=problem.began_at,
        reporter=who(problem.reporter),
        taker=who(problem.taker),
        taken_at=problem.taken_at,
        ended_at=problem.ended_at,
        ended_by=who(problem.ended_by),
        solved=problem.solved,
        issue=_issue(problem.issue),
        notes=notes,
        paused=paused,
        watching=watched,
    )


def _note(note: store.Note, who: _People) -> ProblemNote:
    return ProblemNote(
        id=note.note_id,
        by=who.of(note.author),
        by_assistant=note.by_assistant,
        at=note.created_at,
        text=note.text,
    )


def _finding(kept: dict[str, Any] | None, who: _People) -> Finding | None:
    """What was found, for those who may see it."""
    if kept is None:
        return None
    by = who.of(kept["by"])
    yours = who.owns(by.id)
    if kept["only_me"] and not yours:
        return None
    return Finding(
        by=by,
        at=datetime.fromisoformat(kept["at"]),
        headline=kept["headline"],
        why=kept["why"],
        evidence=[Evidence.model_validate(one) for one in kept["evidence"]],
        needs=kept["needs"],
        requests=kept["requests"],
        from_assistant=kept["ask"] is not None,
        ask=kept["ask"] if yours else None,
        only_you=kept["only_me"],
    )


def _described(
    cur: Any, request: Request, problems: Sequence[store.Problem], tables: Tables, env: Environment
) -> list[Problem]:
    ids = [problem.problem_id for problem in problems]
    notes, paused = store.note_counts(cur, env, ids), store.pauses_of(cur, env, ids)
    watched = store.watched(cur, env, actor_of(request), ids)
    who = _People(
        cur,
        request,
        (
            one
            for problem in problems
            for one in (problem.reporter, problem.taker, problem.ended_by)
        ),
    )
    return [
        _problem(
            problem,
            tables,
            who,
            notes=notes.get(problem.problem_id, 0),
            paused=sum(one.held for one in paused[problem.problem_id]),
            watched=problem.problem_id in watched,
        )
        for problem in problems
    ]


def _detail(
    request: Request, env: Environment, problem_id: str, tables: Tables
) -> tuple[ProblemDetail, store.Problem]:
    with transaction() as connection, connection.cursor() as cur:
        problem = store.one(cur, env, problem_id)
        before = store.same_before(cur, env, problem)
        ids = [problem_id, *(one.problem_id for one in before)]
        notes = store.notes_of(cur, env, ids)
        paused = [
            one
            for one in store.pauses_of(cur, env, [problem_id])[problem_id]
            if one.held or one.error
        ]
        summary = _described(cur, request, [problem], tables, env)[0]
        who = _People(
            cur,
            request,
            [
                *(note.author for some in notes.values() for note in some),
                *(one.asked_by for one in paused),
                *(one.taker for one in before),
                (problem.finding or {}).get("by"),
            ],
        )
    owners = {tables[one].owner for one in problem.asset_ids if one in tables}
    detail = ProblemDetail(
        **summary.model_dump(),
        env=env,
        all_tables=problem.asset_ids,
        owner=owners.pop() if len(owners) == 1 else None,
        all_notes=[_note(note, who) for note in notes[problem_id]],
        paused_schedules=[
            PausedSchedule(
                schedule_id=one.schedule_id,
                by=who.of(one.asked_by),
                at=one.asked_at,
                error=one.error,
            )
            for one in paused
        ],
        earlier=[
            EarlierProblem(
                id=one.problem_id,
                began_at=one.began_at,
                ended_at=one.ended_at,
                taker=who(one.taker),
                solved=one.solved,
                notes=[_note(note, who) for note in notes[one.problem_id]],
            )
            for one in before
        ],
        signature_needed=problem.kind == "report" and is_regulated(),
        version=str(problem.opened),
        finding=_finding(problem.finding, who),
    )
    return detail, problem


# -- reading -------------------------------------------------------------------------------------


async def _tables(request: Request, env: Environment, allowed: frozenset[str] = _ENV) -> Tables:
    """The environment's tables, or none while the orchestrator is away."""
    try:
        return await inventory(request, env, _target(request, env, allowed_query=allowed), allowed)
    except (BackendUnavailableError, BadGatewayError):
        logger.warning("problems_without_tables", env=env, exc_info=True)
        return {}


async def _answer(
    request: Request, env: Environment, problem_id: str, tables: Tables | None = None
) -> ProblemDetail:
    """A problem as it is now."""
    known = tables if tables is not None else await _tables(request, env)
    detail, problem = await run_sync(_detail, request, env, problem_id, known)
    try:
        check = await again.check_of(request, env, problem, _ENV)
    except (BackendUnavailableError, BadGatewayError):
        logger.warning("problem_check_not_read", problem_id=problem_id, exc_info=True)
        check = None
    if check is None:
        return detail
    return detail.model_copy(update={"check_sql": check.failing_rows})


async def _look(env: Environment) -> None:
    """See what is wrong now, where that can be seen."""
    try:
        await watching.look(env)
    except (BackendUnavailableError, BadGatewayError):
        # What was found before is still worth reading, with when that was.
        logger.warning("problems_as_they_were", env=env, exc_info=True)


@router.get("/problems", response_model=ProblemPage)
async def v1_problems(
    request: Request,
    env: Environment = Query(),
    state: Literal["open", "over", "all"] = "open",
    asset: Annotated[str | None, Query(max_length=512)] = None,
    kind: Kind | None = None,
    reason: Annotated[
        str | None, Query(max_length=512, description="Only of loads that fail for this reason.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    after: str | None = None,
) -> ProblemPage:
    """List what needs someone: failed loads, failed checks, late tables and reports."""
    actor_of(request)
    _target(request, env, allowed_query=_LIST)
    position = decode_cursor(after, env, "problems")
    if state != "over":
        await _look(env)
    tables = await _tables(request, env, _LIST)

    def read() -> ProblemPage:
        with transaction() as connection, connection.cursor() as cur:
            found = store.listed(
                cur,
                env,
                over=None if state == "all" else state == "over",
                asset=asset,
                kind="load" if reason is not None else kind,
                about=reason,
                before=position,
                limit=limit + 1,
            )
            page = found[:limit]
            last = page[-1] if len(found) > limit else None
            return ProblemPage(
                env=env,
                observed_at=store.last_look(cur, env),
                items=_described(cur, request, page, tables, env),
                next_cursor=encode_cursor(env, "problems", last.began_at, last.problem_id)
                if last
                else None,
            )

    return await run_sync(read)


@router.get("/problems/people", response_model=PeoplePage)
def v1_problem_people(request: Request, env: Environment = Query()) -> PeoplePage:
    """List the people who can take a problem over: everyone who has done something in phlo."""
    you = set(own_names(request))
    with transaction() as connection, connection.cursor() as cur:
        cur.execute(
            "SELECT subject,name FROM phlo.person WHERE subject<>%s"
            " ORDER BY lower(name),subject LIMIT 1000",
            (FLO,),
        )
        people = [Person(id=row[0], name=row[1], you=row[0] in you) for row in cur.fetchall()]
    return PeoplePage(env=env, items=people)


@router.get("/problems/changes", response_model=CodeChanges)
async def v1_table_code_changes(
    request: Request,
    env: Environment = Query(),
    asset: str = Query(min_length=1, max_length=512, description="The table to look at."),
    lines: bool = Query(default=False, description="With the lines that changed."),
) -> CodeChanges:
    """List what changed in the code of a table in the last week."""
    tables = await _tables(request, env, _CHANGES)
    look = partial(changes.changes_before, at=datetime.now(UTC))
    items = await _changes_of(request, [asset], tables, look, with_lines=lines)
    return CodeChanges(env=env, items=items)


@router.get("/problems/{problem_id}", response_model=ProblemDetail)
async def v1_problem(
    request: Request, problem_id: str, env: Environment = Query()
) -> ProblemDetail:
    """Describe one problem, with its notes and the earlier times that the same was wrong."""
    actor_of(request)
    tables = await _tables(request, env)
    return await _answer(request, env, problem_id, tables)


@router.get("/problems/{problem_id}/schedules", response_model=WaitingSchedules)
async def v1_problem_schedules(
    request: Request, problem_id: str, env: Environment = Query()
) -> WaitingSchedules:
    """List the schedules that build from what a problem holds up."""
    found = await pauses.building_from(request, env, await _held_up(env, problem_id), _ENV)
    return WaitingSchedules(
        env=env,
        problem_id=problem_id,
        items=[
            WaitingSchedule(
                schedule_id=one.schedule_id,
                job_id=one.job_id,
                running=one.running,
                next_at=one.next_at,
                tables=one.tables,
            )
            for one in found
        ],
    )


async def _changes_of(
    request: Request,
    assets: Sequence[str],
    tables: Tables,
    look: Callable[[Path, list[str]], list[changes.FileChange]],
    *,
    with_lines: bool,
) -> list[CodeChange]:
    """What changed in the code of these tables and of those that they are built from."""
    if with_lines:
        # The lines are the project's code, which its files pages show to the same people.
        require_scope(request, "project:write")
    inputs = [one for asset in assets if asset in tables for one in tables[asset].built_from]
    names, root = list(dict.fromkeys([*assets, *inputs]))[:_CHANGED_TABLES], project_root()

    def read() -> list[CodeChange]:
        return [
            CodeChange(
                **asdict(one),
                lines=changes.lines_of(root, one)[:_LONGEST_LINES] if with_lines else None,
            )
            for one in look(root, names)[:_LISTED_CHANGES]
        ]

    return await run_sync(read)


@router.get("/problems/{problem_id}/changes", response_model=ChangesBefore)
async def v1_problem_changes(
    request: Request,
    problem_id: str,
    env: Environment = Query(),
    when: Literal["before", "since"] = Query(
        default="before", description="In the week before it began, or since then."
    ),
    lines: bool = Query(default=False, description="With the lines that changed."),
) -> ChangesBefore:
    """List what changed in the code of a problem's tables shortly before it began, or since."""

    def read() -> store.Problem:
        with transaction() as connection, connection.cursor() as cur:
            return store.one(cur, env, problem_id)

    problem = await run_sync(read)
    tables = await _tables(request, env, _CHANGES)
    search = changes.changes_before if when == "before" else changes.changes_since
    return ChangesBefore(
        env=env,
        problem_id=problem_id,
        items=await _changes_of(
            request,
            problem.asset_ids,
            tables,
            partial(search, at=problem.began_at),
            with_lines=lines,
        ),
    )


async def _held_up(env: Environment, problem_id: str) -> list[str]:
    def read() -> list[str]:
        with transaction() as connection, connection.cursor() as cur:
            return store.one(cur, env, problem_id).asset_ids

    return await run_sync(read)


# -- changing ------------------------------------------------------------------------------------


class _Change:
    """One change to a problem that is asked for once, however often it is sent."""

    def __init__(
        self, request: Request, env: Environment, target: str, key: str, given: dict[str, Any]
    ) -> None:
        self.request, self.env, self.target, self.key = request, env, target, key
        self.given = given
        self.actor = actor_of(request)

    def make(self, work: Any) -> str:
        """Do it, or say what came of it the first time. Both give the id of the problem."""
        with transaction() as connection, connection.cursor() as cur:
            done = replayed(cur, self.env, self.request, self.target, self.key, self.given)
            if done is not None:
                return done["problem_id"]
            problem_id = work(cur)
            keep_result(
                cur, self.env, self.actor, self.target, self.key, {"problem_id": problem_id}
            )
            return problem_id


async def _changed(
    request: Request, env: Environment, problem_id: str, key: str, what: str, given: Any, work: Any
) -> ProblemDetail:
    """Change an existing problem, and describe it as it is then."""

    def change(cur: Any) -> str:
        work(cur, store.one(cur, env, problem_id, change=True))
        return problem_id

    asked = given.model_dump(mode="json") if given is not None else {}
    await run_sync(_Change(request, env, f"problem:{problem_id}:{what}", key, asked).make, change)
    return await _answer(request, env, problem_id)


def _still_open(problem: store.Problem) -> None:
    if problem.ended_at is not None:
        raise ConflictError("It is over already.")


@router.post("/problems", response_model=ProblemDetail, status_code=201)
async def v1_problem_report(
    request: Request, body: ReportInput, key: IdempotencyKey, env: Environment = Query()
) -> ProblemDetail:
    """Report a problem with a table. Everyone who opens the table sees it until it is solved."""
    tables = await inventory(request, env, _target(request, env, allowed_query=_ENV), _ENV)
    if body.asset_id not in tables:
        raise NotFoundError("Table was not found.")
    if not body.title.strip():
        raise UnprocessableInputError("Say in a few words what is wrong.")
    now = datetime.now(UTC)
    reporter = actor_of(request)
    new: list[AlertEvent] = []

    def report(cur: Any) -> str:
        found = Found(
            kind="report",
            about="",
            title=body.title.strip(),
            says=body.says.strip(),
            began_at=now,
            last_at=now,
            assets=(body.asset_id,),
        )
        problem_id = store.add(cur, env, found, reporter=reporter)
        # Whoever reports it wants to know when it is solved.
        store.watch(cur, env, problem_id, reporter, True)
        store.note_event(cur, env, problem_id, reporter, "reported")
        if body.facts:
            text = "\n".join(body.facts)
            store.add_note(cur, env, problem_id, reporter, text, by_assistant=True)
        name = store.names_of(cur, [reporter]).get(reporter, reporter)
        new.append(_reported(problem_id, found, name))
        return problem_id

    change = _Change(request, env, "problem", key, body.model_dump(mode="json"))
    problem_id = await run_sync(change.make, report)
    if new:
        await run_sync(_tell, new)
    return await _answer(request, env, problem_id, tables)


def _reported(problem_id: str, found: Found, name: str) -> AlertEvent:
    """What the places that ``alerts:`` names hear of a report."""
    table = found.assets[0]
    return AlertEvent(
        kind="problem_reported",
        key=f"problem:{problem_id}",
        title=f"{name} reported a problem with {table}: {found.title}",
        message=found.says or found.title,
        severity="warning",
        subject=table,
        occurred_at=found.began_at,
        details={"problem_id": problem_id},
    )


def _tell(events: list[AlertEvent]) -> None:
    """Send alerts about a report, which is kept whether or not they arrive."""
    try:
        deliver(events, project_root())
    except (AlertDeliveryError, AlertsConfigError):
        logger.warning("problem_alert_not_sent", exc_info=True)


@router.post("/problems/{problem_id}/take", response_model=ProblemDetail)
async def v1_problem_take(
    request: Request,
    problem_id: str,
    body: TakeInput,
    key: IdempotencyKey,
    env: Environment = Query(),
) -> ProblemDetail:
    """Take a problem on yourself, or hand it over to someone else."""
    actor = actor_of(request)
    taker = body.to or actor

    def take(cur: Any, problem: store.Problem) -> None:
        _still_open(problem)
        if problem.taker == taker:
            return
        if problem.taker != body.instead_of:
            name = store.names_of(cur, [problem.taker]).get(problem.taker or "", problem.taker)
            raise ConflictError(f"{name} is on it now." if name else "Nobody is on it any more.")
        store.set_taker(cur, env, problem_id, taker)
        kind = "taken" if taker == actor else "handed_over"
        store.note_event(
            cur, env, problem_id, actor, kind, {"to": taker, "instead_of": problem.taker}
        )

    return await _changed(request, env, problem_id, key, "take", body, take)


@router.post("/problems/{problem_id}/let-go", response_model=ProblemDetail)
async def v1_problem_let_go(
    request: Request, problem_id: str, key: IdempotencyKey, env: Environment = Query()
) -> ProblemDetail:
    """Say that you are not on a problem any more, so that somebody else can take it."""
    actor, names = actor_of(request), set(own_names(request))

    def let_go(cur: Any, problem: store.Problem) -> None:
        if problem.taker is None:
            return
        if problem.taker not in names:
            raise ConflictError("Somebody else is on it.")
        store.set_taker(cur, env, problem_id, None)
        store.note_event(cur, env, problem_id, actor, "let_go")

    return await _changed(request, env, problem_id, key, "let-go", None, let_go)


@router.put("/problems/{problem_id}/watching", response_model=ProblemDetail)
async def v1_problem_watch(
    request: Request,
    problem_id: str,
    body: WatchInput,
    key: IdempotencyKey,
    env: Environment = Query(),
) -> ProblemDetail:
    """Hear about it when a problem is over, or stop hearing about it."""
    actor = actor_of(request)
    return await _changed(
        request,
        env,
        problem_id,
        key,
        "watch",
        body,
        lambda cur, _problem: store.watch(cur, env, problem_id, actor, body.watching),
    )


@router.post("/problems/{problem_id}/notes", response_model=ProblemDetail, status_code=201)
async def v1_problem_note(
    request: Request,
    problem_id: str,
    body: NoteInput,
    key: IdempotencyKey,
    env: Environment = Query(),
) -> ProblemDetail:
    """Write a note on a problem, for whoever looks at it next."""
    actor = actor_of(request)
    text = body.text.strip()
    if not text:
        raise UnprocessableInputError("The note is empty.")

    def note(cur: Any, _problem: store.Problem) -> None:
        store.add_note(cur, env, problem_id, actor, text, body.by_assistant)
        store.note_event(cur, env, problem_id, actor, "noted", {"by_assistant": body.by_assistant})

    return await _changed(request, env, problem_id, key, "note", body, note)


@router.delete("/problems/{problem_id}/notes/{note_id}", response_model=ProblemDetail)
async def v1_problem_note_delete(
    request: Request, problem_id: str, note_id: str, env: Environment = Query()
) -> ProblemDetail:
    """Take out a note that you wrote."""
    actor = actor_of(request)

    def remove() -> None:
        with transaction() as connection, connection.cursor() as cur:
            if not store.remove_note(cur, env, problem_id, note_id, actor):
                raise NotFoundError("You wrote no such note.")

    await run_sync(remove)
    return await _answer(request, env, problem_id)


@router.post("/problems/{problem_id}/finding", response_model=ProblemDetail, status_code=201)
async def v1_problem_finding(
    request: Request,
    problem_id: str,
    body: FindingInput,
    key: IdempotencyKey,
    env: Environment = Query(),
) -> ProblemDetail:
    """Say what you found out about a problem, in place of what was found before."""
    actor = actor_of(request)

    def keep(cur: Any, _problem: store.Problem) -> None:
        found = body.model_dump(mode="json")
        store.set_finding(
            cur, env, problem_id, {**found, "by": actor, "at": datetime.now(UTC).isoformat()}
        )
        what = "looked_into_itself" if actor == FLO else "looked_into"
        store.note_event(cur, env, problem_id, actor, what)

    return await _changed(request, env, problem_id, key, "finding", body, keep)


@router.post("/problems/{problem_id}/pause", response_model=ProblemDetail)
async def v1_problem_pause(
    request: Request, problem_id: str, body: PauseInput, env: Environment = Query()
) -> ProblemDetail:
    """Pause the schedules that build from what a problem holds up, until it is over."""
    auth = require_scope(request, "lakehouse:operate")
    actor = actor_of(request)

    def check() -> list[str]:
        with transaction() as connection, connection.cursor() as cur:
            problem = store.one(cur, env, problem_id)
            _still_open(problem)
            return problem.asset_ids

    held_up = await run_sync(check)
    found = await pauses.building_from(request, env, held_up, _ENV)
    if body.schedule_ids is not None:
        if unknown := set(body.schedule_ids) - {one.schedule_id for one in found}:
            raise UnprocessableInputError(
                f"These do not build from it: {', '.join(sorted(unknown))}."
            )
        found = [one for one in found if one.schedule_id in body.schedule_ids]
    if not found:
        raise ConflictError("No schedule builds from it.")
    await pauses.pause(request, env, problem_id, found, auth)
    await run_sync(_note_event, env, problem_id, actor, "paused")
    return await _answer(request, env, problem_id)


@router.post("/problems/{problem_id}/start", response_model=ProblemDetail)
async def v1_problem_start(
    request: Request, problem_id: str, env: Environment = Query()
) -> ProblemDetail:
    """Start the schedules again that were paused for a problem, before it is over."""
    auth = require_scope(request, "lakehouse:operate")
    actor = actor_of(request)
    await _held_up(env, problem_id)
    if await pauses.settle(env, problem_id, auth):
        logger.warning("problem_schedules_not_started", problem_id=problem_id)
    await run_sync(_note_event, env, problem_id, actor, "started")
    return await _answer(request, env, problem_id)


def _note_event(env: Environment, problem_id: str, actor: str, kind: str) -> None:
    with transaction() as connection, connection.cursor() as cur:
        store.note_event(cur, env, problem_id, actor, kind)


@router.post("/problems/{problem_id}/check", response_model=ProblemDetail)
async def v1_problem_check(
    request: Request, problem_id: str, env: Environment = Query()
) -> ProblemDetail:
    """Run a failing check again on the table as it is now. The problem is over if it passes."""
    actor = actor_of(request)

    def read() -> store.Problem:
        with transaction() as connection, connection.cursor() as cur:
            problem = store.one(cur, env, problem_id)
        _still_open(problem)
        return problem

    problem = await run_sync(read)
    check = await again.check_of(request, env, problem, _ENV)
    if check is None:
        raise ConflictError("Only a load of the table can run this check.")
    view = await again.run_again(request, env, check)

    def keep() -> None:
        with transaction() as connection, connection.cursor() as cur:
            found = store.one(cur, env, problem_id, change=True)
            again.keep_result(cur, env, found, view, actor)

    await run_sync(keep)
    if view.passed:
        await _start_waiting(env)
    return await _answer(request, env, problem_id)


@router.post("/problems/{problem_id}/solve", response_model=ProblemDetail)
async def v1_problem_solve(
    request: Request,
    problem_id: str,
    body: SolveInput,
    key: IdempotencyKey,
    env: Environment = Query(),
) -> ProblemDetail:
    """Say that a reported problem is solved, and what it was."""
    actor = actor_of(request)
    what = body.what_it_was.strip()

    def solve(cur: Any, problem: store.Problem) -> None:
        _still_open(problem)
        if problem.kind != "report":
            raise ConflictError(
                "phlo closes this itself, as soon as it sees that it works again. "
                "Write a note about what you did."
            )
        if is_regulated():
            _signed(env, problem, actor, what, body.signature_id)
        store.end(cur, env, problem_id, datetime.now(UTC), actor, what or None)
        store.note_event(cur, env, problem_id, actor, "solved")

    detail = await _changed(request, env, problem_id, key, "solve", body, solve)
    await _start_waiting(env)
    return detail


async def _start_waiting(env: Environment) -> None:
    """Start what waited for it. What does not start now is tried again in a minute."""
    try:
        await pauses.settle(env)
    except (BackendUnavailableError, BadGatewayError):
        logger.warning("problem_schedules_not_started", env=env, exc_info=True)


def _signed(
    env: Environment, problem: store.Problem, actor: str, words: str, signature_id: str | None
) -> None:
    """Refuse without the signature of whoever says that it is solved."""
    from phlo_api.api import v1_admin_identity

    if signature_id is None or not words:
        raise UnprocessableInputError("Solving it takes a signature, and what it was.")
    signature = SignatureRequest(
        signer_subject=actor,
        meaning=SignatureMeaning.APPROVED,
        action="problem.solve",
        record_type="problem",
        record_id=f"{env}:{problem.problem_id}",
        record_version=str(problem.opened),
        justification=words,
    )
    if not v1_admin_identity._identity_call(
        lambda: IdentityAuthority().consume_signature(signature_id, signature)
    ):
        raise ConflictError(
            "The signature is missing, too old, used before, or for something else."
        )


@router.post("/problems/{problem_id}/reopen", response_model=ProblemDetail)
async def v1_problem_reopen(
    request: Request, problem_id: str, key: IdempotencyKey, env: Environment = Query()
) -> ProblemDetail:
    """Say that a reported problem is not solved after all."""
    actor = actor_of(request)

    def reopen(cur: Any, problem: store.Problem) -> None:
        if problem.ended_at is None:
            return
        if problem.kind != "report":
            raise ConflictError("phlo opens this itself when it goes wrong again.")
        store.open_again(cur, env, problem_id)
        store.note_event(cur, env, problem_id, actor, "reopened")

    return await _changed(request, env, problem_id, key, "reopen", None, reopen)
