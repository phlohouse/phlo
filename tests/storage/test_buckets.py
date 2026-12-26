"""The address of a bucket is read as its service shows it, or refused with an example."""

from __future__ import annotations

import pytest

from phlo.storage.buckets import r2_place, s3_place

ACCOUNT = "0123456789abcdef0123456789abcdef"
R2 = f"{ACCOUNT}.r2.cloudflarestorage.com"


@pytest.mark.parametrize("host", [R2, f"{ACCOUNT}.eu.r2.cloudflarestorage.com"])
def test_an_r2_address_is_taken_as_cloudflare_shows_it(host: str) -> None:
    for address in (f"https://{host}/lake", f" {host}/lake/ "):
        place = r2_place(address, "shop")
        assert (place.url, place.endpoint, place.region) == (
            "s3://lake/shop/",
            f"https://{host}",
            "auto",
        )
    assert r2_place(f"https://{host}/lake", "").url == "s3://lake/"


@pytest.mark.parametrize(
    "address",
    [
        f"https://{R2}",
        f"http://{R2}/lake",
        f"https://{R2}/lake/shop",
        "https://example.com/lake",
        f"https://{R2}.example.com/lake",
        f"https://someone@{R2}/lake",
        "lake",
    ],
)
def test_another_address_is_not_an_r2_bucket(address: str) -> None:
    with pytest.raises(ValueError, match="is not the address of an R2 bucket"):
        r2_place(address, "shop")


def test_a_bucket_is_on_amazon_unless_a_service_is_named() -> None:
    amazon = s3_place("s3://lake", "shop", region="eu-west-2", endpoint=None)
    assert amazon.endpoint == "https://s3.eu-west-2.amazonaws.com"
    own = s3_place("lake", "a/b", region="us-east-1", endpoint="https://nas:9000/")
    assert (own.url, own.endpoint) == ("s3://lake/a/b/", "https://nas:9000")


@pytest.mark.parametrize(
    ("address", "folder", "region", "endpoint", "said"),
    [
        ("s3://lake/shop", "", "auto", None, "It looks like s3://BUCKET"),
        ("s3://La_ke", "", "auto", None, "is not the name of a bucket"),
        ("s3://lake", "../up", "auto", None, "is not a folder"),
        ("s3://lake", "", "eu west", None, "is not a region"),
        ("s3://lake", "", "auto", "nas:9000", "is not the address of a service"),
        ("s3://lake", "", "auto", "https://nas/lake", "is not the address of a service"),
    ],
)
def test_what_cannot_be_right_is_refused(
    address: str, folder: str, region: str, endpoint: str | None, said: str
) -> None:
    with pytest.raises(ValueError, match=said):
        s3_place(address, folder, region=region, endpoint=endpoint)
