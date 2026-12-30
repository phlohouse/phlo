"""Read the lakehouse for the model, as the person who asks.

Every look goes through the API's own routes with that person's credentials, so
that what they may not see stays out, hidden columns stay hidden, and what the
API records about reading is recorded here too.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import Request

from phlo_api.v1_contract import Environment

# What belongs to the page's own request and not to the person.
_LEFT_OUT = frozenset(
    {"host", "content-length", "content-type", "accept", "accept-encoding", "connection"}
    | {"transfer-encoding", "idempotency-key"}
)
_EXPLAIN_SECONDS = 40.0
_QUERY_SECONDS = 60.0
_GOES_ON = frozenset({"queued", "running", "cancelling"})


class LookupRefused(RuntimeError):
    """It is not there, or not for this person. The message is safe to show."""


@dataclass(frozen=True)
class Lookups:
    """Reads for one person in one environment."""

    app: Any
    env: Environment
    base: str
    headers: Mapping[str, str]
    client: tuple[str, int]

    @classmethod
    def of(cls, request: Request, env: Environment) -> Lookups:
        """Reads as whoever sent ``request``, also when it is long over."""
        return cls(
            app=request.app,
            env=env,
            base=str(request.base_url),
            headers={
                name: value for name, value in request.headers.items() if name not in _LEFT_OUT
            },
            client=(request.client.host, request.client.port) if request.client else ("", 0),
        )

    async def get(self, path: str, /, **asked: Any) -> Any:
        """One read, by its path under ``/api/v1``."""
        return await self._ask("GET", path, asked, None)

    async def post(self, path: str, body: Mapping[str, Any], *, key: str | None = None) -> Any:
        """A read that needs a body, such as asking how a query would run.

        ``key`` is for what is written down once, however often it is sent.
        """
        return await self._ask("POST", path, {}, body, key)

    async def _ask(
        self,
        method: str,
        path: str,
        asked: Mapping[str, Any],
        body: Mapping[str, Any] | None,
        key: str | None = None,
    ) -> Any:
        transport = httpx.ASGITransport(
            app=self.app, client=self.client, raise_app_exceptions=False
        )
        async with httpx.AsyncClient(transport=transport, base_url=self.base) as client:
            answer = await client.request(
                method,
                f"/api/v1/{path}",
                params={"env": self.env, **asked},
                headers={**self.headers, **({"idempotency-key": key} if key else {})},
                json=body,
            )
        if answer.status_code >= 400:
            raise LookupRefused(_why(answer))
        return answer.json()

    async def table(self, asset: str) -> dict[str, Any]:
        """One table, with its columns."""
        return await self.get(f"assets/{quote(asset, safe='/')}")

    async def model_sql(self, asset: str) -> str | None:
        """The SQL that makes a table, when a model does."""
        try:
            return (await self.get(f"transform/models/{quote(asset, safe='/')}/source"))["sql"]
        except LookupRefused:
            return None

    async def engine(self) -> dict[str, Any]:
        """The query engine and the SQL that it speaks."""
        items = (await self.get("query/engines"))["items"]
        if not items:
            raise LookupRefused("This project has no query engine.")
        return items[0]

    async def rows_of(self, sql: str, most: int) -> dict[str, Any]:
        """The first rows of a query. The caller has made sure that it only reads."""
        session = await self.post("queries", {"sql": sql, "row_limit": most})
        until = asyncio.get_running_loop().time() + _QUERY_SECONDS
        while session["status"] in _GOES_ON:
            if asyncio.get_running_loop().time() > until:
                await self.post(f"queries/{session['id']}/cancel", {})
                raise LookupRefused(f"The query took longer than {_QUERY_SECONDS:.0f} seconds.")
            await asyncio.sleep(0.1)
            session = await self.get(f"queries/{session['id']}")
        if session["status"] != "completed" or session["result"] is None:
            raise LookupRefused(session["error"] or "The query did not work.")
        return session["result"]

    async def explain(self, sql: str) -> str | None:
        """Why the engine would not run ``sql``, or None when it would. Nothing runs."""
        engine = await self.engine()
        if not engine.get("can_explain"):
            return None
        try:
            session = await self.post("queries/explain", {"sql": sql})
        except LookupRefused as exc:
            return str(exc)
        until = asyncio.get_running_loop().time() + _EXPLAIN_SECONDS
        while session["status"] in _GOES_ON:
            if asyncio.get_running_loop().time() > until:
                return None
            await asyncio.sleep(0.1)
            session = await self.get(f"queries/{session['id']}")
        if session["status"] == "completed":
            return None
        return session.get("error") or "The engine did not accept it."


def _why(answer: httpx.Response) -> str:
    try:
        said: Any = answer.json()
    except ValueError:
        said = None
    while isinstance(said, dict):
        said = (
            said.get("error")
            if isinstance(said.get("error"), dict)
            else (said.get("message") or said.get("detail") or said.get("error"))
        )
    if answer.status_code in (401, 403) and not (isinstance(said, str) and " " in said):
        return "The person asking may not see this."
    return said if isinstance(said, str) and " " in said else "This could not be looked up."
