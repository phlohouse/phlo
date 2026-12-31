"""What phlo does about problems without anyone asking: Flo looks, and issues are made and closed.

All of it is off until ``upkeep`` in phlo.yaml turns it on. It runs after each look at what is
wrong (:mod:`phlo_api.problems.watching`), and every step is noted in the database first, so
that several processes of the API never do one twice.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from anyio.to_thread import run_sync
from phlo.asks import AskStore, month_start
from phlo.assistant import Assistant, AssistantNotReady, ready_assistant
from phlo.config.project import project_model_now
from phlo.config_schema import LookIntoConfig, MakeIssuesConfig, UpkeepConfig
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import watches
from phlo.logging import get_logger
from phlo.security import is_regulated

from phlo_api.api.authentication import FLO, headers_of_flo
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.assistant import work
from phlo_api.assistant.abilities import Abilities
from phlo_api.assistant.lookups import Lookups
from phlo_api.database import transaction
from phlo_api.errors import PhloApiError
from phlo_api.problems import issues, store
from phlo_api.problems.store import Problem
from phlo_api.v1_contract import Environment

logger = get_logger(__name__)

What = Literal["look-into", "make-issues", "close-issues"]
# What did not work is tried again this much later, and a few times in all.
_AGAIN_AFTER = timedelta(hours=1)
# Flo looks once and no more, since each look costs tokens.
_TRIES: dict[What, int] = {"look-into": 1, "make-issues": 5, "close-issues": 5}
# Nobody is there to press the button of what only the lakehouse's own computer may do.
_MAY = Abilities(code=True, why_not_here="Nobody asked for this look, so offer other things.")
# One that was cut off in the middle may have been made, and another try would make a second.
_AGAIN: dict[What, list[str]] = {
    "look-into": [],
    "make-issues": ["failed"],
    "close-issues": ["failed", "working"],
}
_LOOKING: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class _Now:
    """What this round goes by."""

    root: Path
    env: Environment
    config: UpkeepConfig
    zone: ZoneInfo
    at: datetime

    def note(self, what: What, said: str, *, worked: bool, problem: str | None = None) -> None:
        watches.note(self.root, what, said, worked=worked, problem_id=problem)


async def act(app: Any, env: Environment) -> None:
    """Do what is due in one environment. What goes wrong with one problem is noted there."""
    root = project_root()
    try:
        config = await run_sync(project_model_now, root)
    except (OSError, ValueError, PhloConfigError):
        # Someone is in the middle of an edit. The next round reads it again.
        logger.debug("upkeep_settings_not_read", exc_info=True)
        return
    now = _Now(root, env, config.upkeep, ZoneInfo(config.timezone), datetime.now(UTC))
    await run_sync(_since, now)
    if now.config.look_into is not None:
        await _look(app, now, now.config.look_into)
    if now.config.make_issues is not None:
        await run_sync(_make, now, now.config.make_issues)
    if now.config.close_issues:
        await run_sync(_close, now)


# -- what is due -------------------------------------------------------------------------


def _since(now: _Now) -> None:
    """Note since when each is on. Problems whose time came before that are left to people."""
    on = {"look-into": now.config.look_into, "make-issues": now.config.make_issues}
    with transaction() as connection, connection.cursor() as cur:
        for what, settings in on.items():
            if settings is None:
                cur.execute(
                    "DELETE FROM phlo.problem_by_itself_since WHERE env=%s AND what=%s",
                    (now.env, what),
                )
            else:
                cur.execute(
                    "INSERT INTO phlo.problem_by_itself_since(env,what,since) VALUES (%s,%s,%s)"
                    " ON CONFLICT DO NOTHING",
                    (now.env, what, now.at),
                )


_DUE = {
    "look-into": "p.ended_at IS NULL AND p.finding IS NULL",
    "make-issues": "p.ended_at IS NULL AND p.taker IS NULL AND p.issue IS NULL",
    "close-issues": "p.ended_at IS NOT NULL AND p.issue->>'by_phlo'='true'",
}


def _due(cur: Any, now: _Now, what: What, after: timedelta, limit: int) -> list[str]:
    """The problems whose time has come, the oldest first."""
    since = (
        ""
        if what == "close-issues"
        else " AND p.began_at+%s >= (SELECT since FROM phlo.problem_by_itself_since s"
        " WHERE s.env=p.env AND s.what=%s)"
    )
    cur.execute(
        "SELECT p.problem_id FROM phlo.problem p LEFT JOIN phlo.problem_by_itself d"
        " ON d.env=p.env AND d.problem_id=p.problem_id AND d.what=%s"
        f" WHERE p.env=%s AND {_DUE[what]} AND p.began_at+%s <= %s{since}"
        " AND (d.what IS NULL OR (d.state=ANY(%s) AND d.tries<%s AND d.at<%s))"
        " ORDER BY p.began_at,p.problem_id LIMIT %s",
        (what, now.env, after, now.at)
        + ((after, what) if since else ())
        + (_AGAIN[what], _TRIES[what], now.at - _AGAIN_AFTER, limit),
    )
    return [row[0] for row in cur.fetchall()]


def _left_today(cur: Any, now: _Now, what: What, most: int) -> int:
    """How many more this day of the project has room for, in all its environments."""
    day = now.at.astimezone(now.zone).replace(hour=0, minute=0, second=0, microsecond=0)
    cur.execute("SELECT count(*) FROM phlo.problem_by_itself WHERE what=%s AND at>=%s", (what, day))
    return max(most - cur.fetchone()[0], 0)


def _claim(cur: Any, now: _Now, what: What, problem_id: str) -> bool:
    """Take one on, unless another process did so just now."""
    cur.execute(
        "INSERT INTO phlo.problem_by_itself AS d(env,problem_id,what,state) VALUES (%s,%s,%s,"
        "'working') ON CONFLICT (env,problem_id,what) DO UPDATE SET state='working',"
        "tries=d.tries+1,at=clock_timestamp() WHERE d.state=ANY(%s) AND d.at<%s RETURNING 1",
        (now.env, problem_id, what, _AGAIN[what], now.at - _AGAIN_AFTER),
    )
    return cur.fetchone() is not None


def _ended(cur: Any, env: Environment, what: What, problem_id: str, *, worked: bool) -> None:
    cur.execute(
        "UPDATE phlo.problem_by_itself SET state=%s WHERE env=%s AND problem_id=%s AND what=%s",
        ("done" if worked else "failed", env, problem_id, what),
    )


def _take(now: _Now, what: What, after: timedelta, most: int) -> list[str]:
    """Take on what is due, as far as the day has room for it."""
    with transaction() as connection, connection.cursor() as cur:
        # The count of the day has to hold for all processes together.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"upkeep:{what}",))
        due = _due(cur, now, what, after, _left_today(cur, now, what, most))
        return [one for one in due if _claim(cur, now, what, one)]


# -- looking -----------------------------------------------------------------------------


async def _look(app: Any, now: _Now, settings: LookIntoConfig) -> None:
    """Have Flo look into the oldest new problem, one at a time."""
    after = timedelta(minutes=settings.after_minutes)

    def waiting() -> bool:
        if AskStore(now.root).working(FLO):
            return False
        with transaction() as connection, connection.cursor() as cur:
            room = _left_today(cur, now, "look-into", settings.most_a_day)
            return bool(room and _due(cur, now, "look-into", after, 1))

    if not await run_sync(waiting):
        return
    try:
        assistant = await run_sync(_flo, now)
    except AssistantNotReady as exc:
        missing = str(exc)
        await run_sync(lambda: now.note("look-into", missing, worked=False))
        return

    def begin() -> tuple[str, str] | None:
        with transaction() as connection, connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("upkeep:look",))
            due = _due(cur, now, "look-into", after, 1)
            if not due or not _claim(cur, now, "look-into", due[0]):
                return None
        return due[0], _write_down(now, assistant, due[0])

    if (begun := await run_sync(begin)) is None:
        return
    problem_id, ask = begun
    task = work.start(
        "look_into",
        {"problem_id": problem_id},
        ask=ask,
        person=FLO,
        assistant=assistant,
        lookups=Lookups(app, now.env, "http://localhost", headers_of_flo(), ("127.0.0.1", 0)),
        store=AskStore(now.root),
        earlier=[],
        may=_MAY,
    )
    # The next problems go on being watched meanwhile.
    noting = asyncio.create_task(_note_look(now, task, problem_id, ask), name=f"upkeep-{ask}")
    _LOOKING.add(noting)
    noting.add_done_callback(_LOOKING.discard)


def _flo(now: _Now) -> Assistant:
    """The project's models, without what nobody is there to allow: rows and the web."""
    if is_regulated():
        raise AssistantNotReady("Flo does not look by itself in a regulated project.")
    assistant = ready_assistant(now.root)
    limit = assistant.settings.monthly_limit
    if limit and AskStore(now.root).used_since(month_start(now.at)).tokens >= limit:
        raise AssistantNotReady("This month's limit of tokens is used up.")
    quiet = assistant.settings.model_copy(update={"show_rows": False, "search_web": False})
    return replace(assistant, settings=quiet)


def _write_down(now: _Now, assistant: Assistant, problem_id: str) -> str:
    who = assistant.chat or assistant.writer
    asks = AskStore(now.root)
    asks.tidy(assistant.settings.keep_days)
    ask = asks.begin(
        env=now.env,
        kind="look_into",
        person=FLO,
        role=None,
        chat=None,
        given={"problem_id": problem_id},
        provider=who.name,
        model=who.model,
    )
    audit_operation(
        operation="assistant.ask",
        target=ask,
        dry_run=False,
        auth={"subject": FLO, "scopes": []},
        payload={
            "env": now.env,
            "kind": "look_into",
            "provider": who.name,
            "model": who.model,
            "by_itself": True,
        },
        seal=False,
    )
    return ask


async def _note_look(now: _Now, task: asyncio.Task[None], problem_id: str, ask: str) -> None:
    await asyncio.wait({task})

    def note() -> None:
        done = AskStore(now.root).find(ask, FLO)
        worked = done is not None and done.state == "done"
        with transaction() as connection, connection.cursor() as cur:
            # One that a person stopped is not begun again.
            stopped = done is not None and done.state == "stopped"
            _ended(cur, now.env, "look-into", problem_id, worked=worked or stopped)
        if done is None or stopped:
            return
        found = (done.result or {}).get("finding", {}).get("headline")
        said = found if worked else done.why
        now.note("look-into", said or "It did not finish.", worked=worked, problem=problem_id)

    try:
        await run_sync(note)
    except Exception:
        logger.warning("upkeep_look_not_noted", problem_id=problem_id, exc_info=True)


# -- issues ------------------------------------------------------------------------------


def _make(now: _Now, settings: MakeIssuesConfig) -> None:
    after = timedelta(hours=settings.after_hours)
    for problem_id in _take(now, "make-issues", after, settings.most_a_day):
        unsure = False
        try:
            with transaction() as connection, connection.cursor() as cur:
                # Someone may be making one by hand.
                cur.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtext(%s))", (f"issue:{problem_id}",)
                )
                free = cur.fetchone()[0]
                problem = store.one(cur, now.env, problem_id)
                if not free or problem.issue or problem.taker or problem.ended_at:
                    _ended(cur, now.env, "make-issues", problem_id, worked=True)
                    continue
                title, text = issues.draft_by_itself(problem, now.zone, settings.after_hours)
                made = issues.create(settings.tracker, settings.place, title, text)
                store.set_issue(
                    cur,
                    now.env,
                    problem_id,
                    issues.kept(settings.tracker, made)
                    | {"by_phlo": True, "name": settings.tracker, "place": settings.place},
                )
                store.note_event(cur, now.env, problem_id, None, "issue", {"url": made.url})
                _ended(cur, now.env, "make-issues", problem_id, worked=True)
            said, worked = f"{made.label}: {title}", True
        except PhloApiError as exc:
            said, worked, unsure = exc.message, False, issues.is_unsure(exc)
        if not worked:
            with transaction() as connection, connection.cursor() as cur:
                # Another try could make a second one.
                _ended(cur, now.env, "make-issues", problem_id, worked=unsure)
        now.note("make-issues", said, worked=worked, problem=problem_id)


def _close(now: _Now) -> None:
    for problem_id in _take(now, "close-issues", timedelta(0), _CLOSES_A_DAY):
        with transaction() as connection, connection.cursor() as cur:
            problem = store.one(cur, now.env, problem_id)
        issue = problem.issue or {}
        worked = True
        try:
            closed = issues.close(
                issue["name"], issue["place"], issue["label"], over_words(problem, now.zone)
            )
            said = f"{issue['label']}: {problem.title}"
            said += "" if closed else ". Someone had closed it already"
        except PhloApiError as exc:
            said, worked, closed = f"{issue['label']}: {exc.message}", False, False
        with transaction() as connection, connection.cursor() as cur:
            _ended(cur, now.env, "close-issues", problem_id, worked=worked)
            if closed:
                url = {"url": issue["url"]}
                store.note_event(cur, now.env, problem_id, None, "issue_closed", url)
        now.note("close-issues", said, worked=worked, problem=problem_id)


# More than this in a day is a fault of something else.
_CLOSES_A_DAY = 200


def over_words(problem: Problem, zone: ZoneInfo) -> str:
    """Why an issue is closed, for people who may not have phlo open."""
    at = issues.moment(problem.ended_at or datetime.now(UTC), zone)
    if problem.ended_by is not None:
        why = f"Someone closed the problem in phlo at {at}."
    elif problem.kind == "check":
        why = f"The check no longer fails since {at}."
    elif problem.kind == "late":
        why = f"The table is up to date again since {at}."
    else:
        tables = "The table loads" if len(problem.asset_ids) == 1 else "The tables load"
        why = f"{tables} again since {at}."
    return f"{why} phlo made this issue by itself, so it closes it too."


__all__ = ["act", "over_words"]
