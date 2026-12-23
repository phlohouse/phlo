"""The API finds event sources again after the capability registry was cleared."""

from __future__ import annotations

from phlo.capabilities.registry import get_capability_registry

from phlo_api.event_sources import declared_sources


def test_event_sources_are_found_again_after_the_registry_was_cleared() -> None:
    found = {source.name for source in declared_sources()}
    assert found
    get_capability_registry().clear("event_source")
    assert {source.name for source in declared_sources()} == found
