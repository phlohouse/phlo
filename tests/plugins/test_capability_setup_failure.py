"""A provider that the project uses but that cannot set up must fail discovery."""

from __future__ import annotations

from typing import Any

import pytest

from phlo.application import discovery
from phlo.capabilities.specs import AssetSpec
from phlo.exceptions import PhloCapabilitySetupError, PhloDiscoveryError


class _Registry:
    def __init__(self, plugin: object) -> None:
        self._plugin = plugin

    def list(self, plugin_type: str) -> list[str]:
        return ["broken"]

    def get(self, plugin_type: str, name: str) -> object:
        return self._plugin


def _raising(error: Exception) -> Any:
    def iterate(plugin: object) -> Any:
        raise error

    return iterate


def test_required_setup_failure_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    error = PhloCapabilitySetupError("dbt", "manifest unavailable", required=True)
    monkeypatch.setattr(discovery, "iter_provider_capabilities", _raising(error))

    with pytest.raises(PhloCapabilitySetupError):
        discovery._register_capabilities_for_plugin_type(
            _Registry(object()), "asset_provider", {}, []
        )


def test_optional_setup_failure_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    error = PhloCapabilitySetupError("dbt", "no dbt project", required=False)
    monkeypatch.setattr(discovery, "iter_provider_capabilities", _raising(error))

    count = discovery._register_capabilities_for_plugin_type(
        _Registry(object()), "asset_provider", {}, []
    )

    assert count == 1


def test_two_providers_cannot_have_an_asset_with_one_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second would take the place of the first, which then never runs."""
    asset = AssetSpec(key="orders", group="shop", description=None)
    monkeypatch.setattr(discovery, "iter_provider_capabilities", lambda _: [("asset", [asset])])
    monkeypatch.setattr(discovery, "register_capability", lambda *_: None)
    owners = {"orders": "loads"}

    with pytest.raises(PhloDiscoveryError, match="'orders': one from loads, one from broken"):
        discovery._register_capabilities_for_plugin_type(
            _Registry(object()), "asset_provider", owners, []
        )

    # One provider can offer its assets under two plugin types.
    owners = {"orders": "broken"}
    assert discovery._register_capabilities_for_plugin_type(
        _Registry(object()), "asset_provider", owners, []
    )


def test_only_looking_leaves_the_broken_part_out_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The next strict discovery must not reuse what only looking found."""
    error = PhloCapabilitySetupError("dbt", "model orders has a mistake", required=True)
    monkeypatch.setattr(discovery, "_last_discovery", None)
    monkeypatch.setattr(
        discovery, "_discover_capabilities", lambda _authentication: [discovery.leave_out(error)]
    )
    warnings: list[str] = []

    for _ in range(2):
        with discovery.only_looking(warnings.append):
            discovery.discover_capabilities()
            discovery.discover_capabilities()
            assert discovery.left_out() == ["model orders has a mistake"]
    assert warnings == ["model orders has a mistake"] * 2

    with pytest.raises(PhloCapabilitySetupError):
        discovery.discover_capabilities()
