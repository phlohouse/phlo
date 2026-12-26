"""Whether an address leads to a service of the project itself.

A table store asks this to say whether a backup of the project holds its tables
(``OutsideTableStore``): the project's own services are in it, other servers are not.
"""

from __future__ import annotations

from urllib.parse import urlsplit

_THIS_COMPUTER = frozenset({"localhost", "127.0.0.1", "::1"})


def is_stack_host(host: str | None) -> bool:
    """Whether ``host`` is a service of the project, or this computer, where one can listen."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    if not host:
        return False
    return host in _THIS_COMPUTER or host in ServiceDiscovery().discover()


def outside_address(url: str | None) -> str | None:
    """The host and port in ``url`` when it is not of the project, else None."""
    parts = urlsplit(url or "")
    return None if is_stack_host(parts.hostname) else parts.netloc.rpartition("@")[2] or str(url)
