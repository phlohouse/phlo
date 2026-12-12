"""The project's S3 bucket, as phlo.yaml describes it.

phlo.yaml's ``object_store`` block is the only place the bucket is configured::

    object_store:
      provider: s3
      location: s3://acme-lake/phlo   # bucket, and optionally a prefix
      region: eu-west-2
      endpoint: https://...           # only for an S3-compatible service
      path_style: true                # defaults to true with an endpoint, else false

Without ``endpoint`` the bucket is on AWS, reached at the region's endpoint
with virtual-hosted requests, as AWS expects. With one (an S3-compatible
service, or an emulator) requests are path-style unless ``path_style`` says
otherwise. Credentials are project secrets, never phlo.yaml settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from phlo.config.object_store import ObjectStoreAddressing, parse_location

PROVIDER = "s3"
ACCESS_KEY_SECRET = "S3_ACCESS_KEY_ID"
SECRET_KEY_SECRET = "S3_SECRET_ACCESS_KEY"
_SETTINGS = frozenset({"provider", "location", "region", "endpoint", "path_style"})


@dataclass(frozen=True, slots=True)
class S3Bucket:
    """Where the project's data lives in S3 and how to address it."""

    root: str
    region: str
    endpoint: str
    path_style: bool

    def addressing(self) -> ObjectStoreAddressing:
        """The bucket as the shared object store description."""
        return ObjectStoreAddressing(
            root=self.root, endpoint=self.endpoint, region=self.region, path_style=self.path_style
        )

    def role_values(self) -> dict[str, str]:
        """The ``object_store`` role values the stack's services read."""
        return {
            "root": self.root,
            "endpoint": self.endpoint,
            # The bucket is reached the same way whether or not the stack's own
            # traffic uses TLS; an https endpoint already is.
            "tls_endpoint": self.endpoint,
            # Tools outside the stack reach the bucket at the same address, so
            # the read-only Iceberg catalogue hands them this one (phlo connect).
            "host_endpoint": self.endpoint,
            "tls_host_endpoint": self.endpoint,
            "region": self.region,
            "path_style": "true" if self.path_style else "false",
        }


def selected(project_config: Mapping[str, Any] | None) -> bool:
    """Whether phlo.yaml picks this provider for the project's object store."""
    block = (project_config or {}).get("object_store")
    return isinstance(block, Mapping) and block.get("provider") == PROVIDER


def bucket_from_config(project_config: Mapping[str, Any] | None) -> S3Bucket:
    """Read the bucket from phlo.yaml; raise ValueError naming the bad key."""
    block = (project_config or {}).get("object_store")
    if not isinstance(block, Mapping) or block.get("provider") != PROVIDER:
        raise ValueError("phlo.yaml has no object_store block with provider: s3")
    unknown = sorted(set(block) - _SETTINGS)
    if unknown:
        raise ValueError(
            f"object_store has settings the s3 provider does not know: {', '.join(unknown)} "
            f"(known: {', '.join(sorted(_SETTINGS))})"
        )
    location = str(block.get("location") or "").strip()
    if not location:
        raise ValueError("object_store.location is required, for example s3://acme-lake/phlo")
    protocol, bucket, prefix = parse_location(location)
    if protocol != "s3":
        raise ValueError(f"object_store.location must be an s3:// URL, got {location!r}")
    endpoint = str(block.get("endpoint") or "").strip().rstrip("/")
    region = str(block.get("region") or "").strip()
    if endpoint:
        parsed = urlsplit(endpoint)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path:
            raise ValueError(
                f"object_store.endpoint must be http(s)://host[:port], got {endpoint!r}"
            )
        region = region or "us-east-1"
    else:
        if not region:
            raise ValueError(
                "object_store.region is required for a bucket on AWS, for example eu-west-2"
            )
        endpoint = f"https://s3.{region}.amazonaws.com"
    path_style = block.get("path_style")
    if path_style is None:
        path_style = bool(block.get("endpoint"))
    if not isinstance(path_style, bool):
        raise ValueError("object_store.path_style must be true or false")
    root = f"s3://{bucket}/{prefix}" if prefix else f"s3://{bucket}"
    return S3Bucket(root=root, region=region, endpoint=endpoint, path_style=path_style)


def generate_provides(project_config: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Role values for the stack, when phlo.yaml picks this provider."""
    if not selected(project_config):
        return {}
    return {"object_store": bucket_from_config(project_config).role_values()}
