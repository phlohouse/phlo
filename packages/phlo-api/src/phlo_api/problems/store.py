"""What is kept of problems: when they began and ended, who is on them, and their notes."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

from phlo_api.errors import NotFoundError
from phlo_api.problems.finding import Found, Kind, Known
from phlo_api.v1_contract import Environment

_COLUMNS = (
    "problem_id,kind,about,title,says,asset_ids,facts,run_id,opened,began_at,last_at,reporter,"
    "taker,taken_at,ended_at,ended_by,solved,issue,finding"
)


@dataclass(frozen=True, slots=True)
class Problem:
    """One time that something was wrong, as it is kept."""

    problem_id: str
    kind: Kind
    about: str
    title: str
    says: str
    asset_ids: list[str]
    facts: dict[str, Any]
    run_id: str | None
    opened: int
    began_at: datetime
    last_at: datetime
    reporter: str | None
    taker: str | None
    taken_at: datetime | None
    ended_at: datetime | None
    ended_by: str | None
    solved: str | None
    issue: dict[str, Any] | None
    finding: dict[str, Any] | None

    @property
    def known(self) -> Known:
        return Known(self.problem_id, self.kind, self.about, self.last_at, tuple(self.asset_ids))


@dataclass(frozen=True, slots=True)
class Note:
    note_id: str
    problem_id: str
    author: str
    by_assistant: bool
    text: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Paused:
    """A schedule that somebody wants paused until the problem is over."""

    schedule_id: str
    asked_by: str
    asked_at: datetime
    held: bool
    error: str | None


# -- reading ---------------------------------------------------------------------------------


def listed(
    cur: Any,
    env: Environment,
    *,
    over: bool | None,
    asset: str | None = None,
    kind: Kind | None = None,
    about: str | None = None,
    before: tuple[datetime, str] | None = None,
    limit: int = 500,
) -> list[Problem]:
    """Problems, the latest first. ``over`` picks those that go on, or those that ended."""
    where = ["env=%s"]
    given: list[object] = [env]
    if over is not None:
        where.append("ended_at IS NOT NULL" if over else "ended_at IS NULL")
    if asset is not None:
        where.append("asset_ids @> %s::jsonb")
        given.append(json.dumps([asset]))
    if kind is not None:
        where.append("kind=%s")
        given.append(kind)
    if about is not None:
        where.append("about=%s")
        given.append(about)
    if before is not None:
        where.append("(began_at,problem_id)<(%s,%s)")
        given.extend(before)
    cur.execute(
        f"SELECT {_COLUMNS} FROM phlo.problem WHERE {' AND '.join(where)}"
        " ORDER BY began_at DESC,problem_id DESC LIMIT %s",
        (*given, limit),
    )
    return [Problem(*row) for row in cur.fetchall()]


def one(cur: Any, env: Environment, problem_id: str, *, change: bool = False) -> Problem:
    cur.execute(
        f"SELECT {_COLUMNS} FROM phlo.problem WHERE env=%s AND problem_id=%s"
        + (" FOR UPDATE" if change else ""),
        (env, problem_id),
    )
    row = cur.fetchone()
    if row is None:
        raise NotFoundError("Problem was not found.")
    return Problem(*row)


def same_before(cur: Any, env: Environment, problem: Problem, limit: int = 5) -> list[Problem]:
    """The earlier times that the same thing was wrong, the latest first."""
    if problem.kind == "report":
        return []
    cur.execute(
        f"SELECT {_COLUMNS} FROM phlo.problem WHERE env=%s AND kind=%s AND about=%s"
        " AND problem_id<>%s AND began_at<=%s ORDER BY began_at DESC LIMIT %s",
        (env, problem.kind, problem.about, problem.problem_id, problem.began_at, limit),
    )
    return [Problem(*row) for row in cur.fetchall()]


def notes_of(cur: Any, env: Environment, problem_ids: Sequence[str]) -> dict[str, list[Note]]:
    """The notes of each problem, the oldest first."""
    found: dict[str, list[Note]] = {problem_id: [] for problem_id in problem_ids}
    cur.execute(
        "SELECT note_id,problem_id,author,by_assistant,text,created_at FROM phlo.problem_note"
        " WHERE env=%s AND problem_id=ANY(%s) ORDER BY created_at,note_id",
        (env, list(problem_ids)),
    )
    for row in cur.fetchall():
        found[row[1]].append(Note(*row))
    return found


def note_counts(cur: Any, env: Environment, problem_ids: Sequence[str]) -> dict[str, int]:
    cur.execute(
        "SELECT problem_id,count(*) FROM phlo.problem_note WHERE env=%s AND problem_id=ANY(%s)"
        " GROUP BY problem_id",
        (env, list(problem_ids)),
    )
    return dict(cur.fetchall())


def pauses_of(cur: Any, env: Environment, problem_ids: Sequence[str]) -> dict[str, list[Paused]]:
    """The schedules that are paused for each problem."""
    found: dict[str, list[Paused]] = {problem_id: [] for problem_id in problem_ids}
    cur.execute(
        "SELECT problem_id,schedule_id,asked_by,asked_at,held,error"
        " FROM phlo.problem_pause WHERE env=%s AND problem_id=ANY(%s) AND wanted"
        " ORDER BY schedule_id",
        (env, list(problem_ids)),
    )
    for problem_id, *row in cur.fetchall():
        found[problem_id].append(Paused(*row))
    return found


def watched(cur: Any, env: Environment, subject: str, problem_ids: Sequence[str]) -> set[str]:
    cur.execute(
        "SELECT problem_id FROM phlo.problem_watcher"
        " WHERE env=%s AND subject=%s AND problem_id=ANY(%s)",
        (env, subject, list(problem_ids)),
    )
    return {row[0] for row in cur.fetchall()}


def names_of(cur: Any, subjects: Iterable[str | None]) -> dict[str, str]:
    """What people are called, by their id."""
    asked = {subject for subject in subjects if subject}
    if not asked:
        return {}
    cur.execute("SELECT subject,name FROM phlo.person WHERE subject=ANY(%s)", (list(asked),))
    return dict(cur.fetchall())


def last_look(cur: Any, env: Environment) -> datetime | None:
    """When phlo last looked at what is wrong."""
    cur.execute("SELECT observed_at FROM phlo.problem_look WHERE env=%s", (env,))
    row = cur.fetchone()
    return row[0] if row else None


# -- changing --------------------------------------------------------------------------------


def note_event(
    cur: Any,
    env: Environment,
    problem_id: str,
    actor: str | None,
    kind: str,
    payload: Mapping[str, Any] | None = None,
) -> None:
    cur.execute(
        "INSERT INTO phlo.problem_event(event_id,env,problem_id,actor,kind,payload)"
        " VALUES (%s,%s,%s,%s,%s,%s)",
        (str(uuid4()), env, problem_id, actor, kind, json.dumps(payload or {}, default=str)),
    )


def begin_look(cur: Any, env: Environment, observed_at: datetime) -> bool:
    """Whether this look is the newest, holding back others until the transaction ends."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"problems:{env}",))
    before = last_look(cur, env)
    if before is not None and before >= observed_at:
        return False
    cur.execute(
        "INSERT INTO phlo.problem_look(env,observed_at) VALUES (%s,%s) ON CONFLICT (env)"
        " DO UPDATE SET observed_at=EXCLUDED.observed_at",
        (env, observed_at),
    )
    return True


def add(cur: Any, env: Environment, found: Found, *, reporter: str | None = None) -> str:
    problem_id = str(uuid4())
    cur.execute(
        "INSERT INTO phlo.problem(problem_id,env,kind,about,title,says,asset_ids,facts,run_id,"
        "began_at,last_at,reporter) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            problem_id,
            env,
            found.kind,
            found.about or problem_id,
            found.title,
            found.says,
            json.dumps(found.assets),
            json.dumps(found.facts_from(found.began_at)),
            found.run_id,
            found.began_at,
            found.last_at,
            reporter,
        ),
    )
    return problem_id


def go_on(cur: Any, env: Environment, problem: Problem, found: Found) -> None:
    """Note how something that is still wrong is now.

    Its tables stay known when they load one after the other, so that whoever looks later sees
    what it held up.
    """
    checked = problem.facts.get("checked_at")
    if checked is not None and datetime.fromisoformat(checked) >= found.last_at:
        return  # Somebody ran the check again since.
    assets = sorted({*problem.asset_ids, *found.assets})
    facts = found.facts_from(problem.began_at)
    now = (found.title, found.says, assets, facts, found.run_id, found.last_at)
    was = (
        problem.title,
        problem.says,
        problem.asset_ids,
        problem.facts,
        problem.run_id,
        problem.last_at,
    )
    if now == was:
        return
    cur.execute(
        "UPDATE phlo.problem SET title=%s,says=%s,asset_ids=%s,facts=%s,run_id=%s,last_at=%s"
        " WHERE env=%s AND problem_id=%s",
        (
            found.title,
            found.says,
            json.dumps(assets),
            json.dumps(facts),
            found.run_id,
            found.last_at,
            env,
            problem.problem_id,
        ),
    )


def end(
    cur: Any,
    env: Environment,
    problem_id: str,
    at: datetime,
    by: str | None = None,
    solved: str | None = None,
) -> None:
    cur.execute(
        "UPDATE phlo.problem SET ended_at=%s,ended_by=%s,solved=%s WHERE env=%s AND problem_id=%s",
        (at, by, solved, env, problem_id),
    )


def open_again(cur: Any, env: Environment, problem_id: str) -> None:
    cur.execute(
        "UPDATE phlo.problem SET ended_at=NULL,ended_by=NULL,solved=NULL,opened=opened+1"
        " WHERE env=%s AND problem_id=%s",
        (env, problem_id),
    )


def set_taker(cur: Any, env: Environment, problem_id: str, taker: str | None) -> None:
    cur.execute(
        "UPDATE phlo.problem SET taker=%s,taken_at=CASE WHEN %s::text IS NULL THEN NULL"
        " ELSE clock_timestamp() END WHERE env=%s AND problem_id=%s",
        (taker, taker, env, problem_id),
    )


def set_facts(
    cur: Any, env: Environment, problem_id: str, title: str, facts: Mapping[str, Any]
) -> None:
    cur.execute(
        "UPDATE phlo.problem SET title=%s,facts=%s WHERE env=%s AND problem_id=%s",
        (title, json.dumps(facts), env, problem_id),
    )


def last_end(cur: Any, env: Environment, found: Found) -> datetime | None:
    """When the same thing was over the last time."""
    cur.execute(
        "SELECT max(ended_at) FROM phlo.problem WHERE env=%s AND kind=%s AND about=%s",
        (env, found.kind, found.about),
    )
    return cur.fetchone()[0]


def set_issue(cur: Any, env: Environment, problem_id: str, issue: Mapping[str, Any]) -> None:
    cur.execute(
        "UPDATE phlo.problem SET issue=%s WHERE env=%s AND problem_id=%s",
        (json.dumps(issue), env, problem_id),
    )


def set_finding(
    cur: Any, env: Environment, problem_id: str, finding: Mapping[str, Any] | None
) -> None:
    cur.execute(
        "UPDATE phlo.problem SET finding=%s WHERE env=%s AND problem_id=%s",
        (None if finding is None else json.dumps(finding), env, problem_id),
    )


def add_note(
    cur: Any, env: Environment, problem_id: str, author: str, text: str, by_assistant: bool
) -> str:
    note_id = str(uuid4())
    cur.execute(
        "INSERT INTO phlo.problem_note(note_id,env,problem_id,author,by_assistant,text)"
        " VALUES (%s,%s,%s,%s,%s,%s)",
        (note_id, env, problem_id, author, by_assistant, text),
    )
    return note_id


def remove_note(cur: Any, env: Environment, problem_id: str, note_id: str, author: str) -> bool:
    """Take out a note of one's own."""
    cur.execute(
        "DELETE FROM phlo.problem_note WHERE env=%s AND problem_id=%s AND note_id=%s AND author=%s",
        (env, problem_id, note_id, author),
    )
    return cur.rowcount == 1


def watch(cur: Any, env: Environment, problem_id: str, subject: str, watching: bool) -> None:
    if watching:
        cur.execute(
            "INSERT INTO phlo.problem_watcher(env,problem_id,subject) VALUES (%s,%s,%s)"
            " ON CONFLICT DO NOTHING",
            (env, problem_id, subject),
        )
    else:
        cur.execute(
            "DELETE FROM phlo.problem_watcher WHERE env=%s AND problem_id=%s AND subject=%s",
            (env, problem_id, subject),
        )
