"""Observatory shared through a private network, for a project without containers.

``phlo share on`` writes ``.phlo/sharing.json``. While that file is there, the API takes
nobody for the local user any more. Someone who opens the network's address goes to one
path of the API first. Only the network knows where that path leads. The API asks the
network who they are, and gives their browser a signed token for twelve hours. Every
request then proves by that token who sends it, and ``access/roles.yaml`` says what they
may do.

The file is about this computer and not about the project, so it is not in Git.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from phlo.capabilities.private_networks import (
    InstallsItself,
    PrivateNetwork,
    PrivateNetworkError,
)
from phlo.config.sharing import DOORS, RECORD, VISIT, Sharing

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

#: Where the address passes on to the API. Every other path leads to Observatory.
SIGN_IN_PATH = "/phlo-sign-in"
#: Set only over HTTPS and for this one address; no script of a page can read it.
COOKIE = "__Host-phlo-session"


def keep(root: Path, sharing: Sharing) -> None:
    """Write how this project is shared, readable by its owner only."""
    from phlo.hostjobs.store import write_private

    kept = {
        "network": sharing.network,
        "address": sharing.address,
        "port": sharing.port,
        "key": sharing.key,
        "options": sharing.options,
    }
    write_private(root / RECORD, json.dumps(kept, indent=2) + "\n")


def forget(root: Path) -> None:
    """The project is not shared any more. Every token that was given out is worth nothing."""
    (root / RECORD).unlink(missing_ok=True)
    (root / VISIT).unlink(missing_ok=True)


def networks() -> dict[str, PrivateNetwork]:
    """The networks of the installed packages, by name.

    This looks at packages only. ``phlo share off`` has to work while the file that says how
    the project is shared is damaged, and the sign-in of the project cannot be set up then.
    """
    from phlo.application.discovery import discover_resources
    from phlo.capabilities.registry import get_capability_registry

    registry = get_capability_registry()
    if not registry.list("private_network"):
        discover_resources()
    return {spec.name: spec.provider for spec in registry.list("private_network")}


def network_of(sharing: Sharing) -> PrivateNetwork:
    """The network that a project is shared through, with its options."""
    known = networks()
    if sharing.network not in known:
        raise PrivateNetworkError(f"No installed package provides the network {sharing.network}.")
    return known[sharing.network].with_options(sharing.options)


@dataclass(frozen=True, slots=True)
class BroughtNetwork:
    """A network whose program phlo runs itself, on a machine that phlo made."""

    network: InstallsItself
    # On the disk that stays, beside the project.
    folder: Path

    def bring(self, progress: Callable[[str], None]) -> None:
        """Have it running."""
        self.network.bring(self.folder, progress)

    def stop(self) -> None:
        """Stop its program. The machine stays a member."""
        self.network.stop(self.folder)


def brought(root: Path, name: str, network: PrivateNetwork) -> BroughtNetwork | None:
    """The network as phlo runs it here; None where its owner does, as on their own computer."""
    from phlo.hosting.machine import on_host

    if not on_host(root) or not isinstance(network, InstallsItself):
        return None
    return BroughtNetwork(network, root.resolve().parent / "network" / name)


@dataclass(frozen=True, slots=True)
class LeftOpen:
    """An address that leads here, though this project does not say that it is shared."""

    name: str
    network: PrivateNetwork
    port: int
    paths: tuple[str, ...]

    def close(self) -> None:
        """Have the network pass nothing on to this project any more."""
        self.network.withdraw(self.port, self.paths)


def left_open(root: Path, among: Mapping[str, PrivateNetwork] | None = None) -> list[LeftOpen]:
    """The addresses whose visitors get to Observatory or the API of this project.

    A restored backup, a new ``.phlo`` folder, another project at the same port or a command
    typed by hand can do that. Without this check, everyone in the network would be the
    administrator while the project is not shared. ``among`` is what :func:`networks` said,
    for a caller that asks often.
    """
    from phlo.infrastructure.sign_in import api_port, observatory_port
    from phlo.logging import get_logger

    ports = {observatory_port(root), api_port(root)}
    found = []
    for name, network in (networks() if among is None else among).items():
        try:
            published = network.published()
        except PrivateNetworkError as exc:
            # Not there, or not running: then it passes nothing on just now either.
            get_logger(__name__).debug("private_network_away", network=name, reason=str(exc))
            continue
        for port, targets in published.items():
            if any(_leads_to(target, ports) for target in targets.values()):
                paths = tuple(
                    path
                    for path, target in targets.items()
                    if path == SIGN_IN_PATH or _leads_to(target, ports)
                )
                found.append(LeftOpen(name, network, port, paths))
    return found


def _leads_to(target: str, ports: set[int]) -> bool:
    """Whether this is one of these ports of this computer, however it is written."""
    try:
        parts = urlsplit(target)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    if port not in ports or parts.path.startswith(DOORS):
        return False
    return host in {"localhost", "::1"} or host.startswith("127.")


def target_of(port: int, path: str = "") -> str:
    """Where the address passes a path on to."""
    return f"http://127.0.0.1:{port}{path}"
