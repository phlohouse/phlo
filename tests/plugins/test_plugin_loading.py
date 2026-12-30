"""Tests for low-level plugin entry-point loading helpers.

Stubbed entry points exercise settings-driven filtering (enabled, whitelist,
blacklist), load failures, and registration against the global registry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.plugins import PluginMetadata, SourceConnectorPlugin
from phlo.plugins.discovery import _plugin_loading
from phlo.plugins.discovery.registry import get_global_registry

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.core_regression


class _SettingsStub:
    plugins_enabled = True
    plugins_whitelist: list[str] = []
    plugins_blacklist: list[str] = []


class _EntryPointStub:
    def __init__(self, name: str, value: str, target: object) -> None:
        self.name = name
        self.value = value
        self._target = target

    def load(self) -> object:
        if isinstance(self._target, Exception):
            raise self._target
        return self._target


class _SourcePlugin(SourceConnectorPlugin):
    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(name="source_plugin", version="1.0.0", plugin_api=">=1.0,<2")

    def fetch_data(self, config: dict[str, object]) -> Iterator[dict[str, int]]:
        yield {"id": 1}


@pytest.fixture
def settings_stub(monkeypatch: pytest.MonkeyPatch) -> _SettingsStub:
    settings = _SettingsStub()
    monkeypatch.setattr(_plugin_loading, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def clean_registry():
    registry = get_global_registry()
    registry.clear()
    yield registry
    registry.clear()


def test_is_plugin_allowed_honors_blacklist_and_whitelist(
    settings_stub: _SettingsStub,
) -> None:
    """Allow-list and deny-list settings are enforced before plugin load."""
    settings_stub.plugins_blacklist = ["blocked"]
    settings_stub.plugins_whitelist = ["allowed"]

    assert _plugin_loading.is_plugin_allowed("blocked") is False
    assert _plugin_loading.is_plugin_allowed("missing") is False
    assert _plugin_loading.is_plugin_allowed("allowed") is True


def test_discover_plugins_uses_failure_level_for_entry_point_errors(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Entry-point load failures use the requested logger level and continue discovery."""
    warnings: list[dict[str, object]] = []

    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [
            _EntryPointStub("broken", "tests:broken", RuntimeError("boom")),
            _EntryPointStub("source", "tests:source", _SourcePlugin()),
        ],
    )

    def _capture_warning(event: str, **fields: object) -> None:
        warnings.append({"event": event, "fields": fields})

    monkeypatch.setattr(_plugin_loading.logger, "warning", _capture_warning)

    discovered = _plugin_loading.discover_plugins(
        plugin_type="source_connector",
        auto_register=False,
        failure_level="warning",
    )

    assert [plugin.metadata.name for plugin in discovered["source_connector"]] == ["source_plugin"]
    assert warnings == [
        {
            "event": "plugin_load_failed",
            "fields": {
                "plugin_name": "broken",
                "entry_point": "tests:broken",
                "plugin_type": "source_connector",
                "exc_info": True,
            },
        }
    ]


def test_discover_plugins_can_collect_failure_details(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Doctor can collect entry-point load failures without parsing logs."""
    failures: list[dict[str, str]] = []

    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [_EntryPointStub("broken", "tests:broken", RuntimeError("boom"))],
    )

    discovered = _plugin_loading.discover_plugins(
        plugin_type="source_connector",
        auto_register=False,
        failure_level="debug",
        failure_sink=failures,
    )

    assert discovered["source_connector"] == []
    assert failures == [
        {
            "plugin_name": "broken",
            "entry_point": "tests:broken",
            "plugin_type": "source_connector",
            "error": "boom",
            "error_type": "RuntimeError",
        }
    ]


def test_discover_plugins_strict_raises_for_entry_point_errors(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Strict discovery fails fast when an entry point cannot load."""
    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [_EntryPointStub("broken", "tests:broken", RuntimeError("boom"))],
    )

    failures: list[dict[str, str]] = []
    with pytest.raises(_plugin_loading.PluginDiscoveryError) as exc_info:
        _plugin_loading.discover_plugins(
            plugin_type="source_connector",
            auto_register=False,
            strict=True,
            failure_sink=failures,
        )

    assert exc_info.value.plugin_name == "broken"
    assert exc_info.value.entry_point == "tests:broken"
    assert exc_info.value.plugin_type == "source_connector"
    assert failures == [
        {
            "plugin_name": "broken",
            "entry_point": "tests:broken",
            "plugin_type": "source_connector",
            "error": "boom",
            "error_type": "RuntimeError",
        }
    ]


def test_discover_plugins_strict_raises_for_invalid_plugin_base(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Strict discovery also fails fast for invalid loaded plugin objects."""
    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [_EntryPointStub("plain", "tests:plain", object())],
    )

    with pytest.raises(_plugin_loading.PluginDiscoveryError) as exc_info:
        _plugin_loading.discover_plugins(
            plugin_type="source_connector",
            auto_register=False,
            strict=True,
        )

    assert exc_info.value.plugin_name == "plain"
    assert exc_info.value.reason == "invalid_base_class"


def test_discover_plugins_skips_disallowed_and_invalid_plugins(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disallowed, wrong-base, and wrong-type entry points do not register."""
    errors: list[dict[str, object]] = []
    settings_stub.plugins_blacklist = ["blocked"]

    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [
            _EntryPointStub("blocked", "tests:blocked", _SourcePlugin()),
            _EntryPointStub("plain", "tests:plain", object()),
            _EntryPointStub("wrong-type", "tests:wrong", _SourcePlugin()),
        ],
    )
    monkeypatch.setattr(
        _plugin_loading.logger,
        "error",
        lambda event, **fields: errors.append({"event": event, "fields": fields}),
    )

    discovered = _plugin_loading.discover_plugins(
        plugin_type="quality_check",
        auto_register=True,
    )

    assert discovered["quality_check"] == []
    assert clean_registry.list("quality_check") == []
    assert [error["event"] for error in errors] == [
        "plugin_invalid_base_class",
        "plugin_incorrect_type",
    ]
    assert errors[1]["fields"]["expected_type"] == "QualityCheckPlugin"
    assert errors[1]["fields"]["actual_type"] == "_SourcePlugin"


def test_completed_discovery_reuses_instances_and_refreshes_lifecycle(
    clean_registry,
    settings_stub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cache hit must not reconstruct, initialize or clean up providers."""
    events: list[str] = []

    class CountingSource(_SourcePlugin):
        def __init__(self) -> None:
            events.append("construct")

        def initialize(self, config: dict) -> None:
            events.append("initialize")

        def cleanup(self) -> None:
            events.append("cleanup")

    entry_point = _EntryPointStub("source", "tests:source", CountingSource)
    monkeypatch.setattr(_plugin_loading, "entry_points_for_group", lambda group: [entry_point])
    first = _plugin_loading.discover_plugins("source_connector")["source_connector"]
    second = _plugin_loading.discover_plugins("source_connector")["source_connector"]
    assert second == first
    assert second is not first
    assert events == ["construct", "initialize"]
    second.clear()
    assert _plugin_loading.discover_plugins("source_connector")["source_connector"] == first

    from phlo.plugins.discovery import refresh

    refresh()
    refreshed = _plugin_loading.discover_plugins("source_connector")["source_connector"]
    assert refreshed[0] is not first[0]
    assert clean_registry.get("source_connector", "source_plugin") is refreshed[0]
    assert events == ["construct", "initialize", "construct", "initialize", "cleanup"]


def test_discovery_cache_respects_registration_and_filter_changes(
    clean_registry,
    settings_stub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry_point = _EntryPointStub("source", "tests:source", _SourcePlugin)
    monkeypatch.setattr(_plugin_loading, "entry_points_for_group", lambda group: [entry_point])
    unregistered = _plugin_loading.discover_plugins("source_connector", auto_register=False)
    assert clean_registry.list("source_connector") == []
    first = _plugin_loading.discover_plugins("source_connector")["source_connector"][0]
    assert first is not unregistered["source_connector"][0]
    settings_stub.plugins_blacklist = ["source"]
    assert _plugin_loading.discover_plugins("source_connector")["source_connector"] == []
    settings_stub.plugins_blacklist = []
    clean_registry.clear()
    second = _plugin_loading.discover_plugins("source_connector")["source_connector"][0]
    assert second is not first
    clean_registry.remove("source_connector", "source_plugin")
    third = _plugin_loading.discover_plugins("source_connector")["source_connector"][0]
    assert third is not second


@pytest.mark.parametrize("invalid", [RuntimeError("load failed"), object()])
def test_incomplete_discovery_is_not_cached(
    clean_registry,
    settings_stub,
    monkeypatch: pytest.MonkeyPatch,
    invalid: object,
) -> None:
    entry_point = _EntryPointStub("source", "tests:source", invalid)
    monkeypatch.setattr(_plugin_loading, "entry_points_for_group", lambda group: [entry_point])
    assert _plugin_loading.discover_plugins("source_connector")["source_connector"] == []
    with pytest.raises(_plugin_loading.PluginDiscoveryError):
        _plugin_loading.discover_plugins("source_connector", strict=True)
    entry_point._target = _SourcePlugin
    recovered = _plugin_loading.discover_plugins("source_connector")["source_connector"]
    assert len(recovered) == 1
    assert clean_registry.get("source_connector", "source_plugin") is recovered[0]


def _source_plugin_declaring(plugin_api: str) -> SourceConnectorPlugin:
    class _Declared(_SourcePlugin):
        @property
        def metadata(self) -> PluginMetadata:
            return PluginMetadata(name="declared", version="1.0.0", plugin_api=plugin_api)

    return _Declared()


@pytest.mark.parametrize(
    ("declared", "reason"),
    [
        ("", "plugin_api_undeclared"),
        ("not a range", "plugin_api_invalid"),
        (">=2.0,<3", "plugin_api_incompatible"),
        ("<1.0", "plugin_api_incompatible"),
    ],
)
def test_discovery_refuses_a_plugin_built_for_another_plugin_api(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
    declared: str,
    reason: str,
) -> None:
    """Fail closed: a plugin whose declared range excludes this plugin API never loads."""
    failures: list[dict[str, str]] = []
    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [
            _EntryPointStub("declared", "tests:declared", _source_plugin_declaring(declared))
        ],
    )

    discovered = _plugin_loading.discover_plugins(
        plugin_type="source_connector", failure_sink=failures
    )

    assert discovered["source_connector"] == []
    assert clean_registry.get("source_connector", "declared") is None
    assert [failure["error_type"] for failure in failures] == [reason]
    assert "declared" in failures[0]["error"]

    with pytest.raises(_plugin_loading.PluginDiscoveryError) as raised:
        _plugin_loading.discover_plugins(plugin_type="source_connector", strict=True)
    assert raised.value.reason == reason


def test_discovery_loads_a_plugin_whose_range_accepts_this_plugin_api(
    clean_registry,
    settings_stub: _SettingsStub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        _plugin_loading,
        "entry_points_for_group",
        lambda group: [
            _EntryPointStub("declared", "tests:declared", _source_plugin_declaring(">=1.0,<2"))
        ],
    )

    discovered = _plugin_loading.discover_plugins(plugin_type="source_connector")

    assert [plugin.metadata.name for plugin in discovered["source_connector"]] == ["declared"]


def test_every_installed_first_party_plugin_accepts_this_plugin_api() -> None:
    """Every plugin the workspace installs declares a range that loads today."""
    failures: list[dict[str, str]] = []
    _plugin_loading.refresh()
    _plugin_loading.discover_plugins(auto_register=False, failure_sink=failures)
    assert [f for f in failures if f["error_type"].startswith("plugin_api")] == []
