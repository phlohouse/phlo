"""Which services of a stack only the other services may reach in production.

A service says so itself with ``internal: true`` in its definition. The Compose
generator stamps that on the container, so a check that reads the generated file
where the service's package is not installed still knows it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from phlo.plugins.discovery.services import ServiceDiscovery

INTERNAL_LABEL = "phlo.internal"


def internal_services(services: Mapping[str, Any]) -> list[str]:
    """Those of a Compose file's ``services`` that may not be reachable from outside."""
    declared = {name for name, service in ServiceDiscovery().discover().items() if service.internal}
    return sorted(
        name for name, config in services.items() if name in declared or _is_labelled(config)
    )


def _is_labelled(config: Any) -> bool:
    labels = config.get("labels") if isinstance(config, Mapping) else None
    if isinstance(labels, Mapping):
        return str(labels.get(INTERNAL_LABEL)).lower() == "true"
    return isinstance(labels, list) and f"{INTERNAL_LABEL}=true" in labels
