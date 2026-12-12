"""phlo.yaml's object_store block becomes the gcs provider's role values."""

from __future__ import annotations

import json

import pytest

from phlo_gcs.settings import KEY_FILE, bucket_from_config, generate_provides, parse_key


def _config(**block):
    return {"object_store": {"provider": "gcs", **block}}


def test_a_bucket_on_google_cloud_signs_with_the_mounted_key() -> None:
    values = generate_provides(_config(location="gs://acme-lake/phlo", project="acme"))
    role = values["object_store"]
    assert role["root"] == "gs://acme-lake/phlo"
    assert role["endpoint"] == role["gcs_endpoint"] == "https://storage.googleapis.com"
    assert role["gcs_project_id"] == "acme"
    assert role["gcs_auth_type"] == "APPLICATION_DEFAULT"
    assert role["gcs_key_file"] == KEY_FILE
    assert role["gcs_key"].startswith("${GCS_SERVICE_ACCOUNT_KEY:?")
    # S3-only keys are not declared, so consumers leave their S3 settings out.
    assert not {"region", "path_style", "access_key", "secret_key"} & set(role)


def test_credentials_none_sends_nothing_and_mounts_no_key() -> None:
    role = generate_provides(
        _config(location="gs://lake", endpoint="http://fakegcs:4443/", credentials="none")
    )["object_store"]
    assert role["gcs_auth_type"] == "NONE"
    assert role["endpoint"] == "http://fakegcs:4443"
    assert "gcs_key" not in role and "gcs_key_file" not in role and "gcs_project_id" not in role


def test_addressing_is_the_shared_description() -> None:
    addressing = bucket_from_config(_config(location="gs://lake/data/")).addressing()
    assert addressing.protocol == "gs"
    assert addressing.warehouse == "gs://lake/data/warehouse"
    assert addressing.bucket == "lake"


def test_another_provider_selects_nothing() -> None:
    assert generate_provides({"object_store": {"provider": "s3"}}) == {}
    assert generate_provides({}) == {}


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ({"location": "s3://lake"}, "gs:// URL"),
        ({}, "location is required"),
        ({"location": "gs://lake", "region": "x"}, "does not know: region"),
        ({"location": "gs://lake", "credentials": "maybe"}, "credentials must be one of"),
        ({"location": "gs://lake", "endpoint": "fakegcs:4443"}, "endpoint must be"),
    ],
)
def test_bad_settings_name_the_key(block, message) -> None:
    with pytest.raises(ValueError, match=message):
        bucket_from_config(_config(**block))


def test_a_key_must_be_a_service_account_key() -> None:
    key = {"type": "service_account", "client_email": "a@b", "private_key": "k"}
    assert parse_key(json.dumps(key)) == key
    with pytest.raises(ValueError, match="not JSON"):
        parse_key("{")
    with pytest.raises(ValueError, match="not a service account key"):
        parse_key(json.dumps({"type": "authorized_user"}))
    with pytest.raises(ValueError, match="has no private_key"):
        parse_key(json.dumps({"type": "service_account", "client_email": "a@b"}))
