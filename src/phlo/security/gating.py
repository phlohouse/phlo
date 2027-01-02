"""Which services a stack may run in regulated mode.

Every service says so itself, in its definition or on the container that phlo generated
from it (see :mod:`phlo.plugins.discovery.regulated_support`), so this module names none.
A service that does not fit, or that nobody looked at, is refused. The operator can still
run one by naming it in phlo.yaml, as ``surfaces.<service>.allow: true``; regulated
validation warns about that and records it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from phlo.plugins.discovery.regulated_support import RegulatedSupport

NOT_REVIEWED = "nobody has said that it fits in regulated mode"
NOT_AS_DECLARED = (
    "its container is not the one from its package, or `phlo services init` has to make it again"
)
HOW_TO_GO_ON = (
    "Remove a service with `phlo services remove <service>`, or accept it with "
    "`surfaces.<service>.allow: true` in phlo.yaml, which is recorded."
)


@dataclass
class ServiceSelection:
    """What regulated mode makes of a stack's services."""

    allowed: list[str] = field(default_factory=list)
    accepted_by_operator: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)
    """Each refused service, with the reason."""

    def describe_refused(self) -> str:
        """The refused services in one line, each with its reason."""
        return "; ".join(f"{name} ({why.rstrip('.')})" for name, why in self.refused.items())


def validate_service_selection(
    services: Iterable[str],
    *,
    containers: Mapping[str, Any] | None = None,
    surfaces: Any = None,
) -> ServiceSelection:
    """Sort a stack's services into those that regulated mode takes and those it refuses.

    ``containers`` are the services of the generated Compose file, and ``surfaces`` is
    that block of phlo.yaml. A container counts for what its own label says: with the name of
    a package's service it can still be something else, which phlo.yaml put in its place.
    """
    from phlo.plugins.discovery.services import ServiceDiscovery

    declared = ServiceDiscovery().discover()
    containers = containers or {}
    selection = ServiceSelection()
    for name in sorted(set(services)):
        said = declared[name].regulated if name in declared else None
        support = RegulatedSupport.from_container(containers[name]) if name in containers else said
        if support is not None and support.supported:
            selection.allowed.append(name)
        elif _accepted(name, surfaces):
            selection.accepted_by_operator.append(name)
        else:
            silent = NOT_AS_DECLARED if said is not None else NOT_REVIEWED
            selection.refused[name] = silent if support is None else support.because
    return selection


def _accepted(name: str, surfaces: Any) -> bool:
    settings = surfaces.get(name) if isinstance(surfaces, Mapping) else None
    return isinstance(settings, Mapping) and settings.get("allow") is True
