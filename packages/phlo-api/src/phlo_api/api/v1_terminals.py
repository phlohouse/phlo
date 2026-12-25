"""Terminals on the lakehouse's computer, for administrators, where phlo.yaml allows them.

The API has no shell. It writes down what someone types, and passes on what the
terminal's own process on the host says (:mod:`phlo.hostjobs.terminals`).
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from time import monotonic
from typing import Any

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from phlo.capabilities.authentication import NO_AUTH_USER
from phlo.hostjobs import store, terminals
from pydantic import Field

from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    project_root,
    require_scope,
)
from phlo_api.api.v1_host_jobs import can_start_helper
from phlo_api.errors import ConflictError, ForbiddenError, NotFoundError
from phlo_api.v1_contract import WireModel

router = APIRouter(tags=["v1 terminals"])

_ID = re.compile(r"[0-9a-f]{32}")
# A stream ends after this long and the page asks again, so that access is checked again.
_STREAM_SECONDS = 60.0
_LOOK_EVERY = 1.0
_SAY_HERE_EVERY = 10.0
_QUICK = 0.015
_CALM = 0.1
_CALM_AFTER = 5.0
_OPENS_WITHIN = 10.0
# Names that only a private network gives out, so no website can point one at this computer.
_PRIVATE_NAMES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class TerminalSize(WireModel):
    columns: int = Field(ge=2, le=1000)
    rows: int = Field(ge=1, le=1000)


class OpenTerminal(WireModel):
    id: str
    opened_at: datetime


class Terminals(WireModel):
    # Whether phlo.yaml allows them. Only someone on the lakehouse's computer can change that.
    on: bool
    # Whether the process on the host is there to open one.
    helper_running: bool
    # Whether the API can start that process. One in a container cannot.
    can_start_helper: bool
    # Whether people sign in. Without that, whoever reaches this page gets the shell.
    signed_in: bool
    # Those of the person who asks.
    items: list[OpenTerminal]


class TerminalInput(WireModel):
    typed: str | None = Field(default=None, max_length=terminals.MOST_TYPED)
    size: TerminalSize | None = None


def _is_private(host: str) -> bool:
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    name = name.strip("[]").split("]", 1)[0].lower().rstrip(".")
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return "." not in name or name.endswith(_PRIVATE_NAMES)
    return True


def _who(request: Request) -> dict[str, Any]:
    """The administrator who asks, through Observatory or a program.

    A browser says which website a request comes from, and Observatory's server does not, so
    a request with ``Origin`` is another website trying. Without sign-in, a website could also
    point its own name at this computer, so then only names that no website can have count.
    """
    auth = require_scope(request, "admin")
    if request.headers.get("origin"):
        raise ForbiddenError("A terminal opens only from Observatory.")
    hosts = [request.headers.get("host", ""), request.headers.get("phlo-page-host", "localhost")]
    if not _signed_in(auth) and not all(map(_is_private, hosts)):
        raise ForbiddenError(
            "A lakehouse without sign-in opens a terminal only at an address like localhost, "
            "or by its IP address."
        )
    return auth


def _signed_in(auth: dict[str, Any]) -> bool:
    """Whether someone proved who they are. A plain lakehouse takes everyone for one user."""
    return auth["subject"] not in {NO_AUTH_USER, "development:anonymous"}


def _mine(root: Path, terminal_id: str, auth: dict[str, Any]) -> terminals.Terminal:
    """A terminal of this person. Nobody sees or types in someone else's."""
    if not terminals.are_on(root):
        raise ConflictError("Terminals are turned off.")
    found = terminals.find(root, terminal_id) if _ID.fullmatch(terminal_id) else None
    if found is None or found.asked_by != auth["subject"]:
        raise NotFoundError("There is no such terminal.")
    return found


@router.get("/host-terminals", response_model=Terminals)
async def v1_terminals(request: Request) -> dict[str, Any]:
    """Whether someone can open a terminal, and which they have open."""
    auth = require_scope(request, "admin")
    root = project_root()
    state = await asyncio.to_thread(store.helper_state, root)
    on = await asyncio.to_thread(terminals.are_on, root)
    found = await asyncio.to_thread(terminals.everything, root) if on else []
    return {
        "on": on,
        "helper_running": bool(state and state.is_there),
        "can_start_helper": can_start_helper(),
        "signed_in": _signed_in(auth),
        "items": [
            {"id": one.id, "opened_at": one.opened_at}
            for one in reversed(found)
            if one.is_open and one.asked_by == auth["subject"]
        ],
    }


@router.post("/host-terminals", response_model=OpenTerminal, status_code=201)
async def v1_terminal_open(request: Request, body: TerminalSize) -> dict[str, Any]:
    """Open a terminal: a shell of the person who started phlo."""
    auth = _who(request)
    enforce_rate_limit(auth["subject"], "host_terminals.open")
    root = project_root()
    if not await asyncio.to_thread(terminals.are_on, root):
        raise ConflictError(
            "Terminals are turned off. "
            "Run `phlo settings set terminal.enabled=true` on the lakehouse's computer."
        )
    state = await asyncio.to_thread(store.helper_state, root)
    if state is None or not state.is_there:
        raise ConflictError(
            "Nothing on the lakehouse's computer is taking requests. "
            "Run `phlo helper start` there, then try again."
        )
    everyones = await asyncio.to_thread(terminals.everything, root)
    if sum(one.is_open for one in everyones) >= terminals.MOST_OPEN:
        raise ConflictError(f"{terminals.MOST_OPEN} terminals are open already. Close one first.")
    size = terminals.Size(columns=body.columns, rows=body.rows)
    opening = await asyncio.to_thread(terminals.ask, root, auth["subject"], size)
    audit_operation(
        operation="host_terminals.open", target=opening.id, dry_run=False, auth=auth, payload={}
    )
    until = monotonic() + _OPENS_WITHIN
    while monotonic() < until:
        if found := await asyncio.to_thread(terminals.find, root, opening.id):
            return {"id": found.id, "opened_at": found.opened_at}
        await asyncio.sleep(0.05)
    raise ConflictError("The terminal did not open. The helper's log says why.")


@router.get(
    "/host-terminals/{terminal_id}/output",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def v1_terminal_output(
    request: Request, terminal_id: str, start: int = Query(default=0, ge=0)
) -> Response:
    """What the shell says from ``start`` on, as it says it.

    ``phlo-terminal-start`` says where it really begins: later than asked when the older
    words are gone. Ask again from the last byte when it ends. It answers 204 when the
    terminal has ended and there is nothing more, with the reason in ``phlo-terminal-said``
    where the shell did not end by itself.
    """
    auth = _who(request)
    root = project_root()
    found = await asyncio.to_thread(_mine, root, terminal_id, auth)
    first = await asyncio.to_thread(terminals.listen, root, terminal_id, start)
    if not first.content and not found.is_open:
        why = found.said if found.ended_at else "It was cut off."
        return Response(status_code=204, headers={"phlo-terminal-said": why} if why else None)
    now = await asyncio.to_thread(terminals.said_so_far, root, terminal_id)

    async def stream() -> AsyncIterator[bytes]:
        at, words = first.start, first
        ends_at = monotonic() + _STREAM_SECONDS
        spoke_at, looked_at, said_here_at = monotonic(), 0.0, 0.0
        while True:
            if words.start != at:
                return  # Too far behind. The page starts again from what is still there.
            if words.content:
                yield words.content
                at, spoke_at = words.end, monotonic()
            moment = monotonic()
            if moment > ends_at or await request.is_disconnected():
                return
            if moment - looked_at > _LOOK_EVERY:
                looked_at = moment
                state = await asyncio.to_thread(terminals.find, root, terminal_id)
                if state is None or not state.is_open:
                    return
            if moment - said_here_at > _SAY_HERE_EVERY:
                said_here_at = moment
                await asyncio.to_thread(terminals.tell, root, terminal_id, here=True)
            await asyncio.sleep(_QUICK if moment - spoke_at < _CALM_AFTER else _CALM)
            words = await asyncio.to_thread(terminals.listen, root, terminal_id, at)

    return StreamingResponse(
        stream(),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "phlo-terminal-start": str(first.start),
            # What comes before this was said before the page asked.
            "phlo-terminal-now": str(now),
        },
    )


@router.post("/host-terminals/{terminal_id}/input", status_code=204)
async def v1_terminal_input(request: Request, terminal_id: str, body: TerminalInput) -> Response:
    """Type in a terminal, or tell it how large it is now."""
    auth = _who(request)
    root = project_root()
    found = await asyncio.to_thread(_mine, root, terminal_id, auth)
    if not found.is_open:
        raise ConflictError("This terminal has ended.")
    what = body.model_dump(exclude_none=True)
    await asyncio.to_thread(terminals.tell, root, terminal_id, **what)
    return Response(status_code=204)


@router.delete("/host-terminals/{terminal_id}", status_code=204)
async def v1_terminal_close(request: Request, terminal_id: str) -> Response:
    """Close a terminal, and end what runs in it."""
    auth = _who(request)
    root = project_root()
    found = await asyncio.to_thread(_mine, root, terminal_id, auth)
    if found.is_open:
        await asyncio.to_thread(terminals.tell, root, terminal_id, close=True)
        audit_operation(
            operation="host_terminals.close",
            target=terminal_id,
            dry_run=False,
            auth=auth,
            payload={},
        )
    return Response(status_code=204)
