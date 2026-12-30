"""Give Observatory an address in a Tailscale network, and learn who opens it.

Tailscale Serve passes requests on to a port of this computer and adds headers with the
person's name. Anything else that runs here can send the same headers. So the name counts
only when the connection itself comes from Tailscale, where the system can tell, and when
Tailscale says that the device it came from belongs to that person.

It uses the ``tailscale`` program that is installed here, and installs, starts and stops
nothing. Only a machine that phlo itself made gets one: :mod:`phlo_core.tailscale.machine`.
"""

from __future__ import annotations

import ipaddress
import json
import shutil
import socket
import subprocess
import sys
import time
from email.errors import HeaderParseError
from email.header import decode_header, make_header
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.private_networks import (
    NetworkHere,
    NotJoinedError,
    NotRecognisedError,
    PrivateNetworkError,
    Visitor,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_SOCKET = Path("/var/run/tailscale/tailscaled.sock")
_CONNECTIONS = Path("/proc/net/tcp")
_LOOKS = 3
# Closed already (listed as root's, whoever had it), and waiting for connections.
_NOBODYS = frozenset({"06", "0A"})
# Where the app for macOS keeps the program, which is on nobody's PATH.
_ON_A_MAC = Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale")
_SECONDS = 30
_LOGIN = "tailscale-user-login"
_FROM = "x-forwarded-for"
_HTTPS_PAGE = "https://login.tailscale.com/admin/dns"


class Tailscale:
    """The Tailscale that runs on this computer."""

    title = "Tailscale"

    def __init__(self, socket: Path | None = None, server: str | None = None) -> None:
        """Use the usual Tailscale, or the one that listens at ``socket``."""
        self._socket = socket
        self._server = server

    def with_options(self, options: Mapping[str, str]) -> Tailscale:
        """``socket`` is where a ``tailscaled`` listens that was started by hand.

        ``server`` is who runs the network that a machine of phlo's joins, when that is not
        Tailscale itself.
        """
        if unknown := sorted(set(options) - {"socket", "server"}):
            raise PrivateNetworkError(
                f"Tailscale has no option {unknown[0]}. The options are: server, socket."
            )
        socket, server = options.get("socket"), options.get("server")
        if server and not server.startswith("https://"):
            raise PrivateNetworkError("The server address must start with https://.")
        return Tailscale(Path(socket).absolute() if socket else None, server)

    def bring(self, folder: Path, progress: Callable[[str], None]) -> None:
        """Have Tailscale here and running, unless somebody started one by hand."""
        from phlo_core.tailscale import machine

        if self._socket is None and not (_program_or_none() and self._listens()):
            machine.start(folder, _SOCKET, progress)
            self._until_settled()

    def join(self, name: str, show: Callable[[str], None]) -> None:
        """Sign this computer in, once somebody opened the link and agreed."""
        from phlo_core.tailscale import machine

        if self._until_settled() == "Running":
            return
        at = (f"--socket={self._socket}",) if self._socket else ()
        machine.sign_in([_program(), *at], name, self._server, show)
        self._until_settled()

    def stop(self, folder: Path) -> None:
        """Stop the one that :meth:`bring` started."""
        from phlo_core.tailscale import machine

        machine.stop(folder)

    def _until_settled(self) -> str:
        """How it is, once it has looked whether it is signed in."""
        deadline = time.monotonic() + _SECONDS
        while True:
            state = str(self._json("status", "--json").get("BackendState"))
            if state not in {"NoState", "Starting"} or time.monotonic() > deadline:
                return state
            time.sleep(0.5)

    def here(self) -> NetworkHere:
        """This computer's name in the network, and whose it is."""
        status = self._status()
        name = str((status.get("Self") or {}).get("DNSName") or "").rstrip(".")
        if not name:
            raise PrivateNetworkError(
                f"This computer has no name in Tailscale. Turn on MagicDNS at {_HTTPS_PAGE}."
            )
        if name not in (status.get("CertDomains") or ()):
            raise PrivateNetworkError(
                f"Your Tailscale network has no HTTPS yet. Turn on HTTPS Certificates at "
                f"{_HTTPS_PAGE}, and try again."
            )
        return NetworkHere(name=name, owner=_owner(status))

    def published(self) -> dict[int, dict[str, str]]:
        """What Tailscale Serve passes on to programs and files here."""
        served = self._json("serve", "status", "--json").get("Web") or {}
        found: dict[int, dict[str, str]] = {}
        for address, site in served.items():
            paths = found.setdefault(int(address.rpartition(":")[2]), {})
            for path, handler in (site.get("Handlers") or {}).items():
                paths[path] = str(next(iter(handler.values()), ""))
        return found

    def publish(self, port: int, targets: Mapping[str, str]) -> None:
        """Have Tailscale Serve pass these paths on, until it is told to stop."""
        for path, target in targets.items():
            self._run("serve", "--bg", "--yes", f"--https={port}", f"--set-path={path}", target)

    def withdraw(self, port: int, paths: tuple[str, ...]) -> None:
        """Have it stop. A path that it does not pass on is left out."""
        served = self.published().get(port, {})
        for path in paths:
            if path in served:
                self._run("serve", "--yes", f"--https={port}", f"--set-path={path}", "off")

    def visitor(self, headers: Mapping[str, str], connection: tuple[str, int] | None) -> Visitor:
        """The person whose device Tailscale got this request from."""
        login = _plain(headers.get(_LOGIN, ""))
        address = headers.get(_FROM, "")
        if not login or not _is_address(address):
            raise NotRecognisedError(
                "Tailscale does not say who you are. It only identifies people, not tagged "
                "devices or visitors from the internet."
            )
        if not self._comes_from_tailscale(connection):
            raise NotRecognisedError("This request did not come from Tailscale.")
        known = self._json("whois", "--json", address)
        node, person = known.get("Node") or {}, known.get("UserProfile") or {}
        if node.get("Tags") or person.get("LoginName") != login:
            raise NotRecognisedError("Tailscale knows this device under another name.")
        return Visitor(login=login, name=str(person.get("DisplayName") or "") or None)

    def _comes_from_tailscale(self, connection: tuple[str, int] | None) -> bool:
        """Whether the program at the other end runs as the user that Tailscale runs as.

        Only Linux tells that to everyone. Elsewhere the path that leads here is the proof,
        which other users of the same computer can look up.
        """
        if not _CONNECTIONS.exists():
            return True
        if connection is None:
            return False
        try:
            daemon = (self._socket or _SOCKET).stat().st_uid
        except OSError:
            return False
        return _user_of(connection) == daemon

    def _status(self) -> dict[str, Any]:
        status = self._json("status", "--json")
        state = status.get("BackendState")
        if state in {"NeedsLogin", "NoState", "Stopped"}:
            raise NotJoinedError(
                "This computer is not signed in to Tailscale. Run tailscale up first."
            )
        if state != "Running":
            raise PrivateNetworkError(f"Tailscale is not ready on this computer ({state}).")
        return status

    def _json(self, *arguments: str) -> dict[str, Any]:
        try:
            answer = json.loads(self._run(*arguments))
        except ValueError as exc:
            raise PrivateNetworkError("Tailscale gave an answer that phlo cannot read.") from exc
        if not isinstance(answer, dict):
            raise PrivateNetworkError("Tailscale gave an answer that phlo cannot read.")
        return answer

    def _listens(self) -> bool:
        """Whether Tailscale runs, where that can be seen. Its own program tries for 5 seconds."""
        at = self._socket or (_SOCKET if _CONNECTIONS.exists() else None)
        if at is None:
            return True
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(_SECONDS)
            try:
                line.connect(str(at))
            except PermissionError:
                return True
            except OSError:
                return False
        return True

    def _run(self, *arguments: str) -> str:
        program = _program()
        if not self._listens():
            raise PrivateNetworkError("Tailscale is not running on this computer.")
        at = (f"--socket={self._socket}",) if self._socket else ()
        try:
            done = subprocess.run(
                [program, *at, *arguments],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
                timeout=_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise PrivateNetworkError("Tailscale did not answer in time.") from exc
        except OSError as exc:
            raise PrivateNetworkError(f"Tailscale could not be started: {exc}") from exc
        if done.returncode:
            said = (done.stderr.strip() or done.stdout.strip() or "it did not say why")[:600]
            if "denied" in said.lower():
                raise PrivateNetworkError(
                    "Tailscale does not let you change what it serves. Run this once, and try "
                    "again: sudo tailscale set --operator=$USER"
                )
            raise PrivateNetworkError(f"The Tailscale command failed: {said.rstrip('.')}.")
        return done.stdout


def _program_or_none() -> str | None:
    if found := shutil.which("tailscale"):
        return found
    return str(_ON_A_MAC) if _ON_A_MAC.exists() else None


def _program() -> str:
    if found := _program_or_none():
        return found
    raise PrivateNetworkError(
        "Tailscale is not installed on this computer. Get it at https://tailscale.com/download."
    )


def _owner(status: Mapping[str, Any]) -> str | None:
    """Who signed this computer in. One with a tag belongs to nobody."""
    this = status.get("Self") or {}
    if this.get("Tags"):
        return None
    person = (status.get("User") or {}).get(str(this.get("UserID"))) or {}
    return person.get("LoginName") or None


def _plain(value: str) -> str:
    """A header's text. Tailscale encodes names that are not plain ASCII."""
    try:
        return str(make_header(decode_header(value)))
    except (HeaderParseError, LookupError, UnicodeError, ValueError):
        return ""


def _is_address(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _user_of(connection: tuple[str, int]) -> int | None:
    """The user whose program opened this connection, as the kernel lists it."""
    host, port = connection
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return None
    # The kernel writes an address as one number in the machine's own order.
    written = f"{int.from_bytes(address.packed, sys.byteorder):08X}:{port:04X}"
    # It can leave a connection out of the list when others open and close meanwhile.
    for _ in range(_LOOKS):
        rows = [line.split() for line in _CONNECTIONS.read_text("ascii").splitlines()[1:]]
        users = {int(row[7]) for row in rows if row[1] == written and row[3] not in _NOBODYS}
        if users:
            # One port can lead to two places, and which of them asks is not known here.
            return users.pop() if len(users) == 1 else None
    return None
