"""The project's Google Cloud Storage bucket, as phlo.yaml describes it.

phlo.yaml's ``object_store`` block is the only place the bucket is configured::

    object_store:
      provider: gcs
      location: gs://acme-lake/phlo   # bucket, and optionally a prefix
      project: acme-analytics         # optional: the Google Cloud project
      endpoint: https://...           # only for an emulator or a private endpoint
      credentials: key                # key (default) or none

With ``credentials: key`` phlo reads and writes as the service account whose
JSON key is the project secret ``GCS_SERVICE_ACCOUNT_KEY``. ``credentials:
none`` sends no credentials, for an emulator or a bucket anyone may write;
it is never assumed. The key is never a phlo.yaml setting.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from phlo.config.object_store import ObjectStoreAddressing, parse_location

PROVIDER = "gcs"
KEY_SECRET = "GCS_SERVICE_ACCOUNT_KEY"
# Where the stack's services find the key: each mounts it here.
KEY_FILE = "/run/secrets/phlo-gcs-key"
DEFAULT_ENDPOINT = "https://storage.googleapis.com"
CREDENTIALS = ("key", "none")
_SETTINGS = frozenset({"provider", "location", "project", "endpoint", "credentials"})


@dataclass(frozen=True, slots=True)
class GCSBucket:
    """Where the project's data lives in Google Cloud Storage and how to reach it."""

    root: str
    endpoint: str
    project: str = ""
    # How requests are signed: phlo.yaml's ``credentials`` setting.
    auth: str = "key"

    @property
    def emulated(self) -> bool:
        """Whether requests go somewhere other than Google's own endpoint."""
        return self.endpoint != DEFAULT_ENDPOINT

    def addressing(self) -> ObjectStoreAddressing:
        """The bucket as the shared object store description."""
        return ObjectStoreAddressing(
            root=self.root, endpoint=self.endpoint, region="", path_style=False, protocol="gs"
        )

    def role_values(self) -> dict[str, str]:
        """The ``object_store`` role values the stack's services read."""
        values = {
            "root": self.root,
            "endpoint": self.endpoint,
            # The bucket is reached the same way whether or not the stack's own
            # traffic uses TLS; Google's endpoint already is HTTPS.
            "tls_endpoint": self.endpoint,
            # Tools outside the stack reach the bucket at the same address
            # (the read-only catalogue of phlo connect hands it to them).
            "host_endpoint": self.endpoint,
            "tls_host_endpoint": self.endpoint,
            # Settings only a Google Cloud Storage bucket has; consumers read
            # them as optional keys, next to the S3 ones.
            "gcs_endpoint": self.endpoint,
            # Nessie's name for how it signs requests: the key file through
            # Google's application default credentials, or nothing at all.
            "gcs_auth_type": "APPLICATION_DEFAULT" if self.auth == "key" else "NONE",
        }
        if self.project:
            values["gcs_project_id"] = self.project
        if self.auth == "key":
            values["gcs_key_file"] = KEY_FILE
            values["gcs_key"] = (
                f"${{{KEY_SECRET}:?Set the service account key with "
                f"phlo secrets set {KEY_SECRET} --stdin}}"
            )
        return values


def selected(project_config: Mapping[str, Any] | None) -> bool:
    """Whether phlo.yaml picks this provider for the project's object store."""
    block = (project_config or {}).get("object_store")
    return isinstance(block, Mapping) and block.get("provider") == PROVIDER


def bucket_from_config(project_config: Mapping[str, Any] | None) -> GCSBucket:
    """Read the bucket from phlo.yaml; raise ValueError naming the bad key."""
    block = (project_config or {}).get("object_store")
    if not isinstance(block, Mapping) or block.get("provider") != PROVIDER:
        raise ValueError("phlo.yaml has no object_store block with provider: gcs")
    unknown = sorted(set(block) - _SETTINGS)
    if unknown:
        raise ValueError(
            f"object_store has settings the gcs provider does not know: {', '.join(unknown)} "
            f"(known: {', '.join(sorted(_SETTINGS))})"
        )
    location = str(block.get("location") or "").strip()
    if not location:
        raise ValueError("object_store.location is required, for example gs://acme-lake/phlo")
    protocol, bucket, prefix = parse_location(location)
    if protocol != "gs":
        raise ValueError(f"object_store.location must be a gs:// URL, got {location!r}")
    endpoint = str(block.get("endpoint") or "").strip().rstrip("/") or DEFAULT_ENDPOINT
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path:
        raise ValueError(f"object_store.endpoint must be http(s)://host[:port], got {endpoint!r}")
    credentials = block.get("credentials", "key")
    if credentials not in CREDENTIALS:
        raise ValueError(
            f"object_store.credentials must be one of {', '.join(CREDENTIALS)}, got {credentials!r}"
        )
    project = str(block.get("project") or "").strip()
    root = f"gs://{bucket}/{prefix}" if prefix else f"gs://{bucket}"
    return GCSBucket(root=root, endpoint=endpoint, project=project, auth=credentials)


def parse_key(value: str) -> dict[str, Any]:
    """Return a service account key's fields; ValueError when it is not one."""
    try:
        key = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{KEY_SECRET} is not JSON: {exc.msg}") from None
    if not isinstance(key, dict) or key.get("type") != "service_account":
        raise ValueError(f"{KEY_SECRET} is not a service account key (type: service_account)")
    missing = [field for field in ("client_email", "private_key") if not key.get(field)]
    if missing:
        raise ValueError(f"{KEY_SECRET} has no {', '.join(missing)}")
    return key


def generate_provides(project_config: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Role values for the stack, when phlo.yaml picks this provider."""
    if not selected(project_config):
        return {}
    return {"object_store": bucket_from_config(project_config).role_values()}
