"""One request to the API's own routes, made for a person who is asking it something.

Nothing here knows what anybody may do. A request goes through the same door as one from a
page, with the headers of the person it is for, so sign-in, roles, scopes, rate limits, the
checks of the route itself and the audit log all count as they always do.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import Request
from starlette.requests import Request as PlainRequest

from phlo_api.actions.catalogue import Action, Call
from phlo_api.security_manifest import enforce_http_operation

# What belongs to the request that came in, and not to the person who sent it.
_NOT_THEIRS = frozenset(
    {
        "accept",
        "accept-encoding",
        "connection",
        "content-length",
        "content-type",
        "expected-version",
        "idempotency-key",
        "if-match",
        "transfer-encoding",
        "x-phlo-upload-name",
        "x-request-id",
    }
)
#: The most of an answer that anyone gets back here.
MOST_BYTES = 200_000


@dataclass(frozen=True)
class Answer:
    status: int
    # JSON, or text where the route gives something else.
    body: Any

    @property
    def ok(self) -> bool:
        return self.status < 400

    @property
    def why_not(self) -> str:
        """Why it was refused, as the route says it."""
        error = self.body.get("error") if isinstance(self.body, dict) else None
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or "It did not work.")
        return str(self.body)[:500] or f"It did not work ({self.status})."


def _headers(request: Request, call: Call) -> list[tuple[str, str]]:
    theirs = [(name, value) for name, value in request.headers.items() if name not in _NOT_THEIRS]
    return [*theirs, *call.headers.items(), ("accept", "application/json")]


def _content(call: Call) -> bytes | None:
    if call.body is None:
        return None
    return call.body.encode() if call.text else json.dumps(call.body).encode()


async def send(request: Request, call: Call) -> Answer:
    """Make the request as whoever sent ``request``."""
    headers, content = _headers(request, call), _content(call)
    if content is not None and not call.text:
        headers.append(("content-type", "application/json"))
    client = request.client
    transport = httpx.ASGITransport(
        app=request.app,
        raise_app_exceptions=False,
        client=(client.host, client.port) if client else ("127.0.0.1", 0),
    )
    query = f"?{urlencode(call.query)}" if call.query else ""

    async def go() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=transport, base_url=str(request.base_url), timeout=None
        ) as api:
            return await api.request(
                call.method, f"{call.path}{query}", headers=headers, content=content
            )

    # In a task of its own, so that what it says about who is asking stays there.
    response = await asyncio.create_task(go())
    return Answer(response.status_code, _body(response))


def _body(response: httpx.Response) -> Any:
    if response.status_code == 204 or not response.content:
        return None
    if "json" in response.headers.get("content-type", ""):
        return response.json()
    return response.text


async def require_right(request: Request, action: Action, call: Call) -> None:
    """Refuse an action that whoever sent ``request`` may not do themselves."""
    content = _content(call) or b""
    scope = {
        **request.scope,
        "method": call.method,
        "path": call.path,
        "raw_path": call.path.encode(),
        "query_string": urlencode(call.query).encode(),
        "path_params": call.path_params,
        "headers": [
            (name.lower().encode("latin-1"), value.encode("latin-1"))
            for name, value in [*_headers(request, call), ("content-type", "application/json")]
        ],
        # Who is asking is worked out afresh, and nothing of this request is left behind.
        "state": {},
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": content, "more_body": False}

    await enforce_http_operation(PlainRequest(scope, receive), action.spec, call.path_params)
