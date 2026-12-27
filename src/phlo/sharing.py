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
from pathlib import Path

from phlo.capabilities.private_networks import PrivateNetwork, PrivateNetworkError
from phlo.config.sharing import RECORD, VISIT, Sharing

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
    """The networks of the installed packages, by name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    return {spec.name: spec.provider for spec in get_capability_registry().list("private_network")}


def network_of(sharing: Sharing) -> PrivateNetwork:
    """The network that a project is shared through, with its options."""
    known = networks()
    if sharing.network not in known:
        raise PrivateNetworkError(f"No installed package knows the network {sharing.network}.")
    return known[sharing.network].with_options(sharing.options)


def left_open(observatory_port: int) -> tuple[str, int] | None:
    """A network, and its port, whose address still leads here though this project does not say it is shared.

    A restored backup, a new ``.phlo`` folder or another project at the same port can do
    that. Without this check, everyone in the network would be the administrator.
    """
    from phlo.logging import get_logger

    for name, network in networks().items():
        try:
            published = network.published()
        except PrivateNetworkError as exc:
            # Not there, or not running: then it passes nothing on either.
            get_logger(__name__).debug("private_network_away", network=name, reason=str(exc))
            continue
        for port, targets in published.items():
            if SIGN_IN_PATH in targets and targets.get("/") == target_of(observatory_port):
                return name, port
    return None


def target_of(port: int, path: str = "") -> str:
    """Where the address passes a path on to."""
    return f"http://127.0.0.1:{port}{path}"
