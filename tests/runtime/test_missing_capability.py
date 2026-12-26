"""What phlo says when a feature needs a provider that is not there."""

from __future__ import annotations

import pytest

from phlo.application import discovery
from phlo.exceptions import PhloConfigError


def _missing(monkeypatch, failures: list[dict[str, str]]) -> str:
    def discover(plugin_type, failure_sink=None, **_options):
        if plugin_type == "orchestrator" and failure_sink is not None:
            failure_sink.extend(failures)

    monkeypatch.setattr(discovery, "discover_plugins", discover)
    monkeypatch.setattr(discovery, "discover_capabilities", lambda: None)
    monkeypatch.setattr(discovery, "resolve_capability", lambda _family, _name: None)
    with pytest.raises(PhloConfigError) as refused:
        discovery.require_capability(
            "orchestrator_launcher", needed_for="Runs", install_hint="install an orchestrator"
        )
    return refused.value.message


def test_a_provider_that_did_not_load_is_named_with_the_reason(monkeypatch) -> None:
    said = _missing(monkeypatch, [{"plugin_name": "dagster", "error": "No module named 'psutil'"}])
    assert said.endswith("Installed, but did not load: dagster (No module named 'psutil')")


def test_a_provider_that_is_not_installed_only_gets_the_hint(monkeypatch) -> None:
    assert _missing(monkeypatch, []).endswith("; install an orchestrator")
