"""What Observatory's own pages need, which a page must not take away.

Someone who stops one of these from a page could not start it again there. The command
line can still stop them.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery


def carriers(known: Mapping[str, ServiceDefinition]) -> set[str]:
    """The services that bring the pages to people, and what those need."""
    found: set[str] = set()
    waiting = [name for name, service in known.items() if service.carries_pages]
    while waiting:
        name = waiting.pop()
        if name in found or name not in known:
            continue
        found.add(name)
        service = known[name]
        waiting.extend([*service.depends_on, *(service.dev.get("depends_on") or ())])
    return found


def why_not_stop(services: Collection[str]) -> str | None:
    """Why a page does not stop these, or None when it may."""
    needed = sorted(carriers(ServiceDiscovery().discover()).intersection(services))
    if not needed:
        return None
    return (
        f"These pages need {' and '.join(needed)}, so nobody could start it again from here. "
        f"Run `phlo services stop --service {','.join(needed)}` in the project's folder."
    )
