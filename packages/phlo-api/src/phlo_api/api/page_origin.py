"""Where the page that asks is open: at the lakehouse's own computer, or somewhere else.

Observatory's server passes on what the browser said about the page, in headers that start
with ``phlo-page-``. A program that asks the API itself says it in the usual headers.
"""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import Request
from phlo.capabilities.authentication import NO_AUTH_USER
from phlo.config.sharing import RECORD
from phlo.hostjobs import usage
from phlo.hostjobs.reach import UNKNOWN, is_this_computer

# Names that only a private network gives out, so no website can point one at this computer.
_PRIVATE_NAMES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")
_PASSED_ON = ("x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded", "via")
_ELSEWHERE = "Open Observatory there, at an address like localhost."


def signed_in(auth: dict[str, Any]) -> bool:
    """Whether someone proved who they are. A plain lakehouse takes everyone for one user."""
    return auth["subject"] not in {NO_AUTH_USER, "development:anonymous"}


def _name(host: str) -> str:
    name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name.strip("[]").split("]", 1)[0].lower().rstrip(".")


def is_private(host: str) -> bool:
    """Whether no website could have this address or name."""
    name = _name(host)
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return "." not in name or name.endswith(_PRIVATE_NAMES)
    return True


def why_not_from_here(request: Request, auth: dict[str, Any], root: Path) -> str | None:
    """Why this page may not hand out a shell or a password, or None when it may.

    It may when only the lakehouse's own computer can open it: no service listens to
    others, and the browser asked for a name that always means the computer it runs on.
    """
    if (root / RECORD).exists():
        # Other people sign in too, and a request can claim to be about any page.
        return "Observatory is shared, so it opens no terminals and shows no passwords."
    headers = request.headers
    host = headers.get("host", "")
    page = headers.get("phlo-page-host", host)
    origin = headers.get("phlo-page-origin")
    if (
        headers.get("origin")
        or not is_private(host)
        or not is_this_computer(_name(page))
        or (origin and urlsplit(origin).netloc != page)
    ):
        return _ELSEWHERE
    passed_on = headers.get("phlo-page-passed-on") or next(
        filter(None, map(headers.get, _PASSED_ON)), None
    )
    # The sign-in in front of Observatory passes requests on too. Without sign-in, whatever
    # does that may bring in people from elsewhere.
    if passed_on and not signed_in(auth):
        return "Something passes this page on, so others may be able to open it."
    seen = usage.seen_now(root)
    return seen.others_can if seen else UNKNOWN
