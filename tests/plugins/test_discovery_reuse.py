"""Capability discovery is repeated only when something it depends on changed."""

from __future__ import annotations

import pytest

from phlo.application import discovery
from phlo.capabilities import clear_all_capabilities, get_capability_registry


@pytest.fixture
def counted(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    calls: list[bool] = []

    def discover(authentication: bool) -> list[str]:
        calls.append(authentication)
        return []

    monkeypatch.setattr(discovery, "_discover_capabilities", discover)
    monkeypatch.setattr(discovery, "_last_discovery", None)
    return calls


def test_a_repeat_discovery_with_nothing_changed_is_skipped(counted: list[bool]) -> None:
    discovery.discover_capabilities()
    discovery.discover_capabilities()

    assert counted == [True]


def test_an_environment_change_repeats_discovery(
    counted: list[bool], monkeypatch: pytest.MonkeyPatch
) -> None:
    discovery.discover_capabilities()
    monkeypatch.setenv("PHLO_DISCOVERY_REUSE_TEST", "1")
    discovery.discover_capabilities()

    assert counted == [True, True]


def test_a_changed_capability_registry_repeats_discovery(counted: list[bool]) -> None:
    discovery.discover_capabilities()
    clear_all_capabilities()
    discovery.discover_capabilities()

    assert len(counted) == 2


def test_a_changed_project_file_repeats_discovery(
    counted: list[bool], monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.config import project

    monkeypatch.setattr(project, "_default_project_root", lambda: tmp_path)
    discovery.discover_capabilities()
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    discovery.discover_capabilities()

    assert len(counted) == 2


def test_the_authentication_choice_is_part_of_the_inputs(counted: list[bool]) -> None:
    discovery.discover_capabilities(authentication=False)
    discovery.discover_capabilities()

    assert counted == [False, True]


def test_registry_revision_moves_on_every_change() -> None:
    registry = get_capability_registry()
    before = registry.revision
    clear_all_capabilities()

    assert registry.revision > before
