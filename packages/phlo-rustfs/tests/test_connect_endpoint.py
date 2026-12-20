"""RustFS's S3 API as a phlo connect endpoint."""

from __future__ import annotations

from pathlib import Path

from phlo.connect import ConnectContext

from phlo_rustfs.plugin import RustfsResourceProvider


def test_rustfs_offers_its_s3_api_with_its_own_keys() -> None:
    (spec,) = RustfsResourceProvider().get_connect_endpoints()
    context = ConnectContext(
        project_root=Path("/p"),
        config={"tls": {"enabled": True}},
        services={"rustfs": {"ports": ["${RUSTFS_API_PORT:-9000}:9000"]}},
    )
    endpoint = spec.provider.describe(context)
    assert endpoint is not None
    assert endpoint.url == "https://localhost:9000"
    assert endpoint.credential.user == "rustfsadmin"
    assert endpoint.credential.secret == "RUSTFS_SECRET_KEY"
