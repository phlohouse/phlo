"""The sign-in of ``phlo share``, for an API that runs as a process.

The private network passes ``/phlo-sign-in`` of its address on to one path of the API,
which only the network knows. Whoever comes in by it is asked for nothing: the network
says who they are. Someone with a role gets a cookie, by which Observatory tells the API
who asks. Someone without one gets a page that says so, and nothing else.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from hmac import compare_digest
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi.concurrency import run_in_threadpool
from phlo.capabilities.authentication import NO_AUTH_USER
from phlo.capabilities.private_networks import (
    NotRecognisedError,
    PrivateNetworkError,
    Visitor,
)
from phlo.config.sharing import SESSION_SECONDS, Sharing, SharingUnreadableError, shared
from phlo.logging import get_logger
from phlo.rbac.config import RBACConfigLoader
from phlo.sharing import COOKIE, SIGN_IN_PATH, left_open, network_of, networks
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

logger = get_logger(__name__)

#: Tells Observatory where someone who is not signed in has to go.
SIGN_IN_HEADER = "phlo-sign-in"
_OPEN_TO_ALL = {"/health"}
_LOOK_EVERY = 5.0
# How many times longer than the last look took its answer counts, when that is more.
_TIMES_AS_LONG = 10
_MOVED_ON = "How this project is shared has changed. Run phlo services restart phlo-api."


def with_sharing(app: Any, root: Path) -> Any:
    """``app``, with the sign-in of a shared project, or closed when its address is left open."""
    sharing = shared(root)
    watch = _LeftOpen(root) if sharing is None and _asks_nobody(root) else None

    async def guarded(scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["path"] in _OPEN_TO_ALL:
            await app(scope, receive, send)
            return
        if why := _has_changed(root, sharing) or (await watch.why() if watch else None):
            said = {"code": "backend_unavailable", "message": why}
            await JSONResponse({"error": said}, status_code=503)(scope, receive, send)
            return
        if sharing is None:
            await app(scope, receive, send)
            return
        if compare_digest(scope["path"].encode(), sharing.door.encode()):
            answer = await run_in_threadpool(_sign_in, Request(scope), sharing, root)
            await answer(scope, receive, send)
            return
        await app(scope, receive, _saying_where(send, sharing))

    return guarded


class _LeftOpen:
    """Whether a network still leads to a project that is not shared.

    Its programs come and go while the API runs, and an address can be made by hand. So the
    answer counts for a few seconds only, and a request that comes later waits for a new one.
    """

    def __init__(self, root: Path) -> None:
        self._root = root
        self._networks = networks()
        self._one_at_a_time = asyncio.Lock()
        self._why: str | None = None
        self._until = 0.0

    async def why(self) -> str | None:
        """Why nobody may come in, or None when only this computer gets here."""
        if not self._networks:
            return None
        async with self._one_at_a_time:
            began = time.monotonic()
            if began >= self._until:
                self._why = await run_in_threadpool(self._look)
                ended = time.monotonic()
                # One that is slow to answer must not hold up every request.
                self._until = ended + max(_LOOK_EVERY, _TIMES_AS_LONG * (ended - began))
            return self._why

    def _look(self) -> str | None:
        found = left_open(self._root, self._networks)
        if not found:
            return None
        logger.error("shared_address_left_open", network=found[0].name, port=found[0].port)
        return (
            "This project is not shared, and this computer's private address still leads to its "
            "Observatory. Run phlo share off to close the address, or phlo share on to share it."
        )


def _asks_nobody(root: Path) -> bool:
    """Whether everyone who gets to the API is the administrator, as in a project of one's own."""
    from phlo.config.project import get_configured_authentication_provider_name

    return (get_configured_authentication_provider_name(root) or "static").lower() == "static"


def _has_changed(root: Path, sharing: Sharing | None) -> str | None:
    """Without this, a deleted file would make everyone the administrator at once."""
    try:
        return None if shared(root) == sharing else _MOVED_ON
    except SharingUnreadableError as exc:
        return str(exc)


def _saying_where(send: Any, sharing: Sharing) -> Callable[[Any], Any]:
    """``send``, that tells whoever is refused for not being signed in where to do that."""

    async def said(message: Any) -> None:
        if message["type"] == "http.response.start" and message["status"] == 401:
            MutableHeaders(scope=message)[SIGN_IN_HEADER] = f"{sharing.url}{SIGN_IN_PATH}"
        await send(message)

    return said


def _sign_in(request: Request, sharing: Sharing, root: Path) -> Response:
    if request.method != "GET":
        return _page("Open Observatory in your browser to sign in.", status=405)
    try:
        visitor = _visitor(request, sharing)
    except NotRecognisedError as exc:
        logger.warning("shared_sign_in_refused", reason=str(exc))
        return _page("phlo does not know who you are.", str(exc), status=403)
    except PrivateNetworkError as exc:
        logger.error("shared_sign_in_failed", reason=str(exc))
        return _page("phlo cannot find out who you are right now.", str(exc), status=503)
    if not _roles_of(visitor, root):
        logger.warning("shared_sign_in_refused", reason="no role", subject=visitor.login)
        return _no_role(visitor)
    logger.info("shared_sign_in", subject=visitor.login)
    answer = RedirectResponse(_page_of(request.query_params.get("to", "")), status_code=303)
    answer.set_cookie(
        COOKIE,
        sharing.token_for(visitor.login, visitor.name),
        max_age=SESSION_SECONDS,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )
    return _private(answer)


def _visitor(request: Request, sharing: Sharing) -> Visitor:
    connection = (request.client.host, request.client.port) if request.client else None
    visitor = network_of(sharing).visitor(dict(request.headers), connection)
    if visitor.login == NO_AUTH_USER:
        # The name of whoever is at this computer, whom nobody else can be.
        raise NotRecognisedError(f"Nobody can sign in as {NO_AUTH_USER}.")
    return visitor


def _roles_of(visitor: Visitor, root: Path) -> frozenset[str]:
    rbac = RBACConfigLoader(root).load()
    return rbac.assigned_roles(visitor.login, "user", visitor.login) or frozenset()


def _page_of(wanted: str) -> str:
    """The page to go back to: one of this address, whatever the link says."""
    parts = urlsplit(wanted) if wanted.isprintable() else None
    if parts is None or parts.scheme or parts.netloc or "\\" in wanted:
        return "/"
    if not wanted.startswith("/") or wanted.startswith("//"):
        return "/"
    return quote(wanted, safe="/?&=%#:@!$'()*+,;~[]|-._")


def _no_role(visitor: Visitor) -> Response:
    statement = f'GRANT ROLE viewer TO USER "{visitor.login}"'
    return _page(
        "You have no access to this lakehouse yet.",
        f"You are signed in as {visitor.login}. Ask an administrator to give that name a role. "
        "They can do that on the People and access page, or by running this on the Query page:",
        code=statement,
        status=403,
    )


def _page(title: str, text: str = "", *, code: str = "", status: int) -> Response:
    body = f"<p>{escape(text)}</p>" if text else ""
    body += f"<pre>{escape(code)}</pre>" if code else ""
    return _private(
        HTMLResponse(
            _HTML.format(title=escape(title), body=body),
            status_code=status,
            headers={"content-security-policy": "default-src 'none'; style-src 'unsafe-inline'"},
        )
    )


def _private(answer: Response) -> Response:
    answer.headers["cache-control"] = "no-store"
    answer.headers["referrer-policy"] = "no-referrer"
    return answer


_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 15px/1.6 system-ui, sans-serif; margin: 18vh auto 0; max-width: 34rem;
  padding: 0 1.5rem; }}
h1 {{ font-size: 1.25rem; font-weight: 600; }}
pre {{ border: 1px solid color-mix(in srgb, currentColor 20%, transparent); border-radius: 6px;
  overflow-x: auto; padding: .75rem 1rem; }}
</style>
</head>
<body><main><h1>{title}</h1>{body}</main></body>
</html>
"""
