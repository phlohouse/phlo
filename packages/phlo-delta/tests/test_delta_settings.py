"""Tests for Delta Lake settings alias handling.

Credentials and region come from the shared AWS env aliases while the S3
endpoint deliberately stays host-reachable for host-side usage.
"""

import pytest
from phlo.config.secrets import MissingSecretError

from phlo_delta.settings import DeltaSettings


def test_delta_settings_default_to_localhost_for_host_side_usage(tmp_path) -> None:
    """Delta settings default to the object store's endpoint as the host reaches it."""
    settings = DeltaSettings(_project_root=tmp_path)

    # The bundled MinIO, at whichever API port the host publishes it on.
    assert str(settings.delta_s3_endpoint).startswith("http://localhost:")


def test_delta_settings_use_standard_aws_aliases(monkeypatch, tmp_path) -> None:
    """Delta settings should honor the shared AWS env vars exposed in services."""
    monkeypatch.setenv("AWS_S3_ENDPOINT", "http://minio:9000")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "example-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "example-secret")
    monkeypatch.setenv("AWS_REGION", "eu-west-2")

    settings = DeltaSettings(_project_root=tmp_path)
    # Only credentials and region come from the shared AWS aliases; the
    # endpoint deliberately stays host-reachable even though AWS_S3_ENDPOINT
    # names the in-network service address: MinIO's published port.
    assert settings.delta_s3_endpoint == "http://localhost:10001"
    assert settings.delta_s3_access_key == "example-key"
    assert settings.delta_s3_secret_key == "example-secret"
    assert settings.delta_s3_region == "eu-west-2"


def test_a_store_outside_s3_configures_delta_rs_itself(monkeypatch, tmp_path) -> None:
    """A gs:// bucket gets its provider's delta-rs options and no Sling connection."""
    from phlo.config.object_store import ObjectStoreAddressing

    store = ObjectStoreAddressing(
        root="gs://lake/phlo",
        endpoint="http://fakegcs:4443",
        region="",
        path_style=False,
        protocol="gs",
    )

    class _Clients:
        def delta_storage_options(self) -> dict[str, str]:
            return {"google_service_account_key": "{}", "google_skip_signature": "false"}

    monkeypatch.setattr("phlo.plugins.object_store.object_store_addressing", lambda: store)
    monkeypatch.setattr("phlo.plugins.object_store.object_store_clients", lambda _s: _Clients())

    settings = DeltaSettings(_project_root=tmp_path)
    assert settings.delta_warehouse_path == "gs://lake/phlo/warehouse/delta"
    assert settings.get_storage_options() == {
        "google_service_account_key": "{}",
        "google_skip_signature": "false",
    }
    assert settings.to_sling_connection() == {}


@pytest.mark.parametrize("use", ["get_storage_options", "to_sling_connection"])
def test_a_missing_key_is_refused_by_the_stores_own_secret_name(monkeypatch, tmp_path, use) -> None:
    for name in ("DELTA_S3_SECRET_KEY", "AWS_SECRET_ACCESS_KEY", "MINIO_ROOT_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    settings = DeltaSettings()
    with pytest.raises(MissingSecretError, match="MINIO_ROOT_PASSWORD"):
        getattr(settings, use)()
