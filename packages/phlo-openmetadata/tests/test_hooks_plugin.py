"""Tests for OpenMetadata hook plugin guards.

Sync must degrade gracefully: when derived client settings are missing or
raise, _get_client returns None instead of failing the hook.
"""

from __future__ import annotations

from types import SimpleNamespace

from phlo_openmetadata.hooks_plugin import OpenMetadataHookPlugin


def test_get_client_returns_none_when_configuration_is_unavailable(monkeypatch) -> None:
    """Hook plugin should skip sync when derived client settings are unavailable."""
    from phlo.hooks import LineageEvent

    plugin = OpenMetadataHookPlugin()
    settings = SimpleNamespace(
        openmetadata_sync_enabled=True,
        openmetadata_username="user",
        admin_password=lambda: "pass",
        openmetadata_verify_ssl=True,
        openmetadata_service_name="warehouse",
        openmetadata_uri=lambda: "http://openmetadata:8585/api",
        openmetadata_database_service_type=lambda: (_ for _ in ()).throw(
            RuntimeError("missing service type")
        ),
        openmetadata_database=lambda: "warehouse",
    )

    monkeypatch.setattr(
        "phlo_openmetadata.hooks_plugin.get_openmetadata_settings", lambda: settings
    )
    constructed: list[object] = []
    monkeypatch.setattr(
        "phlo_openmetadata.hooks_plugin.OpenMetadataClient",
        lambda *args, **kwargs: constructed.append((args, kwargs)),
    )

    assert plugin._get_client() is None
    # The public hook path skips sync instead of raising or building a client.
    plugin._handle_lineage(LineageEvent(event_type="lineage.edges", edges=[("a", "b")]))
    assert constructed == []
