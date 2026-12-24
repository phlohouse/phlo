"""Tests for Delta Lake settings alias handling.

Address, region and keys come from the project's object store: from the stack's
environment in a generated container, from the store's provider on the host.
"""

import pytest
from phlo.config.secrets import MissingSecretError

from phlo_delta.settings import DeltaSettings


def test_delta_settings_default_to_localhost_for_host_side_usage(tmp_path) -> None:
    """Delta settings default to the object store's endpoint as the host reaches it."""
    settings = DeltaSettings(_project_root=tmp_path)

    # The bundled MinIO, at whichever API port the host publishes it on.
    assert str(settings.delta_s3_endpoint).startswith("http://localhost:")


def test_a_generated_container_hands_delta_the_stores_address_and_keys(monkeypatch) -> None:
    """The stack passes the bound store under the shared AWS names."""
    monkeypatch.setenv("PHLO_OBJECT_STORE_ROOT", "s3://lake")
    monkeypatch.setenv("S3_ENDPOINT", "http://teststore:9000")
    # First, so that the module is not imported while its source is replaced: it would
    # keep the replacement for the tests after this one.
    monkeypatch.setattr("phlo.plugins.object_store.inside_container", lambda: True)
    monkeypatch.setattr("phlo.config.network.inside_container", lambda: True)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "example-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "example-secret")
    monkeypatch.setenv("AWS_REGION", "eu-west-2")

    settings = DeltaSettings()
    assert settings.delta_s3_endpoint == "http://teststore:9000"
    assert settings.delta_s3_access_key == "example-key"
    assert settings.delta_s3_secret_key == "example-secret"
    assert settings.delta_s3_region == "eu-west-2"


def test_a_shells_aws_settings_are_not_the_projects_store(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AWS_S3_ENDPOINT", "http://elsewhere:9000")
    monkeypatch.setenv("S3_ENDPOINT", "http://elsewhere:9000")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "example-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "example-secret")
    monkeypatch.setenv("AWS_REGION", "eu-west-2")

    settings = DeltaSettings(_project_root=tmp_path)
    assert settings.delta_s3_endpoint == "http://localhost:10001"
    assert settings.delta_s3_access_key == "minio"
    assert settings.delta_s3_secret_key != "example-secret"
    assert settings.delta_s3_region == "us-east-1"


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


@pytest.mark.parametrize("use", ["get_storage_options", "to_sling_connection"])
def test_a_missing_access_key_alone_is_refused(monkeypatch, use) -> None:
    monkeypatch.setenv("DELTA_S3_SECRET_KEY", "secret")
    settings = DeltaSettings()
    object.__setattr__(settings, "delta_s3_access_key", "")
    with pytest.raises(MissingSecretError, match="DELTA_S3_ACCESS_KEY"):
        getattr(settings, use)()
