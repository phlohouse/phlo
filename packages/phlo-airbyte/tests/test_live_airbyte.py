"""Live test: a fresh lakehouse syncs a connection in a real Airbyte.

Airbyte runs only on Kubernetes, so phlo never starts it: a project points
phlo at an Airbyte it runs itself. This test installs one the way Airbyte
documents, with ``abctl local install`` (Airbyte in a kind cluster on the
same Docker host), and reads its client id and secret with
``abctl local credentials``.

The project is a fresh ``phlo init`` lakehouse configured as the Airbyte
guide says: ``AIRBYTE_API_URL`` at ``host.docker.internal``, the client id
and secret as project secrets, and on Linux an ``extra_hosts`` entry so the
Dagster containers can resolve that name. The connection itself (a Faker
source writing to Airbyte's S3 Data Lake destination, which commits Iceberg
tables to the project's Nessie catalogue and MinIO bucket) is set up through
Airbyte's API, as a user would in Airbyte's UI.

phlo then runs the connection's asset: it signs in, starts the sync, waits
for it, and the synced table must be readable through the project's Trino.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import requests
from phlo_testing.live import LiveProject, live_project

pytestmark = [pytest.mark.integration, pytest.mark.live]

ABCTL_VERSION = "v0.30.4"
ABCTL_URL = (
    "https://github.com/airbytehq/abctl/releases/download/"
    f"{ABCTL_VERSION}/abctl-{ABCTL_VERSION}-linux-amd64.tar.gz"
)
ABCTL_SHA256 = "bcd46d55d5e515fc2ccc92cd67d493825640c2977fb2d3dd81a5c965ef545534"
NODE = "airbyte-abctl-control-plane"
PORT = 8000
API = f"http://127.0.0.1:{PORT}/api/public/v1"
USERS = 50
DAGSTER = ("dagster", "dagster-code", "dagster-daemon")
WORKFLOW = '''"""Airbyte connection synced by phlo."""

import phlo

phlo.ingest.airbyte(
    connection_id="{connection_id}",
    tables=["airbyte.users"],
    group="airbyte",
    name="faker_users",
)
'''


def _run(*command: str, timeout: float = 600, check: bool = True) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(
            f"{' '.join(command)} failed ({result.returncode}):\n{result.stdout}\n{result.stderr}"
        )
    return result.stdout + result.stderr


def _abctl(workdir: Path) -> str:
    """Return an abctl binary: the one on PATH, else the pinned release."""
    found = shutil.which("abctl")
    if found:
        return found
    archive = workdir / "abctl.tar.gz"
    # reason: a pinned https release, checked against its sha256 below
    urllib.request.urlretrieve(ABCTL_URL, archive)  # noqa: S310
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != ABCTL_SHA256:
        raise RuntimeError(f"abctl download has sha256 {digest}, expected {ABCTL_SHA256}")
    with tarfile.open(archive) as bundle:
        member = bundle.getmember(f"abctl-{ABCTL_VERSION}-linux-amd64/abctl")
        member.name = "abctl"
        bundle.extract(member, workdir, filter="data")
    binary = workdir / "abctl"
    binary.chmod(0o755)
    return str(binary)


def _credentials(abctl: str) -> tuple[str, str]:
    text = re.sub(r"\x1b\[[0-9;]*m", "", _run(abctl, "local", "credentials"))
    found = dict(re.findall(r"(Client-Id|Client-Secret):\s*(\S+)", text))
    if set(found) != {"Client-Id", "Client-Secret"}:
        raise RuntimeError(f"abctl local credentials printed no client id and secret:\n{text}")
    return found["Client-Id"], found["Client-Secret"]


class Airbyte:
    """Airbyte's API as the test uses it to set up a connection."""

    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id = client_id
        self.client_secret = client_secret

    def _token(self) -> str:
        response = requests.post(
            f"{API}/applications/token",
            json={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
            },
            timeout=30,
        )
        response.raise_for_status()
        return response.json()["access_token"]

    def call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = requests.request(
            method,
            f"{API}{path}" if path.startswith("/") else path,
            headers={"Authorization": f"Bearer {self._token()}"},
            timeout=120,
            **kwargs,
        )
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
        return response.json() if response.content else {}

    def definition(self, workspace: str, kind: str, name: str) -> str:
        listed = self.call(
            "POST",
            f"http://127.0.0.1:{PORT}/api/v1/{kind}_definitions/list_for_workspace",
            json={"workspaceId": workspace},
        )
        for item in listed[f"{kind}Definitions"]:
            if item["name"] == name:
                return item[f"{kind}DefinitionId"]
        names = sorted(item["name"] for item in listed[f"{kind}Definitions"])
        raise RuntimeError(f"Airbyte has no {kind} named {name!r}: {names}")


def _network(project: LiveProject) -> str:
    return _run(
        "docker",
        "inspect",
        "-f",
        "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}",
        f"{project.name}-postgres-1",
    ).split()[0]


def _lake_address(project: LiveProject, service: str, network: str) -> str:
    """Return the address Airbyte's pods use for one lakehouse service.

    The kind node joins the project's network; its pods reach the service by
    name when the cluster's DNS forwards to Docker's, else by address.
    """
    probe = _run(
        "docker",
        "exec",
        NODE,
        "kubectl",
        "run",
        f"dns-{service}-{int(time.time())}",
        "--rm",
        "-i",
        "--restart=Never",
        "--image=busybox:1.36",
        "--",
        "nslookup",
        service,
        timeout=300,
        check=False,
    )
    if "Address" in probe.split("Name:", 1)[-1]:
        return service
    print(f"Airbyte's pods cannot resolve {service}; using its address:\n{probe}")
    return _run(
        "docker",
        "inspect",
        "-f",
        f'{{{{(index .NetworkSettings.Networks "{network}").IPAddress}}}}',
        f"{project.name}-{service}-1",
    ).strip()


@pytest.fixture(scope="module")
def airbyte() -> Iterator[Airbyte]:
    with tempfile.TemporaryDirectory(prefix="abctl-") as workdir:
        abctl = _abctl(Path(workdir))
        installed_here = NODE not in _run("docker", "ps", "-a", "--format", "{{.Names}}")
        if installed_here:
            _run(
                abctl,
                "local",
                "install",
                "--no-browser",
                "--insecure-cookies",
                "--port",
                str(PORT),
                timeout=2400,
            )
        try:
            yield Airbyte(*_credentials(abctl))
        finally:
            if installed_here and not os.environ.get("PHLO_LIVE_KEEP"):
                _run(abctl, "local", "uninstall", "--persisted", timeout=600, check=False)


def _extra_hosts(config: dict[str, Any]) -> None:
    """What the guide tells Linux users to add so containers resolve host.docker.internal."""
    services = config.setdefault("services", {})
    for name in DAGSTER:
        services.setdefault(name, {})["extra_hosts"] = ["host.docker.internal:host-gateway"]


@pytest.fixture(scope="module")
def project(airbyte: Airbyte) -> Iterator[tuple[LiveProject, str]]:
    with live_project(
        "airbyte", dev=True, packages=["phlo-airbyte"], configure=_extra_hosts
    ) as project:
        with (project.phlo_dir / "overrides" / ".env").open("a", encoding="utf-8") as env:
            env.write(f"\nAIRBYTE_API_URL=http://host.docker.internal:{PORT}/api/public/v1\n")
        project.phlo("secrets", "set", "AIRBYTE_CLIENT_ID", "--stdin", stdin=airbyte.client_id)
        project.phlo(
            "secrets", "set", "AIRBYTE_CLIENT_SECRET", "--stdin", stdin=airbyte.client_secret
        )
        project.start(ready_timeout=900)

        network = _network(project)
        _run("docker", "network", "connect", network, NODE, check=False)
        workspace = airbyte.call("GET", "/workspaces")["data"][0]["workspaceId"]
        source = airbyte.call(
            "POST",
            "/sources",
            json={
                "name": "faker",
                "workspaceId": workspace,
                "definitionId": airbyte.definition(workspace, "source", "Sample Data"),
                "configuration": {"count": USERS, "seed": 1, "records_per_slice": 1000},
            },
        )["sourceId"]
        destination = airbyte.call(
            "POST",
            "/destinations",
            json={
                "name": "lakehouse",
                "workspaceId": workspace,
                "definitionId": airbyte.definition(workspace, "destination", "S3 Data Lake"),
                "configuration": {
                    "access_key_id": project.setting("MINIO_ROOT_USER", "minio"),
                    "secret_access_key": project.secret("MINIO_ROOT_PASSWORD"),
                    "s3_bucket_name": "lake",
                    "s3_bucket_region": "us-east-1",
                    "s3_endpoint": f"http://{_lake_address(project, 'minio', network)}:9000",
                    "warehouse_location": "s3://lake/warehouse",
                    "main_branch_name": "main",
                    "catalog_type": {
                        "catalog_type": "NESSIE",
                        "server_uri": (
                            f"http://{_lake_address(project, 'nessie', network)}:19120/api/v2"
                        ),
                        "namespace": "airbyte",
                    },
                },
            },
        )["destinationId"]
        connection = airbyte.call(
            "POST",
            "/connections",
            json={
                "name": "faker to lakehouse",
                "sourceId": source,
                "destinationId": destination,
                "schedule": {"scheduleType": "manual"},
                "namespaceDefinition": "destination",
            },
        )["connectionId"]
        project.write(
            "workflows/ingestion/airbyte_faker.py", WORKFLOW.format(connection_id=connection)
        )
        yield project, connection


def _query(project: LiveProject, sql: str) -> list[list[str]]:
    result = project.phlo("trino", "--", "--output-format", "TSV", "--execute", sql)
    return [line.split("\t") for line in result.stdout.strip().splitlines() if line]


def test_phlo_signs_in_to_airbyte(project: tuple[LiveProject, str]) -> None:
    live, connection = project
    status = live.exec("dagster", "phlo", "airbyte", "status")
    assert "Airbyte health: ok" in status.stdout, status.stdout + status.stderr
    listed = live.exec("dagster", "phlo", "airbyte", "connections")
    assert connection in listed.stdout, listed.stdout + listed.stderr


def test_the_asset_syncs_the_connection_into_the_lakehouse(
    project: tuple[LiveProject, str],
) -> None:
    live, _connection = project
    live.phlo("materialize", "--select", "airbyte/faker_users", timeout=1800)
    assert _query(live, "select count(*) from iceberg.airbyte.users") == [[str(USERS)]]
