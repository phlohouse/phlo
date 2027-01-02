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
    that block of phlo.yaml.
    """
    from phlo.plugins.discovery.services import ServiceDiscovery

    declared = ServiceDiscovery().discover()
    selection = ServiceSelection()
    for name in sorted(set(services)):
        support = RegulatedSupport.from_container((containers or {}).get(name))
        if support is None and name in declared:
            support = declared[name].regulated
        if support is not None and support.supported:
            selection.allowed.append(name)
        elif _accepted(name, surfaces):
            selection.accepted_by_operator.append(name)
        else:
            selection.refused[name] = NOT_REVIEWED if support is None else support.because
    return selection


def _accepted(name: str, surfaces: Any) -> bool:
    settings = surfaces.get(name) if isinstance(surfaces, Mapping) else None
    return isinstance(settings, Mapping) and settings.get("allow") is True
