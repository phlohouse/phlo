"""Live test: a fresh project keeps its tables in a Google Cloud Storage bucket.

Creates the project with ``phlo init --object-store gs://...``, points it at a
Cloud Storage emulator (fake-gcs-server) the way a user points it at a private
endpoint, starts the default stack and runs the template pipeline. The table
must land under the bucket's prefix and be readable through Trino, with no
MinIO in the stack.

The project signs requests with a service account key, as on Google Cloud.
The key's ``token_uri`` names a small token service beside the emulator, so
Nessie, Trino and phlo's own clients take the real key path (sign a JWT,
exchange it for a token) without a Google account.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

FAKE_GCS = (
    "fsouza/fake-gcs-server:1.56.1@sha256:"
    "797ce226d62f947c009dc40246b30cfb456b8473d8241407f9d6f2c04e4d69ef"
)
PYTHON = (
    "python:3.12-alpine@sha256:bc21b0346f531d55bcf3759f1f03df668fa0f0ba6bb1f5fa50f395f9dd680ea7"
)
BUCKET = "acme-lake"

# Answers every OAuth token exchange with a token the emulator accepts, and
# logs each one, so the test can see the key was used.
TOKEN_SERVICE = """
import http.server, json
class Token(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        print("token issued", flush=True)
        body = json.dumps({"access_token": "t", "expires_in": 3600, "token_type": "Bearer"})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())
http.server.HTTPServer(("0.0.0.0", 8099), Token).serve_forever()
"""


def _service_account_key() -> str:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return json.dumps(
        {
            "type": "service_account",
            "project_id": "phlo-live",
            "private_key_id": "live",
            "private_key": pem,
            "client_email": "phlo@phlo-live.iam.gserviceaccount.com",
            "client_id": "1",
            "token_uri": "http://gcstoken:8099/token",
        },
        separators=(",", ":"),
    )


def _emulated_endpoint(config: dict[str, Any]) -> None:
    config["object_store"]["endpoint"] = "http://fakegcs:4443"
    services = config.setdefault("services", {})
    services["fakegcs"] = {
        "type": "inline",
        "image": FAKE_GCS,
        "command": [
            "-scheme",
            "http",
            "-port",
            "4443",
            "-public-host",
            "fakegcs:4443",
            "-external-url",
            "http://fakegcs:4443",
        ],
        "ports": ["4443"],
    }
    services["gcstoken"] = {
        "type": "inline",
        "image": PYTHON,
        "command": ["python", "-u", "-c", TOKEN_SERVICE],
    }


def _bucket_api(project: LiveProject) -> str:
    return f"http://127.0.0.1:{project.host_port('fakegcs', 4443)}/storage/v1/b"


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "gcs",
        template="csv-batch",
        dev=True,
        init_options=["--object-store", f"gs://{BUCKET}/phlo"],
        configure=_emulated_endpoint,
    ) as project:
        project.phlo("secrets", "set", "GCS_SERVICE_ACCOUNT_KEY", _service_account_key())
        project.start(ready_timeout=900)
        # phlo never creates the project's bucket; the user brings it.
        requests.post(_bucket_api(project), json={"name": BUCKET}, timeout=30).raise_for_status()
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def test_stack_runs_without_minio(project: LiveProject) -> None:
    running = {entry["service"] for entry in project.phlo_json("services", "status")}
    assert not {name for name in running if name.startswith("minio")}
    assert "gcs" not in running
    assert {"trino", "nessie", "dagster", "phlo-api"} <= running


def test_ingested_table_is_readable_through_trino(project: LiveProject) -> None:
    result = project.phlo("trino", "--", "--execute", "select count(*) from iceberg.raw.events")
    assert result.stdout.strip().strip('"') == "2"


def test_table_files_are_stored_under_the_bucket_prefix(project: LiveProject) -> None:
    listing = requests.get(
        f"{_bucket_api(project)}/{BUCKET}/o", params={"prefix": "phlo/warehouse/"}, timeout=30
    )
    listing.raise_for_status()
    names = [item["name"] for item in listing.json().get("items", [])]
    assert any(name.endswith(".parquet") and "events" in name for name in names), names[:20]


def test_requests_were_signed_with_the_service_account_key(project: LiveProject) -> None:
    assert "token issued" in project.logs("gcstoken", tail=1000)
