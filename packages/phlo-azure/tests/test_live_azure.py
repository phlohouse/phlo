"""Live test: a fresh project keeps its tables in an Azure storage container.

Creates the project with ``phlo init --object-store abfss://...`` and starts the
default stack against Azurite, Microsoft's storage emulator, serving HTTPS
under Azure's own host names (``devstoreaccount1.blob.core.windows.net`` and
``.dfs.``) on the stack's network. Nothing in the project points at an
emulator: Nessie, Trino, Dagster and the API reach the container exactly as
they would reach Azure, with the account's shared key. The emulator's
certificate is signed by the stack's own CA, so the project runs with TLS on,
which hands that CA to every service.

The template pipeline must land its table under the container's prefix and be
readable through Trino, with no MinIO in the stack.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
from typing import TYPE_CHECKING, Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

AZURITE = (
    "mcr.microsoft.com/azure-storage/azurite:3.38.0@sha256:"
    "c26024d62bf4a5b88a40968afd217234c00e1fc9a4790dc6105d1ca7979f6eec"
)
ACCOUNT = "devstoreaccount1"
CONTAINER = "lake"
HOSTS = (f"{ACCOUNT}.blob.core.windows.net", f"{ACCOUNT}.dfs.core.windows.net")
# Azurite's published development key: the only key the emulator accepts.
DEV_KEY = "Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="


def _azurite(config: dict[str, Any]) -> None:
    services = config.setdefault("services", {})
    services["azurite"] = {
        "type": "inline",
        "image": AZURITE,
        "command": [
            "azurite-blob",
            "--blobHost",
            "0.0.0.0",
            "--blobPort",
            "443",
            "--skipApiVersionCheck",
            "--loose",
            "--cert",
            "/certs/server.crt",
            "--key",
            "/certs/server.key",
        ],
        "ports": ["443"],
        "volumes": ["./certs/azurite:/certs:ro"],
    }


def _sign_emulator_certificate(project: LiveProject) -> None:
    """Give Azurite a certificate for Azure's host names, signed by the stack's CA."""
    certs = project.phlo_dir / "certs"
    ca_cert = x509.load_pem_x509_certificate((certs / "ca.crt").read_bytes())
    ca_key = serialization.load_pem_private_key((certs / "ca.key").read_bytes(), None)
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    names = [x509.DNSName(host) for host in HOSTS]
    names.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOSTS[0])]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()),
            critical=False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    target = certs / "azurite"
    target.mkdir(exist_ok=True)
    (target / "server.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (target / "server.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    for path in target.iterdir():
        path.chmod(0o644)


def _service_client(project: LiveProject) -> Any:
    from azure.storage.blob import BlobServiceClient

    port = project.host_port("azurite", 443)
    return BlobServiceClient(
        account_url=f"https://127.0.0.1:{port}/{ACCOUNT}",
        credential={"account_name": ACCOUNT, "account_key": DEV_KEY},
        connection_verify=str(project.phlo_dir / "certs" / "ca.crt"),
    )


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "azure",
        template="csv-batch",
        dev=True,
        init_options=[
            "--object-store",
            f"abfss://{CONTAINER}@{ACCOUNT}.dfs.core.windows.net/phlo",
        ],
        init_args=["--tls"],
        configure=_azurite,
    ) as project:
        _sign_emulator_certificate(project)
        # Azure's host names resolve to the emulator on the stack's network.
        project.compose_layer["azurite"] = {"networks": {"default": {"aliases": list(HOSTS)}}}
        project.phlo("secrets", "set", "AZURE_STORAGE_ACCOUNT_KEY", DEV_KEY)
        project.start(ready_timeout=900)
        # phlo never creates the project's container; the user brings it.
        _service_client(project).create_container(CONTAINER)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def test_stack_runs_without_minio(project: LiveProject) -> None:
    running = {entry["service"] for entry in project.phlo_json("services", "status")}
    assert not {name for name in running if name.startswith("minio")}
    assert "azure" not in running
    assert {"trino", "nessie", "dagster", "phlo-api"} <= running


def test_ingested_table_is_readable_through_trino(project: LiveProject) -> None:
    result = project.phlo("trino", "--", "--execute", "select count(*) from iceberg.raw.events")
    assert result.stdout.strip().strip('"') == "2"


def test_table_files_are_stored_under_the_container_prefix(project: LiveProject) -> None:
    container = _service_client(project).get_container_client(CONTAINER)
    names = [blob.name for blob in container.list_blobs(name_starts_with="phlo/warehouse/")]
    assert any(name.endswith(".parquet") and "events" in name for name in names), names[:20]
