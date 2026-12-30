"""Warehouse emulators for live tests: Snowflake, BigQuery and Databricks without accounts.

:func:`warehouse_emulators` starts, on a live project's network, one HTTPS
front (``front.py``) that answers under the vendors' own host names, plus the
emulators behind it:

* Snowflake: fakesnow, as account :data:`SNOWFLAKE_ACCOUNT`.
* BigQuery: goccy's BigQuery emulator, as project :data:`BIGQUERY_PROJECT`,
  with Google's token service answering for any service account key.
* Databricks: the DuckDB-backed SQL warehouse in ``databricks_warehouse.py``,
  at :data:`DATABRICKS_HOST`.

The front's certificate is signed by the project's own CA, so the project must
run with TLS on (``phlo services init --tls``), which makes every service
trust that CA. Nothing in the project points at an emulator: connections use
the real host names, the drivers take their production code paths, and only
the bulk paths the emulators lack (stages, volumes, compressed CSV loads) are
turned off with ``sling:`` connection settings.

Behind a TLS-inspecting proxy, ``PHLO_LIVE_CA_CERTS`` (a directory of
``*.crt`` files) is trusted while the emulator image is built.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from phlo_testing.live import LiveProject, LiveSettings, wait_until

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

#: Snowflake account the emulator answers as (``<account>.snowflakecomputing.com``).
SNOWFLAKE_ACCOUNT = "phlo-live"
#: BigQuery project the emulator holds.
BIGQUERY_PROJECT = "phlo-live"
#: Databricks workspace host the emulator answers as.
DATABRICKS_HOST = "dbc-phlo-live.cloud.databricks.com"
#: SQL warehouse HTTP path (any path is accepted).
DATABRICKS_HTTP_PATH = "/sql/1.0/warehouses/phlolive"

PYTHON_IMAGE = (
    "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
)
BIGQUERY_IMAGE = (
    "ghcr.io/goccy/bigquery-emulator:0.8.1@sha256:"
    "f4e428d265a93dc5ce36c294e1c584c7c9b384117d47ab8ddbb63d8d50b7f393"
)
#: What the front image installs: fakesnow, and the Thrift types for Databricks.
FRONT_PACKAGES = ("fakesnow[server]==0.14.1", "databricks-sql-connector==4.11.0")

HOSTS = {
    "snowflake": (f"{SNOWFLAKE_ACCOUNT}.snowflakecomputing.com",),
    "bigquery": ("bigquery.googleapis.com", "www.googleapis.com", "oauth2.googleapis.com"),
    "databricks": (DATABRICKS_HOST,),
}
_SOURCES = Path(__file__).parent


def service_account_key(project_id: str = BIGQUERY_PROJECT) -> str:
    """A service account key (JSON) with a fresh RSA key, as Google issues them."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return json.dumps(
        {
            "type": "service_account",
            "project_id": project_id,
            "private_key_id": "live",
            "private_key": pem,
            "client_email": f"phlo@{project_id}.iam.gserviceaccount.com",
            "client_id": "1",
            "token_uri": "https://oauth2.googleapis.com/token",
        },
        separators=(",", ":"),
    )


def sign_certificate(ca_dir: Path, hosts: Sequence[str], target: Path) -> None:
    """Write ``server.crt``/``server.key`` for ``hosts`` into ``target``, signed by the CA."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    ca_cert = x509.load_pem_x509_certificate((ca_dir / "ca.crt").read_bytes())
    ca_key = serialization.load_pem_private_key((ca_dir / "ca.key").read_bytes(), None)
    ca_public = ca_cert.public_key()
    if not isinstance(ca_key, rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey) or not isinstance(
        ca_public, rsa.RSAPublicKey | ec.EllipticCurvePublicKey
    ):
        raise ValueError("the project CA must be an RSA or EC key")
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(host) for host in hosts]), critical=False
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_public),
            critical=False,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    target.mkdir(parents=True, exist_ok=True)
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


def _docker(*args: str, timeout: float = 900) -> str:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=timeout, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker {args[0]} failed: {result.stderr.strip()[-2000:]}")
    return result.stdout.strip()


def _front_image() -> str:
    """Build (once per content) the image that runs fakesnow and the HTTPS front."""
    digest = hashlib.sha256()
    for name in ("front.py", "databricks_warehouse.py"):
        digest.update((_SOURCES / name).read_bytes())
    digest.update(" ".join((PYTHON_IMAGE, *FRONT_PACKAGES)).encode())
    tag = f"phlo-warehouse-emulators:{digest.hexdigest()[:12]}"
    if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode == 0:
        return tag
    with tempfile.TemporaryDirectory() as scratch:
        context = Path(scratch)
        for name in ("front.py", "databricks_warehouse.py"):
            shutil.copy(_SOURCES / name, context / name)
        (context / "certs").mkdir()
        extra = LiveSettings().ca_certs
        if extra:
            for cert in Path(extra).glob("*.crt"):
                shutil.copy(cert, context / "certs" / cert.name)
        (context / "Dockerfile").write_text(
            f"FROM {PYTHON_IMAGE}\n"
            "COPY certs/ /usr/local/share/ca-certificates/phlo-live/\n"
            "RUN update-ca-certificates && PIP_CERT=/etc/ssl/certs/ca-certificates.crt "
            f"pip install --no-cache-dir {' '.join(repr(p) for p in FRONT_PACKAGES)}\n"
            "COPY front.py databricks_warehouse.py /emulators/\n",
            encoding="utf-8",
        )
        _docker("build", "-t", tag, str(context), timeout=1800)
    return tag


def _network(project: LiveProject) -> str:
    """The Compose network the project's services share."""
    return _docker(
        "network",
        "ls",
        "--filter",
        f"label=com.docker.compose.project={project.name}",
        "--format",
        "{{.Name}}",
    ).split()[0]


@contextmanager
def warehouse_emulators(
    project: LiveProject, kinds: Sequence[str], *, bigquery_datasets: Sequence[str] = ()
) -> Generator[None]:
    """Run the emulators ``kinds`` names (snowflake, bigquery, databricks) beside a started project.

    BigQuery datasets cannot be created through the emulator's SQL, so the
    ones a test uses are named in ``bigquery_datasets`` and created through its
    REST API (its ``--dataset`` flag keeps only the last one given).
    """
    unknown = sorted(set(kinds) - set(HOSTS))
    if unknown:
        raise ValueError(f"no emulator for {', '.join(unknown)}")
    hosts = [host for kind in kinds for host in HOSTS[kind]]
    certs = project.phlo_dir / "certs"
    sign_certificate(certs, hosts, certs / "warehouses")
    network = _network(project)
    suffix = uuid.uuid4().hex[:6]
    front, bigquery = f"warehouses-front-{suffix}", f"warehouses-bigquery-{suffix}"
    started: list[str] = []
    try:
        command = ["python", "/emulators/front.py", "--cert", "/certs/server.crt"]
        command += ["--key", "/certs/server.key"]
        if "bigquery" in kinds:
            _docker(
                "run",
                "-d",
                "--name",
                bigquery,
                "--network",
                network,
                BIGQUERY_IMAGE,
                f"--project={BIGQUERY_PROJECT}",
            )
            started.append(bigquery)
            command += ["--bigquery", f"http://{bigquery}:9050"]
        if "snowflake" in kinds:
            command += ["--snowflake", "http://127.0.0.1:8999"]
        if "databricks" in kinds:
            command.append("--databricks")
        script = " ".join(command)
        if "snowflake" in kinds:
            script = f"fakesnow -s --port 8999 & {script}"
        aliases = [argument for host in hosts for argument in ("--network-alias", host)]
        _docker(
            "run",
            "-d",
            "--name",
            front,
            "--network",
            network,
            *aliases,
            "-v",
            f"{certs / 'warehouses'}:/certs:ro",
            _front_image(),
            "sh",
            "-c",
            script,
        )
        started.append(front)
        wait_until(
            lambda: "warehouse emulator front" in _logs(front),
            timeout=120,
            interval=2,
            describe="the warehouse emulator front",
        )
        if "snowflake" in kinds:
            wait_until(
                lambda: "Uvicorn running" in _logs(front),
                timeout=120,
                interval=2,
                describe="fakesnow",
            )
        for dataset in bigquery_datasets:
            _create_dataset(front, f"http://{bigquery}:9050", dataset)
        yield
    finally:
        if not LiveSettings().keep:
            subprocess.run(["docker", "rm", "-f", *started], capture_output=True, check=False)


_CREATE_DATASET = """
import json, sys, time, urllib.request
base, project, dataset = sys.argv[1:]
body = {"datasetReference": {"projectId": project, "datasetId": dataset}}
request = urllib.request.Request(
    f"{base}/bigquery/v2/projects/{project}/datasets",
    data=json.dumps(body).encode(),
    headers={"Content-Type": "application/json"},
)
for attempt in range(30):
    try:
        urllib.request.urlopen(request, timeout=30).read()
        break
    except OSError:
        if attempt == 29:
            raise
        time.sleep(1)
"""


def _create_dataset(front: str, emulator: str, dataset: str) -> None:
    """Create one BigQuery dataset in the emulator, from the front container on its network."""
    _docker("exec", front, "python", "-c", _CREATE_DATASET, emulator, BIGQUERY_PROJECT, dataset)


def _logs(container: str) -> str:
    result = subprocess.run(["docker", "logs", container], capture_output=True, text=True)
    return result.stdout + result.stderr


__all__ = [
    "BIGQUERY_PROJECT",
    "DATABRICKS_HOST",
    "DATABRICKS_HTTP_PATH",
    "SNOWFLAKE_ACCOUNT",
    "service_account_key",
    "sign_certificate",
    "warehouse_emulators",
]
