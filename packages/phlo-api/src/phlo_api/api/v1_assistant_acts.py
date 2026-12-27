"""Do what the chat offered, once the person who asked presses its button.

What happens is what was kept with the answer, never what a request says, so nobody can
approve one thing and get another. Each offer still asks for the same rights as doing it
on its own page, and leaves the same records.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Path, Query, Request
from phlo.asks import Ask
from phlo.hostjobs import store
from phlo.hostjobs.kinds import KINDS
from phlo.project_files import NEW, digest

from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.api.page_origin import why_not_from_here
from phlo_api.api.v1_assistant import AskView, _person, _store, view_of
from phlo_api.api.v1_changes import NewChange, NewText, keep_change, put_live, review_required
from phlo_api.api.v1_host_jobs import ask_host, require_helper
from phlo_api.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PhloApiError,
    UnprocessableInputError,
)
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, enforce_http_operation
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 assistant"])

_KINDS = {"load": "runs.many", "file": "files.write", "command": "commands.run"}
_LOADS = ("tables", "first_day", "last_day", "onwards")


class Doing(WireModel):
    # Keep the change to the models without putting it live, to try or to review it first.
    keep: bool = False


async def _offer(request: Request, ask_id: str, number: int) -> tuple[Ask, dict[str, Any]]:
    ask = await asyncio.to_thread(_store().find, ask_id, _person(request))
    offers = (ask.result or {}).get("offers", []) if ask else []
    if ask is None or number >= len(offers):
        raise NotFoundError("There is no such offer.")
    if ask.state == "working":
        raise ConflictError("The answer is still being written.")
    return ask, offers[number]


async def _claim(ask: Ask, number: int, field: str, was: str | None) -> None:
    """Keep two clicks from doing it twice."""
    if not await asyncio.to_thread(_store().change_offer, ask.id, number, field, was, "asked"):
        raise ConflictError("Someone just did this, in another window or with a second click.")


async def _is_running_or_done(job_id: str | None) -> bool:
    if job_id is None:
        return False
    if job_id == "asked":
        return True
    job = await asyncio.to_thread(store.find, project_root(), job_id)
    return job is None or job.state not in {"failed", "refused", "interrupted"}


async def _host_does(
    request: Request, ask: Ask, number: int, field: str, kind: str, details: dict[str, Any]
) -> None:
    """Ask the host, and write down which of its jobs this is."""
    auth = require_scope(request, "admin")
    if KINDS[kind].only_here and (
        why := await asyncio.to_thread(why_not_from_here, request, auth, project_root())
    ):
        raise ForbiddenError(f"This works only at the lakehouse's own computer. {why}")
    await require_helper()
    was = ask.result["offers"][number].get(field) if ask.result else None
    await _claim(ask, number, field, was)
    try:
        job = await ask_host(auth, kind, details)
    except BaseException:
        await asyncio.to_thread(_store().change_offer, ask.id, number, field, "asked", was)
        raise
    await asyncio.to_thread(_store().change_offer, ask.id, number, field, "asked", job["id"])


@router.post("/assistant/asks/{ask_id}/offers/{number}/do", response_model=AskView, status_code=202)
async def v1_assistant_offer_do(
    request: Request,
    ask_id: str,
    body: Doing,
    number: int = Path(ge=0, le=99),
    env: Environment = Query(),
) -> dict[str, Any]:
    """Do one of the things that an answer in the chat offered."""
    ask, offer = await _offer(request, ask_id, number)
    if offer["change"] or await _is_running_or_done(offer["job"]):
        raise ConflictError("This was done already.")
    kind = offer["kind"]
    if kind == "models":
        await _change_models(request, env, ask, number, offer, keep=body.keep)
    elif kind == "file":
        file = offer["files"][0]
        details = {
            "path": file["path"],
            "was": _digest(file["before"]),
            "content": file["content"],
        }
        await _host_does(request, ask, number, "job", _KINDS[kind], details)
    else:
        names = _LOADS if kind == "load" else ("command",)
        details = {name: offer[name] for name in names}
        await _host_does(request, ask, number, "job", _KINDS[kind], details)
    return await _seen(request, ask_id)


@router.post(
    "/assistant/asks/{ask_id}/offers/{number}/undo", response_model=AskView, status_code=202
)
async def v1_assistant_offer_undo(
    request: Request,
    ask_id: str,
    number: int = Path(ge=0, le=99),
    env: Environment = Query(),
) -> dict[str, Any]:
    """Write back what a file said before the chat's change to it."""
    ask, offer = await _offer(request, ask_id, number)
    if offer["kind"] != "file":
        raise UnprocessableInputError("Only a change to a file can be undone here.")
    done = await asyncio.to_thread(store.find, project_root(), offer["job"] or "")
    if done is None or done.state != "done":
        raise ConflictError("It was not done, so there is nothing to undo.")
    if await _is_running_or_done(offer["undo_job"]):
        raise ConflictError("This was undone already.")
    file = offer["files"][0]
    details = {
        "path": file["path"],
        "was": _digest(file["content"]),
        "content": file["before"],
    }
    await _host_does(request, ask, number, "undo_job", _KINDS["file"], details)
    return await _seen(request, ask_id)


async def _change_models(
    request: Request, env: Environment, ask: Ask, number: int, offer: dict[str, Any], *, keep: bool
) -> None:
    """Keep the new SQL as a change, and put it live where the project and the person allow it."""
    first, *others = (NewText(model=file["model"], sql=file["content"]) for file in offer["files"])
    note = offer["why"] or "Suggested by Ask phlo"
    # The rights of the pages that do the same.
    await enforce_http_operation(request, HTTP_ROUTE_MANIFEST["v1_change_create"], {"env": env})
    await _claim(ask, number, "change", None)
    try:
        body = NewChange(model=first.model, sql=first.sql, also=others, note=note)
        before = {file["model"]: file["before"] for file in offer["files"]}
        change = (await keep_change(request, body, env, written_for=before))["id"]
    except BaseException:
        await asyncio.to_thread(_store().change_offer, ask.id, number, "change", "asked", None)
        raise
    await asyncio.to_thread(_store().change_offer, ask.id, number, "change", "asked", change)
    if keep or await asyncio.to_thread(review_required, project_root()):
        return
    try:
        await enforce_http_operation(request, HTTP_ROUTE_MANIFEST["v1_change_live"], {"env": env})
        job = await put_live(request, change)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return
    except PhloApiError as exc:
        exc.message = f"{exc.message} Nothing is lost: it is kept as change {change}."
        raise
    await asyncio.to_thread(_store().change_offer, ask.id, number, "job", None, job["id"])


def _digest(text: str | None) -> str:
    return NEW if text is None else digest(text)


async def _seen(request: Request, ask_id: str) -> dict[str, Any]:
    ask = await asyncio.to_thread(_store().find, ask_id, _person(request))
    if ask is None:
        raise NotFoundError("There is no such question.")
    return view_of(ask)


__all__ = ["router"]
