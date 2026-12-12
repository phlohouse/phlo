"""phlo.yaml's object_store block becomes the s3 provider's role values."""

from __future__ import annotations

import pytest

from phlo_s3.settings import bucket_from_config, generate_provides


def _config(**block):
    return {"object_store": {"provider": "s3", **block}}


def test_a_bucket_on_aws_uses_the_regional_endpoint_and_virtual_hosted_requests() -> None:
    values = generate_provides(_config(location="s3://acme-lake/phlo", region="eu-west-2"))
    assert values == {
        "object_store": {
            "root": "s3://acme-lake/phlo",
            "endpoint": "https://s3.eu-west-2.amazonaws.com",
            "tls_endpoint": "https://s3.eu-west-2.amazonaws.com",
            "host_endpoint": "https://s3.eu-west-2.amazonaws.com",
            "tls_host_endpoint": "https://s3.eu-west-2.amazonaws.com",
            "region": "eu-west-2",
            "path_style": "false",
        }
    }


def test_an_s3_compatible_endpoint_defaults_to_path_style_and_the_default_region() -> None:
    bucket = bucket_from_config(_config(location="s3://lake/", endpoint="http://store:4566/"))
    assert (bucket.root, bucket.endpoint, bucket.region, bucket.path_style) == (
        "s3://lake",
        "http://store:4566",
        "us-east-1",
        True,
    )
    addressing = bucket.addressing()
    assert addressing.warehouse == "s3://lake/warehouse"
    assert addressing.bucket == "lake"


def test_path_style_can_be_set_explicitly() -> None:
    bucket = bucket_from_config(
        _config(location="s3://lake", endpoint="https://s3.example", path_style=False)
    )
    assert bucket.path_style is False


def test_another_provider_or_no_block_gives_no_values() -> None:
    assert generate_provides({}) == {}
    assert generate_provides({"object_store": {"provider": "gcs", "location": "gs://x"}}) == {}


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ({"location": "s3://lake"}, "region is required"),
        ({"region": "eu-west-2"}, "location is required"),
        ({"location": "gs://lake", "region": "eu-west-2"}, "s3://"),
        ({"location": "s3://lake", "endpoint": "store:4566"}, "endpoint must be"),
        ({"location": "s3://lake", "region": "x", "bucket": "y"}, "does not know: bucket"),
        ({"location": "s3://lake", "region": "x", "path_style": "yes"}, "true or false"),
    ],
)
def test_invalid_settings_fail_closed_naming_the_key(block, message) -> None:
    with pytest.raises(ValueError, match=message):
        bucket_from_config(_config(**block))
