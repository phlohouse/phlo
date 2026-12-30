"""Private networks: how people reach Observatory from their own devices, and who they are.

``phlo share on`` uses one to give Observatory an address that only the network's members
can open. The network also says who opens it, so nobody needs another password. A plugin
owns each network, so the command, the API and the pages name none of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path


class PrivateNetworkError(RuntimeError):
    """It did not work. The message says why and what to do, and is safe to show."""


class NotJoinedError(PrivateNetworkError):
    """This computer is not in the network, or not any more."""


class NotRecognisedError(PrivateNetworkError):
    """The network does not say who this is. The message is for the person who asks."""


@dataclass(frozen=True, slots=True)
class NetworkHere:
    """This computer in the network."""

    # The name that the other members open it by.
    name: str
    # Whose computer it is, or None when it belongs to nobody in particular.
    owner: str | None = None


@dataclass(frozen=True, slots=True)
class Visitor:
    """The person at the other end, as the network knows them."""

    # What they sign in to the network with. Roles are given to this name.
    login: str
    name: str | None = None


@runtime_checkable
class PrivateNetwork(Protocol):
    """One network that can pass requests on to programs of this computer."""

    @property
    def title(self) -> str:
        """What people call it."""
        ...

    def with_options(self, options: Mapping[str, str]) -> PrivateNetwork:
        """The same network with the options of ``phlo share on --set``.

        Raises :class:`PrivateNetworkError` for one that it does not know.
        """
        ...

    def here(self) -> NetworkHere:
        """This computer. Raises when it is not in the network, or cannot have an address."""
        ...

    def published(self) -> dict[int, dict[str, str]]:
        """What this computer's address passes on: by port, the target of each path."""
        ...

    def publish(self, port: int, targets: Mapping[str, str]) -> None:
        """Pass each path on to its target, over HTTPS, to members only, also after a reboot."""
        ...

    def withdraw(self, port: int, paths: tuple[str, ...]) -> None:
        """Stop passing these paths on. What else the address does stays."""
        ...

    def visitor(self, headers: Mapping[str, str], connection: tuple[str, int] | None) -> Visitor:
        """Who sent a request that this network passed on.

        ``headers`` have lower-case names. ``connection`` is the address and port that the
        request came from on this computer. Any program here can write headers, so a network
        checks them against what it knows itself. Raises :class:`NotRecognisedError`.
        """
        ...


@runtime_checkable
class InstallsItself(Protocol):
    """A private network that phlo can bring to a machine that phlo made (``phlo host add``).

    Such a machine starts with nothing, and only one folder of it stays when it sleeps. On
    somebody's own computer phlo installs, starts and stops no network.
    """

    def bring(self, folder: Path, progress: Callable[[str], None]) -> None:
        """Have the network's program here and running, with what it has to remember in ``folder``.

        It is asked again and again while the machine is awake, so it costs little when there
        is nothing to do. What it downloads is one fixed version, and is checked.
        """
        ...

    def join(self, name: str, show: Callable[[str], None]) -> None:
        """See that this computer is in the network, as ``name``.

        When a person has to agree to that, ``show`` gets the link that they open, and this
        waits until they have.
        """
        ...

    def stop(self, folder: Path) -> None:
        """Stop its program. The computer stays a member, for the next time."""
        ...


__all__ = [
    "InstallsItself",
    "NetworkHere",
    "NotJoinedError",
    "NotRecognisedError",
    "PrivateNetwork",
    "PrivateNetworkError",
    "Visitor",
]
