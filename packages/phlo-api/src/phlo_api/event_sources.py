"""Read the environment event sources that installed plugins declare.

The API never names an orchestrator or a catalogue. It resolves every registered
``event_source`` capability and uses the ones that implement the run or ref
contracts in :mod:`phlo.capabilities.events`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import RefHealthSource, RunEventSource, get_capability_registry


@dataclass(frozen=True, slots=True)
class DeclaredSource:
    """One installed event source and the service id it reports on."""

    name: str
    service_id: str
    provider: Any


def declared_sources() -> list[DeclaredSource]:
    """Return every installed event source, discovering plugins when none is registered.

    Discovery does nothing when neither its inputs nor the registry changed, so a
    project without event sources can ask each time.
    """
    registry = get_capability_registry()
    if not registry.list("event_source"):
        discover_capabilities()
    return [
        DeclaredSource(
            name=spec.name,
            service_id=str(spec.metadata.get("service_id") or spec.name),
            provider=spec.provider,
        )
        for spec in registry.list("event_source")
    ]


def run_sources() -> list[DeclaredSource]:
    """Sources that list runs."""
    return [item for item in declared_sources() if isinstance(item.provider, RunEventSource)]


def ref_sources() -> list[DeclaredSource]:
    """Sources that report catalogue ref health."""
    return [item for item in declared_sources() if isinstance(item.provider, RefHealthSource)]


def source_service_ids() -> set[str]:
    """Service ids whose health gates the environment and the event feed."""
    return {item.service_id for item in declared_sources()}
