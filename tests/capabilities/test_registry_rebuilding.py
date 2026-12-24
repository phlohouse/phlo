"""Test that a registry can be filled again while others keep reading it."""

from __future__ import annotations

import threading

import pytest

from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.specs import ResourceSpec


def _names(registry: CapabilityRegistry) -> list[str]:
    return [spec.name for spec in registry.list("resource")]


def _names_elsewhere(registry: CapabilityRegistry) -> list[str]:
    seen: list[str] = []
    thread = threading.Thread(target=lambda: seen.extend(_names(registry)))
    thread.start()
    thread.join()
    return seen


def test_others_read_the_old_specs_until_the_new_ones_are_ready() -> None:
    registry = CapabilityRegistry()
    registry.register("resource", ResourceSpec(name="old", resource=None))
    before = registry.revision
    with registry.rebuilding():
        assert _names(registry) == []
        registry.register("resource", ResourceSpec(name="new", resource=None))
        during = registry.revision
        assert _names(registry) == ["new"]
        assert _names_elsewhere(registry) == ["old"]
    assert _names(registry) == _names_elsewhere(registry) == ["new"]
    # What was found while rebuilding still counts as found.
    assert registry.revision == during != before


def test_a_failed_rebuild_leaves_the_old_specs() -> None:
    registry = CapabilityRegistry()
    registry.register("resource", ResourceSpec(name="old", resource=None))
    with pytest.raises(ValueError, match="broken workflow"), registry.rebuilding():
        registry.register("resource", ResourceSpec(name="new", resource=None))
        raise ValueError("broken workflow")
    assert _names(registry) == ["old"]
