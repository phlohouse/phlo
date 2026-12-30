"""Fly.io's Machines API, for one app.

Only the standard library: this file also runs on the small machine that wakes the project,
which has Python and nothing else.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

if TYPE_CHECKING:
    from collections.abc import Mapping

PUBLIC = "https://api.machines.dev"
PROJECT_MACHINE = "project"
# On the project's machine: when it has to be started next.
WAKE_AT = "phlo_wake_at"
# The variable with the token that may change this app only.
TOKEN_VARIABLE = "PHLO_FLY_TOKEN"
_MACAROONS = ("fm1r_", "fm1a_", "fm2_")


class FlyError(Exception):
    """Fly.io refused something, or did not answer. ``status`` is 0 without an answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def authorization(token: str) -> str:
    """The header for a token, of either kind that Fly.io hands out."""
    token = token.strip()
    if " " in token:
        return token
    return f"{'FlyV1' if token.startswith(_MACAROONS) else 'Bearer'} {token}"


def base_url() -> str:
    """Where the API is. flyctl reads the same variable."""
    return os.environ.get("FLY_FLAPS_BASE_URL", PUBLIC).rstrip("/")


class App:
    """One app and what is in it."""

    def __init__(self, name: str, token: str, *, base: str | None = None) -> None:
        self.name = name
        self._authorization = authorization(token)
        self._base = base or base_url()

    def _call(
        self, method: str, path: str, body: Mapping[str, Any] | None = None, *, seconds: float = 60
    ) -> Any:
        request = urllib.request.Request(  # noqa: S310  # reason: the address is the API's, not a person's
            f"{self._base}/v1/apps{path}",
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": self._authorization,
                "Content-Type": "application/json",
                "User-Agent": "phlo",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=seconds) as answer:  # noqa: S310  # reason: as above
                said = answer.read()
        except urllib.error.HTTPError as exc:
            with exc:
                raise FlyError(exc.code, _reason(exc)) from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise FlyError(0, f"no answer from Fly.io: {getattr(exc, 'reason', exc)}") from exc
        return json.loads(said) if said.strip() else None

    def _own(self, method: str, path: str = "", *arguments: Any, **options: Any) -> Any:
        return self._call(method, f"/{quote(self.name, safe='')}{path}", *arguments, **options)

    # -- the app

    def exists(self) -> bool:
        """Whether the app is there, and this account's."""
        try:
            self._own("GET")
        except FlyError as exc:
            if exc.status == 404:
                return False
            raise
        return True

    def make(self, organisation: str) -> None:
        """Make the app, on a private network of its own."""
        self._call("POST", "", {"name": self.name, "org_slug": organisation, "network": self.name})

    def delete(self) -> None:
        """Delete the app, its machines and its volumes."""
        self._own("DELETE", "?force=true")

    # -- secrets

    def secret_names(self) -> set[str]:
        """Names only; the API does not show values."""
        said = self._own("GET", "/secrets") or {}
        return {item["name"] for item in said.get("secrets") or []}

    def set_secrets(self, values: Mapping[str, str]) -> int | None:
        """Set them, and return the version that a machine must have to see them."""
        said = self._own("POST", "/secrets", {"values": dict(values)}) or {}
        return said.get("version")

    # -- volumes

    def volumes(self) -> list[dict[str, Any]]:
        """The app's disks, without those that are being deleted."""
        gone = {"destroying", "destroyed", "pending_destroy", "scheduling_destroy"}
        return [item for item in self._own("GET", "/volumes") or [] if item["state"] not in gone]

    def make_volume(self, settings: Mapping[str, Any]) -> dict[str, Any]:
        """Make a disk."""
        return self._own("POST", "/volumes", settings)

    def extend_volume(self, volume_id: str, size_gb: int) -> None:
        """Make a disk bigger. Its machine sees that once it starts again."""
        self._own("PUT", f"/volumes/{volume_id}/extend", {"size_gb": size_gb})

    # -- machines

    def machines(self) -> list[dict[str, Any]]:
        """The app's machines, or an empty list when there is no such app."""
        try:
            found = self._own("GET", "/machines") or []
        except FlyError as exc:
            if exc.status == 404:
                return []
            raise
        return [item for item in found if item["state"] not in {"destroying", "destroyed"}]

    def project_machine(self) -> dict[str, Any] | None:
        """The one that runs the project."""
        return next((item for item in self.machines() if item["name"] == PROJECT_MACHINE), None)

    def make_machine(self, settings: Mapping[str, Any]) -> dict[str, Any]:
        """Make a machine, which starts it too."""
        return self._own("POST", "/machines", settings, seconds=180)

    def change_machine(self, machine_id: str, config: Mapping[str, Any]) -> None:
        """Replace a machine's settings, which starts it again."""
        self._own("POST", f"/machines/{machine_id}", {"config": config}, seconds=180)

    def start(self, machine_id: str) -> None:
        """Start a machine that stopped."""
        self._own("POST", f"/machines/{machine_id}/start")

    def wait(self, machine_id: str, state: str, *, minutes: int = 1) -> None:
        """Return once the machine is in this state. Fly.io waits a minute at a time."""
        path = f"/machines/{machine_id}/wait?state={state}&timeout=60"
        for left in reversed(range(minutes)):
            try:
                self._own("GET", path, seconds=75)
            except FlyError as exc:
                if exc.status != HTTPStatus.REQUEST_TIMEOUT or not left:
                    raise
            else:
                return

    def set_note(self, machine_id: str, name: str, value: str | None) -> None:
        """Write something on a machine, which goes on running; None takes it off."""
        path = f"/machines/{machine_id}/metadata/{name}"
        if value is None:
            self._own("DELETE", path)
        else:
            self._own("POST", path, {"value": value})


def wake_time(machine: Mapping[str, Any]) -> datetime | None:
    """When the machine has to be started next, as it says itself."""
    text = ((machine.get("config") or {}).get("metadata") or {}).get(WAKE_AT)
    return datetime.fromisoformat(text).astimezone(UTC) if text else None


def _reason(exc: urllib.error.HTTPError) -> str:
    text = exc.read().decode("utf-8", "replace").strip()
    try:
        said = json.loads(text)
    except ValueError:
        said = None
    if isinstance(said, dict):
        text = str(said.get("error") or said.get("message") or text)
    return f"{text[:500] or exc.reason} (HTTP {exc.code})"
