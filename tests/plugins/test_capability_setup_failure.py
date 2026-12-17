"""A provider that the project uses but that cannot set up must fail discovery."""

from __future__ import annotations

from typing import Any

import pytest

from phlo.application import discovery
from phlo.exceptions import PhloCapabilitySetupError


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
        discovery._register_capabilities_for_plugin_type(_Registry(object()), "asset_provider")


def test_optional_setup_failure_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    error = PhloCapabilitySetupError("dbt", "no dbt project", required=False)
    monkeypatch.setattr(discovery, "iter_provider_capabilities", _raising(error))

    count = discovery._register_capabilities_for_plugin_type(_Registry(object()), "asset_provider")

    assert count == 1
