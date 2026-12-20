"""MinIO's S3 API as a phlo connect endpoint."""

from __future__ import annotations

from pathlib import Path

from phlo.connect import ConnectContext

from phlo_minio.plugin import MinioResourceProvider


def test_minio_offers_its_s3_api_with_its_own_keys() -> None:
    (spec,) = MinioResourceProvider().get_connect_endpoints()
    context = ConnectContext(
        project_root=Path("/p"),
        env={"MINIO_ROOT_USER": "lake"},
        services={"minio": {"ports": ["127.0.0.1:${MINIO_API_PORT:-10001}:9000"]}},
    )
    endpoint = spec.provider.describe(context)
    assert endpoint is not None
    assert (endpoint.protocol, endpoint.url) == ("s3", "http://localhost:10001")
    assert endpoint.credential.user == "lake"
    assert endpoint.credential.secret == "MINIO_ROOT_PASSWORD"
    assert spec.provider.describe(ConnectContext(project_root=Path("/p"))) is None
