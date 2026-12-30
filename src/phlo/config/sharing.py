"""What ``phlo share`` keeps on this computer, and the tokens that people get by it.

``.phlo/sharing.json`` is about this computer and not about the project, so it is not in Git.
While it is there, the API takes nobody for the local user. :mod:`phlo.sharing` has the rest.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

RECORD = Path(".phlo/sharing.json")
VISIT = Path(".phlo/state/shared-visit")
#: The authentication provider that is used while a project is shared.
PROVIDER = "shared"
ISSUER = "phlo-share"
#: Where the API signs people in. Nobody gets anything else there.
DOORS = "/share/"
#: Observatory says this of what a page out of sight asks by itself, such as whether there is
#: news. A tab that someone forgot is no visit, and must not keep a machine awake.
NOBODY_LOOKS = "phlo-nobody-looks"
SESSION_SECONDS = 12 * 3600
_VISIT_EVERY = 60.0


class SharingUnreadableError(ValueError):
    """The file is there and does not say what it should."""


@dataclass(frozen=True, slots=True)
class Sharing:
    """How this computer shares Observatory."""

    # The capability that passes requests on, such as ``tailscale``.
    network: str
    # What people type, without the scheme: ``shop.example.ts.net`` or with ``:8443``.
    address: str
    port: int
    key: str
    options: dict[str, str] = field(default_factory=dict)

    @property
    def url(self) -> str:
        """The address of Observatory for people in the network."""
        return f"https://{self.address}"

    @property
    def door(self) -> str:
        """The path of the API that signs people in. It is made from the key, which it hides."""
        return f"{DOORS}{self._derived('door')}"

    def _derived(self, purpose: str) -> str:
        return hmac.new(self.key.encode(), purpose.encode(), hashlib.sha256).hexdigest()

    def token_for(
        self,
        login: str,
        name: str | None = None,
        *,
        email: str | None = None,
        seconds: int = SESSION_SECONDS,
    ) -> str:
        """What someone shows from now on to say that they are this person."""
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": self.address,
            "sub": login,
            "email": email or login,
            "name": name or "",
            "iat": now,
            "exp": now + seconds,
            "jti": secrets.token_urlsafe(16),
        }
        signed = ".".join(_encoded(part) for part in ({"alg": "HS256", "typ": "JWT"}, claims))
        signature = hmac.new(self.token_key.encode(), signed.encode(), hashlib.sha256).digest()
        return f"{signed}.{_base64(signature)}"

    @property
    def token_key(self) -> str:
        """What the tokens are signed with."""
        return self._derived("tokens")


def new_key() -> str:
    """A key that nobody can guess."""
    return secrets.token_urlsafe(32)


def _base64(content: bytes) -> str:
    return base64.urlsafe_b64encode(content).decode("ascii").rstrip("=")


def _encoded(part: Mapping[str, Any]) -> str:
    return _base64(json.dumps(part, separators=(",", ":")).encode())


def shared(root: Path) -> Sharing | None:
    """How this project is shared, or None when it is not.

    Raises :class:`SharingUnreadableError` rather than taking a broken file for none:
    without sharing, everyone is the administrator.
    """
    path = root / RECORD
    try:
        content = path.read_text("utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise SharingUnreadableError(f"{RECORD} cannot be read: {exc}") from exc
    try:
        kept = json.loads(content)
        sharing = Sharing(
            network=str(kept["network"]),
            address=str(kept["address"]),
            port=int(kept["port"]),
            key=str(kept["key"]),
            options={str(name): str(value) for name, value in kept["options"].items()},
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SharingUnreadableError(
            f"{RECORD} is damaged. Run phlo share off, and then phlo share on."
        ) from exc
    if len(sharing.key) < 32:
        raise SharingUnreadableError(f"{RECORD} has no usable key. Run phlo share off.")
    return sharing


def last_visit(root: Path) -> datetime | None:
    """When someone last used the shared address, to the minute."""
    try:
        return datetime.fromtimestamp((root / VISIT).stat().st_mtime, UTC)
    except OSError:
        return None


def someone_came(root: Path) -> None:
    """Remember that a person used the shared address just now."""
    mark = root / VISIT
    with contextlib.suppress(OSError):
        if mark.exists() and time.time() - mark.stat().st_mtime < _VISIT_EVERY:
            return
        mark.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        mark.touch(mode=0o600)
