"""Do what the chat offered, once the person who asked presses its button.

This is for new texts of models and for descriptions, which become a change that people can
try and review. Everything else that the chat offers is a request like any other agent's
(:mod:`phlo_api.assistant.acting`). What happens is what was kept with the answer, never what
a request says, so nobody can approve one thing and get another. Each offer still asks for
the same rights as doing it on its own page, and leaves the same records.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Path, Query, Request
from phlo.asks import Ask
from phlo.hostjobs import store
from pydantic import Field

from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1_assistant import AskView, _person, _store, view_of
from phlo_api.api.v1_changes import NewChange, NewText, keep_change, put_live, review_required
from phlo_api.api.v1_descriptions import NewDescriptions, Words, keep_descriptions
from phlo_api.errors import (
    ConflictError,
    NotFoundError,
    PhloApiError,
    UnprocessableInputError,
)
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, enforce_http_operation
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 assistant"])


_WRITTEN = frozenset({"models", "descriptions"})


class OwnWords(WireModel):
    asset_id: str = Field(max_length=512)
    # None for the table itself.
    column: str | None = Field(default=None, max_length=512)
    text: Words


class Doing(WireModel):
    # Keep the change to the models without putting it live, to try or to review it first.
    keep: bool = False
    # For descriptions: what each one says now that the person has looked at them, or an empty
    # text to leave it out. One that is not named here is saved as it was drafted.
    words: list[OwnWords] = Field(default_factory=list, max_length=20_000)


async def _offer(
    request: Request, ask_id: str, number: int, kinds: frozenset[str] = _WRITTEN
) -> tuple[Ask, dict[str, Any]]:
    ask = await asyncio.to_thread(_store().find, ask_id, _person(request))
    offers = (ask.result or {}).get("offers", []) if ask else []
    if ask is None or number >= len(offers):
        raise NotFoundError("There is no such offer.")
    if ask.state == "working" and not ask.given.get("approve_all"):
        raise ConflictError("The answer is still being written.")
    if offers[number]["kind"] not in kinds:
        raise ConflictError("This is decided about under Agent requests.")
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
    return job is None or job.state not in {"failed", "refused", "stopped", "interrupted"}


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
    if offer["change"] not in {None, "asked"} and offer["job"] is None and not body.keep:
        # It was kept to try first, and now it may go live.
        await _go_live(request, env, ask, number, offer["change"])
        return await _seen(request, ask_id)
    if offer["change"] or await _is_running_or_done(offer["job"]):
        raise ConflictError("This was done already.")
    if offer["dismissed"]:
        raise ConflictError("You said no to this.")
    if offer["kind"] == "models":
        await _change_models(request, env, ask, number, offer, keep=body.keep)
    else:
        await _describe(request, env, ask, number, offer, body.words)
    return await _seen(request, ask_id)


@router.post("/assistant/asks/{ask_id}/offers/{number}/dismiss", response_model=AskView)
async def v1_assistant_offer_dismiss(
    request: Request, ask_id: str, number: int = Path(ge=0, le=99), env: Environment = Query()
) -> dict[str, Any]:
    """Say no to something that an answer in the chat offered, so that it is out of the way."""
    ask, offer = await _offer(request, ask_id, number, _WRITTEN | {"web"})
    if (
        offer.get("change")
        or offer.get("done")
        or not await asyncio.to_thread(
            _store().change_offer, ask.id, number, "dismissed", False, True
        )
    ):
        raise ConflictError("This was decided already.")
    return await _seen(request, ask_id)


async def _change_models(
    request: Request, env: Environment, ask: Ask, number: int, offer: dict[str, Any], *, keep: bool
) -> None:
    """Change models to the SQL that was offered."""
    first, *others = (NewText(model=file["model"], sql=file["content"]) for file in offer["files"])
    note = offer["why"] or "Suggested by Ask phlo"

    async def write() -> dict[str, Any]:
        body = NewChange(model=first.model, sql=first.sql, also=others, note=note)
        before = {file["model"]: file["before"] for file in offer["files"]}
        return await keep_change(request, body, env, written_for=before)

    await _put_live(request, env, ask, number, "v1_change_create", write, keep=keep)


async def _describe(
    request: Request,
    env: Environment,
    ask: Ask,
    number: int,
    offer: dict[str, Any],
    own: list[OwnWords],
) -> None:
    """Save the drafts, with the words that the person put in their place."""
    drafts = {
        (table["asset_id"], one.get("name")): one
        for table in offer["tables"]
        for one in ([table["description"]] if table["description"] else []) + table["columns"]
    }
    texts = {key: draft["text"] for key, draft in drafts.items()}
    for word in own:
        if (word.asset_id, word.column) not in texts:
            raise UnprocessableInputError(
                f"There is no draft for {word.column or word.asset_id} in this offer."
            )
        texts[word.asset_id, word.column] = word.text
    said: dict[str, NewDescriptions] = {}
    for (asset, column), text in texts.items():
        if not text:
            continue
        table = said.setdefault(asset, NewDescriptions(asset_id=asset))
        if column is None:
            table.description = text
        else:
            table.columns[column] = text
    if not said:
        raise UnprocessableInputError("All of them are left out, so there is nothing to save.")

    async def write() -> dict[str, Any]:
        before = {key: draft["before"] for key, draft in drafts.items()}
        change = await keep_descriptions(request, env, list(said.values()), before)
        # The chat shows, and goes on from, what was saved and not what was drafted.
        saved = [
            _as_saved(table, said[table["asset_id"]])
            for table in offer["tables"]
            if table["asset_id"] in said
        ]
        await asyncio.to_thread(
            _store().change_offer, ask.id, number, "tables", offer["tables"], saved
        )
        return change

    await _put_live(request, env, ask, number, "v1_descriptions_save", write)


def _as_saved(table: dict[str, Any], said: NewDescriptions) -> dict[str, Any]:
    about = table["description"]
    return {
        **table,
        "description": {**about, "text": said.description} if said.description else None,
        "columns": [
            {**one, "text": said.columns[one["name"]]}
            for one in table["columns"]
            if one["name"] in said.columns
        ],
    }


async def _put_live(
    request: Request,
    env: Environment,
    ask: Ask,
    number: int,
    route: str,
    write: Callable[[], Awaitable[dict[str, Any]]],
    *,
    keep: bool = False,
) -> None:
    """``write`` a change, and put it live where the project and the person allow it."""
    # The rights of the page that does the same.
    await enforce_http_operation(request, HTTP_ROUTE_MANIFEST[route], {"env": env})
    await _claim(ask, number, "change", None)
    try:
        change = (await write())["id"]
    except BaseException:
        await asyncio.to_thread(_store().change_offer, ask.id, number, "change", "asked", None)
        raise
    await asyncio.to_thread(_store().change_offer, ask.id, number, "change", "asked", change)
    if not keep:
        await _go_live(request, env, ask, number, change)


async def _go_live(request: Request, env: Environment, ask: Ask, number: int, change: str) -> None:
    """Put a kept change live, unless someone has to review it first."""
    if await asyncio.to_thread(review_required, project_root()):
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


async def _seen(request: Request, ask_id: str) -> dict[str, Any]:
    ask = await asyncio.to_thread(_store().find, ask_id, _person(request))
    if ask is None:
        raise NotFoundError("There is no such question.")
    return view_of(ask)


__all__ = ["router"]
