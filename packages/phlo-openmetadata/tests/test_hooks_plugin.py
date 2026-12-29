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


def test_catalog_client_signs_in_with_the_generated_admin_password(monkeypatch) -> None:
    """The catalogue client uses the generated password, never a built-in default."""
    from phlo_openmetadata import metadata_catalog

    settings = SimpleNamespace(
        openmetadata_username="admin",
        admin_password=lambda: "Phlo1!generated",
        openmetadata_verify_ssl=False,
        openmetadata_service_name="warehouse",
        openmetadata_uri=lambda: "http://openmetadata:8585/api",
        openmetadata_database_service_type=lambda: "Trino",
        openmetadata_database=lambda: "iceberg",
    )
    monkeypatch.setattr(metadata_catalog, "get_openmetadata_settings", lambda: settings)
    constructed: list[dict[str, object]] = []
    monkeypatch.setattr(
        metadata_catalog,
        "OpenMetadataClient",
        lambda **kwargs: constructed.append(kwargs) or object(),
    )

    catalog = metadata_catalog.OpenMetadataCatalogProvider()
    client = catalog._get_client()

    assert catalog._get_client() is client
    assert len(constructed) == 1
    assert constructed[0]["password"] == "Phlo1!generated"
    assert constructed[0]["database_name"] == "iceberg"


def test_hook_client_skips_sync_when_the_admin_password_is_missing(monkeypatch) -> None:
    """A project without a generated password skips sync instead of failing the hook."""
    from phlo.config.secrets import MissingSecretError

    def missing() -> str:
        raise MissingSecretError("OPENMETADATA_PASSWORD")

    settings = SimpleNamespace(
        openmetadata_sync_enabled=True,
        openmetadata_username="admin",
        admin_password=missing,
        openmetadata_verify_ssl=True,
        openmetadata_service_name="warehouse",
        openmetadata_uri=lambda: "http://openmetadata:8585/api",
        openmetadata_database_service_type=lambda: "Trino",
        openmetadata_database=lambda: "iceberg",
    )
    monkeypatch.setattr(
        "phlo_openmetadata.hooks_plugin.get_openmetadata_settings", lambda: settings
    )

    assert OpenMetadataHookPlugin()._get_client() is None
