"""Does one action, and stays with it until it is really over.

Starting something is not the same as having done it. A plan that loads a table and then
uses it needs the load to be finished, so a step ends when the run, the query or the job
of the lakehouse's computer that it started has ended.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request
from phlo.config.source_files import project_files
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import store
from phlo.hostjobs.kinds import KINDS
from phlo.orchestrators.pipelines import domains_folder
from phlo.project_files import NEW, digest

from phlo_api.actions.catalogue import Action, Call, call_of, the_action
from phlo_api.actions.sending import MOST_BYTES, Answer, require_right, send
from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.api.page_origin import why_not_from_here
from phlo_api.api.v1 import _targets
from phlo_api.api.v1_file_tables import reload_project, tables_of_project
from phlo_api.api.v1_host_jobs import ask_host
from phlo_api.errors import ConflictError, ForbiddenError, PhloApiError

#: Told what happens now, and the job of the lakehouse's computer that does it, if any.
Tell = Callable[[str, str | None], Awaitable[None]]

_LOOKS_EVERY = 1.0
_LOOK_ENDS_WITHIN = 120.0
# After this it goes on without anyone here waiting for it.
_LONGEST = timedelta(hours=6).total_seconds()
_APPEARS_WITHIN = 60.0
_STARTS_RUNS = frozenset(
    {
        "activity_retry",
        "asset_backfill",
        "asset_run",
        "csv_candidate_load",
        "file_table_load",
        "job_launch",
        "run_retry",
    }
)
_RUN_WORKED, _RUN_ENDED = "SUCCESS", frozenset({"SUCCESS", "FAILURE", "CANCELED"})
# Files that say what tables there are.
_DEFINES = (".py", ".sql", ".yml", ".yaml")
_NOT_DONE = frozenset({"conflict", "rejected", "skipped", "failed"})


@dataclass(frozen=True)
class Outcome:
    """How it went."""

    done: bool
    # In a sentence, where there is something to say.
    said: str | None
    result: Any = None


async def do(
    request: Request, action: Action, given: Mapping[str, Any], *, was: str | None, tell: Tell
) -> Outcome:
    """Do it as whoever sent ``request``, with everything that it needs."""
    try:
        if action.runs == "look":
            return await _look(request, action, given)
        if action.runs in {"command", "file"}:
            return await _here(request, action, given, was, tell)
        answer = await send(request, call_of(action, given, key=f"agent-{uuid4().hex}"))
        return await _until_over(request, action, given, answer, tell)
    except PhloApiError as exc:
        return Outcome(False, exc.message)
    except HTTPException as exc:
        return Outcome(False, _reason(exc))


def _reason(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("reason") or detail.get("error"))
    return str(detail)


async def _until_over(
    request: Request, action: Action, given: Mapping[str, Any], answer: Answer, tell: Tell
) -> Outcome:
    if not answer.ok:
        return Outcome(False, answer.why_not)
    body = answer.body
    if _is_job(body):
        return await _job_over(action, body["id"], tell)
    if action.name == "query_submit":
        return await _query_over(request, given["env"], body)
    result = body.get("result") if isinstance(body, dict) else None
    for part in (body, result):
        if not isinstance(part, dict):
            continue
        if part.get("status") in _NOT_DONE or part.get("accepted") is False:
            return Outcome(False, str(part.get("message") or "phlo refused it."), kept(body))
    if action.name in _STARTS_RUNS and (runs := _runs_in(body)):
        return await _runs_over(request, given["env"], runs, body, tell)
    return Outcome(True, None, kept(body))


def _is_job(body: Any) -> bool:
    return isinstance(body, dict) and {"id", "kind", "asked_by", "left_alone"} <= body.keys()


# -- the lakehouse's computer --------------------------------------------------------------


async def _here(
    request: Request, action: Action, given: Mapping[str, Any], was: str | None, tell: Tell
) -> Outcome:
    """A command or a new text for a file, for someone who sits at that computer."""
    assert action.kind is not None
    auth = require_scope(request, "admin")
    if why := await asyncio.to_thread(why_not_from_here, request, auth, project_root()):
        raise ForbiddenError(f"This works only at the lakehouse's own computer. {why}")
    if action.runs != "file":
        return await _job_over(action, (await ask_host(auth, action.kind, dict(given)))["id"], tell)
    reread = _Reread(str(given["path"]))
    await reread.before(comes_or_goes=was is None or given.get("content") is None)
    details = {**given, "was": NEW if was is None else digest(was)}
    job = await ask_host(auth, action.kind, details)
    outcome = await _job_over(action, job["id"], tell)
    if outcome.done and (why := await reread.after()):
        said = f"The file is written, but the orchestrator has not read it yet: {why}"
        return Outcome(True, said, outcome.result)
    return outcome


class _Reread:
    """Lets the orchestrator read a file, since the next step can need what it defines."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._files: Mapping[str, Any] = {}
        self._tables: frozenset[str] | None = None

    async def before(self, *, comes_or_goes: bool) -> None:
        if not self._path.endswith(_DEFINES):
            return
        self._files = await asyncio.to_thread(_files)
        if comes_or_goes:
            # What cannot be read now does not keep anyone from writing a file.
            with suppress(PhloApiError, HTTPException):
                self._tables = await tables_of_project()

    async def after(self) -> str | None:
        """Why it has not read the file, if it has not."""
        if not self._path.endswith(_DEFINES):
            return None
        files = await asyncio.to_thread(_files)
        # An orchestrator that watches the files passes over one that defines nothing.
        watched = files != self._files
        written = await asyncio.to_thread(_written_at, project_root() / self._path)
        whys: dict[str, None] = {}
        try:
            # A file belongs to every environment, and each can have code of its own running.
            for target in _targets().values():
                if why := await self._read(target.dagster_location, written if watched else None):
                    whys[why] = None
        except (PhloApiError, PhloConfigError) as exc:
            return str(exc)
        return " ".join(whys) or None

    async def _read(self, location: str, written: datetime | None) -> str | None:
        before = self._tables if written else None
        try:
            if await reload_project(location, written=written, before=before):
                return None
        except HTTPException as exc:
            return _reason(exc)
        except PhloApiError as exc:
            return exc.message
        return "It took too long. It may not be able to load the files of the project."


def _written_at(path: Path) -> datetime:
    """When it was written. A file that is gone changed its folder at that moment."""
    for place in (path, *path.parents):
        with suppress(FileNotFoundError):
            return datetime.fromtimestamp(place.stat().st_mtime, UTC)
    return datetime.now(UTC)


def _files() -> Mapping[str, Any]:
    root = project_root()
    return project_files(root, domains_folder(root))


async def _job_over(action: Action, job_id: str, tell: Tell) -> Outcome:
    root = project_root()
    await tell("On the lakehouse's computer", job_id)
    waited = 0.0
    while waited < _LONGEST:
        job = await asyncio.to_thread(store.find, root, job_id)
        if job is not None and job.state in store.OVER:
            return await asyncio.to_thread(job_outcome, job)
        helper = await asyncio.to_thread(store.helper_state, root)
        if waited > _APPEARS_WITHIN and (helper is None or not helper.is_there):
            return Outcome(False, "phlo's helper on the lakehouse's computer stopped.")
        await asyncio.sleep(_LOOKS_EVERY)
        waited += _LOOKS_EVERY
    return Outcome(True, "It still runs on the lakehouse's computer.", {"host_job": job_id})


def job_outcome(job: store.Job) -> Outcome:
    """How a job of the lakehouse's computer ended."""
    kind = KINDS.get(job.kind)
    printed = store.lines(project_root(), job.id) if kind is not None and kind.prints else []
    result = job.result if job.result is not None else ("\n".join(printed) or None)
    if job.state == "done":
        return Outcome(True, None, kept(result))
    return Outcome(False, job.said or "It did not work.", kept(result))


async def _look(request: Request, action: Action, given: Mapping[str, Any]) -> Outcome:
    """What that computer sees. It looks only when asked, so the first answer takes a moment."""
    assert action.kind is not None
    call_of(action, given, key="look")  # refuses what does not fit
    query = [
        (name, str(value))
        for name, values in given.items()
        for value in (values if isinstance(values, list) else [values])
    ]
    path = f"/api/v1/host-looks/{action.kind}"
    call = Call("GET", path, {"kind": action.kind}, query, {})
    waited = 0.0
    while waited < _LOOK_ENDS_WITHIN:
        answer = await send(request, call)
        if not answer.ok:
            return Outcome(False, answer.why_not)
        # With the helper gone it is not looking either, and there may be no answer at all.
        if not answer.body["looking"] and answer.body["seen_at"] is not None:
            if answer.body["said"]:
                return Outcome(False, answer.body["said"])
            return Outcome(True, None, kept(answer.body["result"]))
        if not answer.body["helper"]["running"]:
            raise ConflictError(
                "Nothing on the lakehouse's computer is taking requests. "
                "Run `phlo helper start` there, then try again."
            )
        await asyncio.sleep(_LOOKS_EVERY / 2)
        waited += _LOOKS_EVERY / 2
    return Outcome(False, "The lakehouse's computer did not answer in time.")


# -- runs and queries ----------------------------------------------------------------------


def _runs_in(body: Any) -> list[str]:
    """The runs that an answer names, wherever in it they are."""
    found: list[str] = []
    if isinstance(body, dict):
        for name, value in body.items():
            if name == "run_id" and isinstance(value, str):
                found.append(value)
            elif name == "run_ids" and isinstance(value, list):
                found += [one for one in value if isinstance(one, str)]
            else:
                found += _runs_in(value)
    elif isinstance(body, list):
        for one in body:
            found += _runs_in(one)
    return list(dict.fromkeys(found))


async def _runs_over(request: Request, env: str, runs: list[str], body: Any, tell: Tell) -> Outcome:
    one_run = the_action(request.app, "run")
    waiting, failed = list(runs), []
    waited = 0.0
    while waiting and waited < _LONGEST:
        await tell(
            f"Running {runs[0]}"
            if len(runs) == 1
            else f"{len(runs) - len(waiting)} of {len(runs)} runs are over",
            None,
        )
        for run in list(waiting):
            answer = await send(request, call_of(one_run, {"env": env, "run_id": run}, key="look"))
            if not answer.ok:
                if answer.status == 404 and waited > _APPEARS_WITHIN:
                    waiting.remove(run)
                    failed.append(run)
                continue
            if (status := _status_of(answer.body)) in _RUN_ENDED:
                waiting.remove(run)
                if status != _RUN_WORKED:
                    failed.append(run)
        if waiting:
            await asyncio.sleep(_LOOKS_EVERY * 2)
            waited += _LOOKS_EVERY * 2
    result = {"run_ids": runs, "failed": failed, "started": kept(body)}
    if failed:
        which = f"Run {failed[0]}" if len(runs) == 1 else f"{len(failed)} of {len(runs)} runs"
        return Outcome(False, f"{which} did not work. `run_story` says why.", result)
    if waiting:
        return Outcome(True, "It still runs.", result)
    return Outcome(True, None, result)


def _status_of(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    for part in (body, body.get("run"), body.get("item")):
        if isinstance(part, dict) and isinstance(part.get("status"), str):
            return part["status"].upper()
    return None


async def _query_over(request: Request, env: str, body: Any) -> Outcome:
    one_query = the_action(request.app, "query_result")
    pause = 0.1
    while body["status"] in {"queued", "running", "cancelling"}:
        await asyncio.sleep(pause)
        pause = min(pause * 2, 2.0)
        given = {"env": env, "query_id": body["id"]}
        answer = await send(request, call_of(one_query, given, key="look"))
        if not answer.ok:
            return Outcome(False, answer.why_not)
        body = answer.body
    if body["status"] != "completed":
        return Outcome(False, body.get("error") or "The query was stopped.")
    # Whoever asked may not see the rows that the person who approved it may see.
    said = {name: body.get(name) for name in ("id", "said", "warning", "change")}
    return Outcome(
        True, body.get("said"), {**said, "rows": len((body.get("result") or {}).get("rows", []))}
    )


def kept(result: Any) -> Any:
    """A result that is small enough to keep and to give to an agent."""
    size = len(json.dumps(result, default=str))
    if size <= MOST_BYTES:
        return result
    return {
        "too_long": True,
        "bytes": size,
        "message": "The answer is too long to give back. Ask for less, with a limit or a filter.",
    }


async def look(request: Request, action: Action, given: Mapping[str, Any]) -> Outcome:
    """Do something that only reads, for whoever sent ``request``."""

    async def nobody(_said: str, _job: str | None) -> None:
        return None

    if action.runs != "route":
        await require_right(request, action, call_of(action, given, key="look"))
    return await do(request, action, given, was=None, tell=nobody)
