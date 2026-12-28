"""Private networks: how people reach Observatory from their own devices, and who they are.

``phlo share on`` uses one to give Observatory an address that only the network's members
can open. The network also says who opens it, so nobody needs another password. A plugin
owns each network, so the command, the API and the pages name none of them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class PrivateNetworkError(RuntimeError):
    """It did not work. The message says why and what to do, and is safe to show."""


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


__all__ = [
    "NetworkHere",
    "NotRecognisedError",
    "PrivateNetwork",
    "PrivateNetworkError",
    "Visitor",
]
