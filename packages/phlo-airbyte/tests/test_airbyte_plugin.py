"""Tests for the Airbyte plugin registrations and settings."""

from __future__ import annotations

from phlo_airbyte.plugin import AirbyteAssetProvider, AirbyteIngestionProvider


def test_asset_provider_exposes_registered_assets() -> None:
    from phlo_airbyte.assets import phlo_airbyte_connection

    provider = AirbyteAssetProvider()
    provider.clear_registries()
    assert list(provider.get_assets()) == []

    phlo_airbyte_connection(
        connection_id="conn-1234",
        tables=["raw.posts"],
        group="ingest",
        name="posts",
    )
    try:
        assets = list(provider.get_assets())
        assert [asset.key for asset in assets] == ["ingest.posts"]
    finally:
        provider.clear_registries()


def test_ingestion_provider_wires_decorator_and_retriever() -> None:
    from phlo_airbyte.assets import phlo_airbyte_connection

    provider = AirbyteIngestionProvider()
    assert provider.get_decorator() is phlo_airbyte_connection

    phlo_airbyte_connection(
        connection_id="conn-5678", tables=["raw.events"], group="ingest", name="events"
    )
    try:
        assert [asset.key for asset in provider.get_asset_retriever()()] == ["ingest.events"]
    finally:
        AirbyteAssetProvider().clear_registries()


def test_package_runs_no_services() -> None:
    """Airbyte runs outside the stack (abctl, Helm or Cloud); phlo adds no containers."""
    from importlib.metadata import entry_points

    assert not [ep for ep in entry_points(group="phlo.plugins.services") if ep.name == "airbyte"]


def test_settings_default_to_airbyte_cloud() -> None:
    from phlo_airbyte.settings import AirbyteSettings

    assert AirbyteSettings().api_base() == "https://api.airbyte.com/v1"
    assert (
        AirbyteSettings(airbyte_api_url="http://localhost:8000/api/public/v1/").api_base()
        == "http://localhost:8000/api/public/v1"
    )


def test_the_host_alias_is_reached_on_localhost_from_the_host(monkeypatch) -> None:
    import socket

    from phlo_airbyte.settings import AirbyteSettings

    def unresolvable(host: str) -> str:
        raise socket.gaierror(host)

    monkeypatch.setattr(socket, "gethostbyname", unresolvable)
    settings = AirbyteSettings(airbyte_api_url="http://host.docker.internal:8000/api/public/v1/")
    assert settings.api_base() == "http://localhost:8000/api/public/v1"


def test_any_other_unresolvable_address_is_used_as_given() -> None:
    from phlo_airbyte.settings import AirbyteSettings

    url = "https://no-such-host.invalid/api/public/v1"
    assert AirbyteSettings(airbyte_api_url=url).api_base() == url
