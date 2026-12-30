"""Tests for the SeaweedFS service plugin: manifest, object store and connect endpoint."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.connect import ConnectContext

from phlo_seaweedfs.plugin import (
    SeaweedfsObjectStoreProvider,
    SeaweedfsResourceProvider,
    SeaweedfsServicePlugin,
)
from phlo_seaweedfs.settings import SeaweedfsSettings


def _definition() -> dict:
    return SeaweedfsServicePlugin().service_definition


def test_service_provides_the_object_store_role() -> None:
    definition = _definition()
    assert definition["name"] == "seaweedfs"
    assert definition["default"] is False
    role = definition["provides"]["object_store"]
    assert role["root"] == "s3://lake"
    assert role["endpoint"] == "http://seaweedfs:8333"
    assert role["secret_key"].startswith("${SEAWEEDFS_SECRET_KEY:?")


def test_image_is_pinned_by_digest() -> None:
    assert "chrislusf/seaweedfs:" in _definition()["image"]
    assert "@sha256:" in _definition()["image"]


def test_container_publishes_only_the_signed_s3_gateway() -> None:
    """The filer and master APIs have no sign-in, so only the S3 port leaves the stack."""
    compose = _definition()["compose"]
    assert compose["ports"] == ["${SEAWEEDFS_S3_PORT:-8333}:8333"]
    assert "-bucket=lake" in compose["command"]
    assert "-master.telemetry=false" in compose["command"]
    assert compose["environment"]["AWS_ACCESS_KEY_ID"]


def test_secret_reaches_the_container_through_secret_env_only() -> None:
    definition = _definition()
    assert "AWS_SECRET_ACCESS_KEY" not in definition["compose"]["environment"]
    assert definition["secret_env"]["variables"]["AWS_SECRET_ACCESS_KEY"].startswith(
        "${SEAWEEDFS_SECRET_KEY:?"
    )
    assert definition["env_vars"]["SEAWEEDFS_SECRET_KEY"]["secret"] is True


def test_native_mode_runs_weed_on_loopback_with_the_project_secret() -> None:
    dev = _definition()["dev"]
    assert dev["command"][:2] == ["weed", "mini"]
    assert "-ip.bind=127.0.0.1" in dev["command"]
    assert "-dir=.phlo/seaweedfs" in dev["command"]
    assert dev["cwd"] == "{project_root}"
    # Required: a missing or empty secret stops the start instead of running unsigned.
    assert dev["environment"]["AWS_SECRET_ACCESS_KEY"].startswith("${SEAWEEDFS_SECRET_KEY:?")
    assert dev["health_check"].endswith("/healthz")


def test_object_store_capability(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo_seaweedfs.settings.get_settings",
        lambda: SeaweedfsSettings(seaweedfs_secret_key="generated"),
    )
    (store,) = SeaweedfsResourceProvider().get_object_stores()
    assert store.name == "seaweedfs"
    connection = store.provider.to_sling_connection()
    assert store.metadata["endpoint"] == connection["endpoint"]
    assert connection["bucket"] == "lake"
    assert connection["secret_access_key"] == "generated"
    assert SeaweedfsResourceProvider().get_resources() == []
    assert SeaweedfsResourceProvider().metadata.name == "seaweedfs"


def test_addressing_is_the_lake_bucket_inside_the_stack() -> None:
    store = SeaweedfsObjectStoreProvider().addressing()
    assert store.root == "s3://lake"
    assert store.endpoint == "http://seaweedfs:8333"
    assert store.path_style is True


def test_connect_endpoint_offers_the_s3_api() -> None:
    (spec,) = SeaweedfsResourceProvider().get_connect_endpoints()
    context = ConnectContext(
        project_root=Path("/p"),
        config={},
        services={"seaweedfs": {"ports": ["${SEAWEEDFS_S3_PORT:-8333}:8333"]}},
    )
    endpoint = spec.provider.describe(context)
    assert endpoint is not None
    assert endpoint.url == "http://localhost:8333"
    assert endpoint.credential.user == "phloadmin"
    assert endpoint.credential.secret == "SEAWEEDFS_SECRET_KEY"


def test_settings_endpoint(monkeypatch) -> None:
    monkeypatch.setenv("SEAWEEDFS_S3_PORT", "18333")
    settings = SeaweedfsSettings(seaweedfs_host="localhost")
    assert settings.seaweedfs_endpoint().endswith(":18333")


def test_clients_get_the_published_address_and_the_stores_own_keys(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo_seaweedfs.settings.get_settings",
        lambda: SeaweedfsSettings(seaweedfs_secret_key="generated"),
    )
    access = SeaweedfsObjectStoreProvider().s3_access()
    assert access.endpoint.startswith("http://") and access.endpoint.endswith(":8333")
    assert (access.access_key, access.secret_key) == ("phloadmin", "generated")
    assert access.secret_name == "SEAWEEDFS_SECRET_KEY"
    assert "generated" not in repr(access)


def test_the_post_start_hook_sets_the_unfinished_upload_rule() -> None:
    (hook,) = _definition()["hooks"]["post_start"]
    assert hook["command"] == ["python3", "-m", "phlo_seaweedfs.hooks", "expire-uploads"]
    assert hook["requires"] == "phlo_seaweedfs"


def test_every_public_name_of_the_package_still_resolves() -> None:
    """Read all exported names through the package root, not only its submodules."""
    import phlo_seaweedfs

    assert set(phlo_seaweedfs.__all__) == set(phlo_seaweedfs._EXPORTS)
    for name in phlo_seaweedfs.__all__:
        assert getattr(phlo_seaweedfs, name) is not None
        assert name in dir(phlo_seaweedfs)
    with pytest.raises(AttributeError):
        _ = phlo_seaweedfs.not_a_name  # type: ignore[attr-defined]  # reason: checks the miss
