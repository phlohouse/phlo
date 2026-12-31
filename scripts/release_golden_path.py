#!/usr/bin/env python3
"""Run the phlo release artifact golden path in an owned temporary project.

Drives the full release path end to end: build a wheelhouse, install
the operator, scaffold and configure a non-dev project, start the
stack, materialize fixture partitions, then exercise WAP promotion
including one deliberately rejected run. The script owns every
directory it creates and removes them on exit unless --keep-project is
given; any failure triggers runtime diagnostics before cleanup.
"""

from __future__ import annotations

import argparse
import base64
import errno
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from time import sleep as _sleep
from typing import Any

# The candidate-mode modules live beside this script; running as a script puts
# this directory on sys.path already, but importlib-based test loads do not.
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import platform as platform_module  # noqa: E402

import release_candidate_bom as bom_module  # noqa: E402
import release_evidence  # noqa: E402

# reason: Import candidate helpers after establishing the script path for importlib loads.
import validate_support_manifest  # noqa: E402

# reason: imported after the script directory is put on sys.path above.
from golden_path_common import (  # noqa: E402
    ENCRYPTED_SECRETS_FILE,
    env_destination,
    project_env_paths,
    read_project_env,
    secrets_exec_prefix,
    settings_env_path,
)
from golden_path_common import SHARED_LAYOUT_MARKER as SHARED_LAYOUT_MARKER  # noqa: E402

# reason: kept as this module's parse_env_values, which its tests call.
from golden_path_common import read_env_file as parse_env_values  # noqa: E402

PARTITION = "2025-01-15"
FIXTURE_ROW_COUNT = 2
PORT_NAMES = (
    "POSTGRES_PORT",
    "MINIO_API_PORT",
    "MINIO_CONSOLE_PORT",
    "NESSIE_PORT",
    "TRINO_PORT",
    "DAGSTER_PORT",
    "PHLO_API_PORT",
)
WAP_RUN_TIMEOUT_SECONDS = 180
WAP_PROMOTION_TIMEOUT_SECONDS = 180
RUN_REPORT_TIMEOUT_SECONDS = 60
RUNTIME_DIAGNOSTIC_SERVICES = (
    "dagster",
    "dagster-code",
    "dagster-daemon",
    "nessie",
    "minio",
    "trino",
    "phlo-api",
)

# Candidate mode: the quality gate reads this directive file inside
# the Dagster container at check time, so the harness can flip one owned file
# between the promoted run and the deliberately rejected run.
QUALITY_DIRECTIVE_CONTAINER_PATH = "/app/.phlo/quality_gate.json"
OPERATOR_SERVICE_ACCOUNT = "release-golden-path-operator"
# Compose service name -> (container port, published-port env var).
COMPOSE_PORT_PROBES: tuple[tuple[str, int, str], ...] = (
    ("postgres", 5432, "POSTGRES_PORT"),
    ("minio", 9000, "MINIO_API_PORT"),
    ("minio", 9001, "MINIO_CONSOLE_PORT"),
    ("nessie", 19120, "NESSIE_PORT"),
    ("trino", 8080, "TRINO_PORT"),
    ("dagster", 3000, "DAGSTER_PORT"),
    ("phlo-api", 4000, "PHLO_API_PORT"),
)
# First-party packages the operator venv needs for the complete runtime journey.
OPERATOR_PACKAGES = ("phlo", "phlo-api", "phlo-iceberg", "phlo-dbt", "phlo-dlt", "phlo-pandera")
PROJECT_PACKAGES = ("phlo-dbt", "phlo-dlt", "phlo-pandera")


@dataclass(frozen=True)
class RunConfig:
    """Hold paths and names for one release golden path run."""

    repo_root: Path
    project_dir: Path
    wheelhouse: Path
    operator_env: Path
    project_name: str
    partition: str = PARTITION
    bom: dict[str, object] | None = None
    staging_dir: Path | None = None
    report_token: str = field(default_factory=lambda: secrets.token_hex(32), repr=False)
    rejection_report_token: str = field(default_factory=lambda: secrets.token_hex(32), repr=False)

    @property
    def operator_python(self) -> Path:
        """Return the operator venv's Python executable."""
        return venv_executable(self.operator_env, "python")

    @property
    def operator_bin(self) -> Path:
        """Return the operator venv's phlo executable."""
        return venv_executable(self.operator_env, "phlo")

    @property
    def project_env(self) -> Path:
        """Return the generated project's virtualenv directory."""
        return self.project_dir / ".venv"

    @property
    def project_python(self) -> Path:
        """Return the generated project venv's Python executable."""
        return venv_executable(self.project_env, "python")

    @property
    def compose_file(self) -> Path:
        """Return the generated project's Docker Compose file path."""
        return self.project_dir / ".phlo" / "docker-compose.yml"


@dataclass(frozen=True)
class WapRun:
    """The stable logical and provider IDs for one WAP materialization."""

    logical_run_id: str
    dagster_run_id: str


def venv_executable(environment: Path, executable: str) -> Path:
    """Return a virtualenv executable path for the current platform."""
    if os.name == "nt":
        candidates = (
            environment / "Scripts" / f"{executable}.exe",
            environment / "Scripts" / executable,
            environment / "bin" / executable,
        )
    else:
        candidates = (
            environment / "bin" / executable,
            environment / "Scripts" / f"{executable}.exe",
            environment / "Scripts" / executable,
        )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def command(*parts: str) -> list[str]:
    """Return a subprocess command as a list, keeping shell interpolation out."""
    return list(parts)


def compose_command(config: RunConfig, *parts: str) -> list[str]:
    """Build a project-scoped Docker Compose command."""
    cmd = command(
        "docker",
        "compose",
        "-p",
        config.project_name,
    )
    # Compose merges multiple --file flags with later files winning and resolves
    # conflicting keys in favor of the later --env-file, so layers are passed in
    # precedence order (mirrors phlo.cli.infrastructure.container_backend).
    for layer in project_compose_layers(config.project_dir / ".phlo"):
        if layer.is_file():
            cmd.extend(["--file", str(layer)])
    candidate_layer = config.project_dir / ".phlo" / "compose.candidate.json"
    if config.bom is not None and candidate_layer.is_file():
        cmd.extend(["--file", str(candidate_layer)])
    for env_file in project_env_paths(config.project_dir / ".phlo"):
        if env_file.is_file():
            cmd.extend(["--env-file", str(env_file)])
    cmd.extend(parts)
    # Encrypted secrets reach Compose only through `phlo secrets exec`, as
    # `phlo services` hands them over: never as a plaintext file.
    return [*secrets_exec_prefix(config.project_dir / ".phlo", [str(config.operator_bin)]), *cmd]


def project_compose_layers(phlo_dir: Path) -> tuple[Path, ...]:
    """Return Compose layers in precedence order, including absent files."""
    platform_name = {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(
        platform_module.system()
    )
    layers = [phlo_dir / "docker-compose.yml", phlo_dir / "compose.shared.yaml"]
    if platform_name:
        layers.append(phlo_dir / f"compose.{platform_name}.yaml")
    layers.extend(
        [
            phlo_dir / "overrides" / "compose.host.yaml",
            phlo_dir / "overrides" / "compose.yaml",
            phlo_dir / "compose.local.yaml",  # Legacy, until services migrate moves it.
        ]
    )
    return tuple(layers)


def env_secrets_path(phlo_dir: Path) -> Path:
    """Return the secrets destination for the project's current layout."""
    return env_destination(phlo_dir, "secrets", ".env.local")


def project_name() -> str:
    """Return a globally unique Compose project name for one harness run."""
    return f"phlo-qa001-{uuid.uuid4().hex}"


def run(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    capture_output: bool = False,
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one command and stream its output."""
    print(f"+ {' '.join(args)}", flush=True)
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        check=True,
        capture_output=capture_output,
        text=True,
        timeout=timeout,
    )


def force_local_install(config: RunConfig, python: Path, *packages: str) -> None:
    """Force-install packages strictly from the local wheelhouse."""
    run(
        command(
            "uv",
            "pip",
            "install",
            "--python",
            str(python),
            "--no-index",
            "--no-deps",
            "--reinstall",
            "--find-links",
            str(config.wheelhouse),
            *packages,
        ),
        cwd=config.repo_root,
    )


def build_wheelhouse(config: RunConfig) -> None:
    """Build all workspace wheels and their locked constraints."""
    config.wheelhouse.mkdir(parents=True, exist_ok=True)
    run(
        command("uv", "build", "--all-packages", "--wheel", "--out-dir", str(config.wheelhouse)),
        cwd=config.repo_root,
    )
    run(
        command(
            "uv",
            "export",
            "--all-packages",
            "--no-dev",
            "--locked",
            "--no-emit-workspace",
            "--no-hashes",
            "--output-file",
            str(config.wheelhouse / "constraints.txt"),
        ),
        cwd=config.repo_root,
    )


# The ordering matters: dependency resolution may still pick a same-named
# workspace package from PyPI, so every run ends by re-pinning all workspace
# packages to the local wheelhouse with --no-index/--no-deps.
def install_operator(config: RunConfig) -> None:
    """Install the phlo CLI and core plugins into the operator venv."""
    run(command("uv", "venv", str(config.operator_env), "--python", "3.12"), cwd=config.repo_root)
    run(
        command(
            "uv",
            "pip",
            "install",
            "--python",
            str(config.operator_python),
            "--no-index",
            "--no-deps",
            "--find-links",
            str(config.wheelhouse),
            "phlo",
        ),
        cwd=config.repo_root,
    )
    run(
        command(
            "uv",
            "pip",
            "install",
            "--python",
            str(config.operator_python),
            "--constraint",
            str(config.wheelhouse / "constraints.txt"),
            "--find-links",
            str(config.wheelhouse),
            "phlo[core-services]",
            "phlo-api",
            "phlo-dbt",
            "phlo-dlt",
            "phlo-pandera",
        ),
        cwd=config.repo_root,
    )
    force_local_install(
        config,
        config.operator_python,
        "phlo",
        "phlo-api",
        "phlo-dbt",
        "phlo-dlt",
        "phlo-pandera",
    )


def create_project(config: RunConfig) -> None:
    """Scaffold a new CSV-batch lake with the installed CLI."""
    # The upgrade journey starts from a project that the previous release makes. Through 0.20 a
    # lake was the default and had another name, and main keeps that version until a release.
    help_text = run(
        command(str(config.operator_bin), "init", "--help"),
        cwd=config.repo_root,
        capture_output=True,
    ).stdout
    run(
        command(
            str(config.operator_bin),
            "init",
            str(config.project_dir),
            *(["--stack", "lake"] if "puddle" in help_text else []),
            "--template",
            "csv-batch",
        ),
        cwd=config.repo_root,
    )


def wap_service_secret(config: RunConfig) -> str:
    """Return the unique, temporary secret shared by this owned local stack."""
    return f"release-golden-path-{config.project_name}"


def service_token(service_id: str, secret: str) -> str:
    """Create the local development HMAC token accepted by Dagster."""
    timestamp = str(int(time.time()))
    nonce = uuid.uuid4().hex
    message = f"{service_id}:{timestamp}:{nonce}"
    signature = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return f"{message}:{signature}"


def write_transform_fixture(config: RunConfig) -> None:
    """Add one dbt mart to the generated CSV project for release acceptance."""
    dbt_dir = config.project_dir / "dbt"
    (dbt_dir / "models" / "marts").mkdir(parents=True, exist_ok=True)
    (dbt_dir / "models" / "sources").mkdir(parents=True, exist_ok=True)
    (dbt_dir / "dbt_project.yml").write_text(
        """name: release_golden_path
version: 1.0.0
config-version: 2
profile: phlo
model-paths: [\"models\"]

models:
  release_golden_path:
    +materialized: table
""",
        encoding="utf-8",
    )
    (dbt_dir / "models" / "sources" / "raw.yml").write_text(
        """version: 2

sources:
  - name: raw
    database: iceberg
    schema: raw
    tables:
      - name: events
""",
        encoding="utf-8",
    )
    (dbt_dir / "models" / "marts" / "events_mart.sql").write_text(
        """{{ config(materialized='table', schema='marts') }}
select event_id, id, name, value
from {{ source('raw', 'events') }}
""",
        encoding="utf-8",
    )


def write_wap_fixture(config: RunConfig, rejected_logical_run_id: str) -> None:
    """Add a check that rejects one WAP run and passes the happy path."""
    fixture = config.project_dir / "domains" / "csv" / "ingest" / "release_wap_check.py"
    fixture.write_text(
        f"""import dagster as dg


@dg.asset_check(asset=\"dlt_events\")
def release_golden_path_wap_check(context) -> dg.AssetCheckResult:
    run_tags = context.run.tags or {{}}
    rejected = run_tags.get(\"phlo/run_id\") == \"{rejected_logical_run_id}\"
    return dg.AssetCheckResult(
        passed=not rejected,
        metadata={{\"reason\": \"intentional_quality_rejection\" if rejected else \"happy_path\"}},
    )
""",
        encoding="utf-8",
    )


def write_report_policy_fixture(config: RunConfig) -> None:
    """Allow the scoped report reader through the policy boundary."""
    authorization_dir = config.project_dir / "access"
    authorization_dir.mkdir(parents=True, exist_ok=True)
    (authorization_dir / "policies.yaml").write_text(
        """version: 1

policies:
  - policy_id: release-golden-path-wap-catalog-read
    effect: allow
    principal:
      attributes:
        authentication_source: service_token
    action: catalog.read
    resource:
      type: catalog
      id_pattern: "*"
  - policy_id: release-golden-path-wap-run-execute
    effect: allow
    principal:
      attributes:
        authentication_source: service_token
    action: run.execute
    resource:
      type: run
      id_pattern: "*"
  - policy_id: release-golden-path-wap-run-read
    effect: allow
    principal:
      attributes:
        authentication_source: service_token
    action: run.read
    resource:
      type: run
      id_pattern: "*"
  - policy_id: release-golden-path-report-read
    effect: allow
    principal:
      attributes:
        qa001_role: report_reader
    action: run.read
    resource:
      type: run
      id_pattern: "*"
""",
        encoding="utf-8",
    )


def align_project_name(config: RunConfig) -> None:
    """Make generated CLI project discovery use the owned Compose project name."""
    config_file = config.project_dir / "phlo.yaml"
    lines = config_file.read_text(encoding="utf-8").splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.startswith("name:"):
            lines[index] = f"name: {config.project_name}\n"
            config_file.write_text("".join(lines), encoding="utf-8")
            return
    raise RuntimeError(f"generated project config has no name: {config_file}")


def install_project_dependencies(config: RunConfig) -> None:
    """Install plugin dependencies into the generated project venv."""
    run(command("uv", "venv", str(config.project_env), "--python", "3.12"), cwd=config.project_dir)
    run(
        command(
            "uv",
            "pip",
            "install",
            "--python",
            str(config.project_python),
            "--find-links",
            str(config.wheelhouse),
            "phlo-dbt",
            "phlo-dlt",
            "phlo-pandera",
        ),
        cwd=config.project_dir,
    )
    force_local_install(
        config,
        config.project_python,
        "phlo-dbt",
        "phlo-dlt",
        "phlo-pandera",
    )


def configure_non_dev_compose(
    config: RunConfig,
) -> None:
    """Initialize non-dev services config and write the release environment."""
    run(
        command(
            str(config.operator_bin),
            "services",
            "init",
            "--no-dev",
            "--profile",
            "api",
            "--force",
            # This path proves service-token authentication, so it keeps the
            # local development sign-in out of the stack.
            "--no-observatory-dev",
        ),
        cwd=config.project_dir,
    )
    destination = config.project_dir / ".phlo" / "wheelhouse"
    shutil.copytree(config.wheelhouse, destination)
    if config.bom is not None:
        version = bom_release_version(config.bom)
    else:
        with (config.repo_root / "pyproject.toml").open("rb") as stream:
            version = tomllib.load(stream)["project"]["version"]
    env_local = settings_env_path(config.project_dir / ".phlo")
    with env_local.open("a", encoding="utf-8") as stream:
        stream.write(f"\nPHLO_VERSION={version}\nPHLO_WHEELHOUSE=wheelhouse\n")
        stream.write("PHLO_WAP_BRANCH_CREATION_INTERVAL_SECONDS=1\n")
        stream.write("PHLO_WAP_PROMOTION_INTERVAL_SECONDS=1\n")
        stream.write(f"PHLO_PROJECT={config.project_name}\n")
        stream.write(f"PHLO_SERVICE_SECRET={wap_service_secret(config)}\n")
        stream.write("PHLO_LOG_FILE_TEMPLATE=/tmp/phlo-{YMD}.log\n")
        stream.write("PHLO_AUTHENTICATION_PROVIDER=service_token\n")
        stream.write("PHLO_AUTH_SERVICE_ENABLED=true\n")
        stream.write("PHLO_AUTHORIZATION_BACKEND=default\n")
        stream.write("PHLO_AUTHORIZATION_MODE=required\n")
        stream.write("PHLO_AUTH_SERVICE_TOKENS={}\n")
        # The audit key the regulated operator and api.audit need is one
        # `services init` generates for every project.
        stream.writelines(f"{name}=0\n" for name in PORT_NAMES)


def start_stack(config: RunConfig) -> None:
    """Start the API-profile Compose stack, dumping diagnostics on failure."""
    try:
        run(
            compose_command(config, "--profile", "api", "up", "--detach", "--build"),
            cwd=config.project_dir,
        )
    except subprocess.CalledProcessError:
        for parts in (("ps",), ("logs", "--no-color", "--timestamps")):
            try:
                run(compose_command(config, *parts), cwd=config.project_dir)
            except Exception as exc:
                print(f"release golden path diagnostics failed: {exc}", file=sys.stderr)
        raise


def materialize_partition(config: RunConfig) -> None:
    """Materialize the DLT events asset for the configured partition."""
    run(
        command(
            str(config.operator_bin),
            "run",
            "dlt_events",
            "--partition",
            config.partition,
        ),
        cwd=config.project_dir,
    )


def materialize_transform(config: RunConfig) -> None:
    """Materialize the dbt events mart for the configured partition."""
    run(
        command(
            str(config.operator_bin),
            "run",
            "events_mart",
            "--partition",
            config.partition,
        ),
        cwd=config.project_dir,
    )


def verify_minio_storage(config: RunConfig) -> None:
    """Prove the owned object store is ready and accepts an authenticated write."""
    bucket = f"qa001-evidence-{uuid.uuid4().hex}"
    check = "\n".join(
        (
            "set -eu",
            "curl -fsS http://localhost:9000/minio/health/ready >/dev/null",
            # MinIO reads its root password from a Compose secret, not environment.
            'mc alias set local http://localhost:9000 "$MINIO_ROOT_USER" '
            '"$(cat /run/secrets/minio_root_password)" >/dev/null',
            f"mc mb --ignore-existing local/{bucket} >/dev/null",
            f"printf %s release-golden-path | mc pipe local/{bucket}/ready >/dev/null",
            f"mc stat local/{bucket}/ready >/dev/null",
        )
    )
    run(
        compose_command(config, "exec", "--no-TTY", "minio", "/bin/sh", "-c", check),
        cwd=config.project_dir,
    )
    print("MinIO readiness and owned S3 write check passed")


def gateway_listen_port(config: RunConfig, service: str, container_port: int) -> int | None:
    """Return the sign-in gateway's port for ``service``'s web UI, if it publishes it.

    With the gateway in the stack, a web UI's port is published by the gateway
    instead of the service, on the entrypoint ``<service>-<port>``.
    """
    if not config.compose_file.exists():
        return None
    services = compose_config_json(config).get("services")
    gateway = services.get("gateway") if isinstance(services, dict) else None
    if not isinstance(gateway, dict):
        return None
    prefix = f"--entrypoints.{service}-{container_port}.address=:"
    for item in gateway.get("command") or []:
        if str(item).startswith(prefix):
            return int(str(item)[len(prefix) :])
    return None


def service_url(config: RunConfig, service: str, container_port: int, path: str = "") -> str:
    """Resolve an owned Compose service's dynamically published host URL."""
    listen = gateway_listen_port(config, service, container_port)
    if listen is not None:
        service, container_port = "gateway", listen
    result = run(
        compose_command(config, "port", service, str(container_port)),
        cwd=config.project_dir,
        capture_output=True,
    )
    address = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
    try:
        port = int(address.rsplit(":", 1)[1])
    except (IndexError, ValueError) as exc:
        raise RuntimeError(
            f"could not resolve {service} port {container_port}: {address!r}"
        ) from exc
    return f"http://127.0.0.1:{port}{path}"


#: The project whose local sign-in authenticates requests to its gateway, once its
#: stack has one. The gateway publishes the API only after sign-in.
SIGN_IN: dict[str, object] = {}


def use_local_sign_in(config: RunConfig) -> None:
    """Sign requests to the gateway in as the local account, if the stack has one."""
    SIGN_IN.clear()
    services = compose_config_json(config).get("services") or {}
    gateway = services.get("gateway") if "dex" in services else None
    if not isinstance(gateway, dict):
        return
    prefix = "--entrypoints."
    listening = [
        int(str(item).rsplit(":", 1)[1])
        for item in gateway.get("command") or []
        if str(item).startswith(prefix) and ".address=:" in str(item)
    ]
    SIGN_IN["config"] = config
    SIGN_IN["origins"] = {
        service_url(config, "gateway", listen).rstrip("/") for listen in listening
    }


def local_access_token() -> str | None:
    """Return a fresh access token for the local account, or None without sign-in.

    The password grant needs the generated password and client secret, read
    from the project's private secrets file; neither is ever printed.
    """
    # The script also runs as __main__, whose RunConfig is a different class
    # from the imported module's, so the stored config is not type-checked.
    config: Any = SIGN_IN.get("config")
    if config is None:
        return None
    cached = SIGN_IN.get("token")
    if isinstance(cached, tuple) and cached[1] > time.monotonic():
        return cached[0]
    values: dict[str, str] = {}
    for layer in project_env_paths(config.project_dir / ".phlo"):
        if layer.is_file():
            values.update(parse_env_values(layer))
    issuer = service_url(config, "dex", 5556, "/dex")
    body = urllib.parse.urlencode(
        {
            "grant_type": "password",
            "username": values.get("PHLO_SIGN_IN_EMAIL") or "admin@phlo.localhost",
            "password": values["PHLO_SIGN_IN_PASSWORD"],
            "scope": "openid email profile",
        }
    ).encode()
    client = (
        f"{values.get('OAUTH2_PROXY_CLIENT_ID') or 'phlo'}:{values['OAUTH2_PROXY_CLIENT_SECRET']}"
    )
    req = urllib.request.Request(
        issuer + "/token",
        data=body,
        headers={
            "Authorization": "Basic " + base64.b64encode(client.encode()).decode(),
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            token = json.loads(response.read())["access_token"]
    except (urllib.error.URLError, KeyError, ValueError) as exc:
        raise CandidateError("Local sign-in did not issue an access token") from exc
    # Tokens live an hour; sign in again well before that.
    SIGN_IN["token"] = (token, time.monotonic() + 600)
    return token


def sign_in_token(url: str) -> str | None:
    """Return the local account's access token for a URL the gateway publishes."""
    origin = "/".join(url.split("/", 3)[:3])
    return local_access_token() if origin in SIGN_IN.get("origins", ()) else None


def graphql(url: str, query: str, variables: dict[str, object], token: str) -> dict[str, object]:
    """Call the local Dagster GraphQL endpoint and reject GraphQL errors.

    Through the sign-in gateway the call carries the local account's token:
    the gateway accepts only identity provider tokens.
    """
    token = sign_in_token(url) or token
    request = urllib.request.Request(
        url,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        with exc:
            body = exc.read().decode(errors="replace").strip()
        raise RuntimeError(f"Dagster GraphQL HTTP {exc.code}: {body or exc.reason}") from exc
    if not isinstance(payload, dict) or payload.get("errors"):
        raise RuntimeError(f"Dagster GraphQL query failed: {payload!r}")
    return payload


def discover_dagster_selector(config: RunConfig, token: str) -> tuple[str, str]:
    """Find the live repository that exposes Dagster's generated asset job."""
    payload = graphql(
        service_url(config, "dagster", 3000, "/graphql"),
        """query Repositories {
  repositoriesOrError {
    __typename
    ... on RepositoryConnection {
      nodes { name location { name } pipelines { name } }
    }
    ... on PythonError { message }
  }
}""",
        {},
        token,
    )
    connection = (payload.get("data", {}) if isinstance(payload.get("data"), dict) else {}).get(
        "repositoriesOrError", {}
    )
    nodes = connection.get("nodes", []) if isinstance(connection, dict) else []
    for repository in nodes:
        if not isinstance(repository, dict):
            continue
        pipelines = repository.get("pipelines", [])
        if "__ASSET_JOB" not in {
            pipeline.get("name") for pipeline in pipelines if isinstance(pipeline, dict)
        }:
            continue
        location = repository.get("location", {})
        location_name = location.get("name") if isinstance(location, dict) else None
        repository_name = repository.get("name")
        if isinstance(location_name, str) and isinstance(repository_name, str):
            return location_name, repository_name
    raise RuntimeError("Dagster did not expose __ASSET_JOB in a live repository")


def configure_wap(config: RunConfig) -> None:
    """Configure the generated project to use its owned Dagster deployment for WAP."""
    token = service_token("phlo-api", wap_service_secret(config))
    location_name, repository_name = discover_dagster_selector(config, token)
    with (config.project_dir / "phlo.yaml").open("a", encoding="utf-8") as stream:
        stream.write(
            "\ndefault_environment: golden_path\n"
            "environments:\n"
            "  golden_path:\n"
            f"    dagster_location: {location_name}\n"
            "    nessie_ref: main\n"
            "wap:\n"
            "  enabled: true\n"
            "  job_name: __ASSET_JOB\n"
            f"  repository_location_name: {location_name}\n"
            f"  repository_name: {repository_name}\n"
            "  dagster_url: http://127.0.0.1:3000/graphql\n"
        )


def dagster_runtime_user(config: RunConfig) -> str:
    """Resolve the Dagster container's configured runtime UID and GID."""
    result = run(
        compose_command(config, "config", "--format", "json"),
        cwd=config.project_dir,
        capture_output=True,
    )
    try:
        compose = json.loads(result.stdout)
        environment = compose["services"]["dagster"]["environment"]
        uid = environment["PHLO_RUNTIME_UID"]
        gid = environment["PHLO_RUNTIME_GID"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError("resolved Compose config lacks Dagster runtime UID/GID") from exc
    if (
        not isinstance(uid, str)
        or not uid.isdecimal()
        or not isinstance(gid, str)
        or not gid.isdecimal()
    ):
        raise RuntimeError("resolved Compose config has invalid Dagster runtime UID/GID")
    return f"{uid}:{gid}"


#: A healthy launch returns in about a minute; the part's job timeout is 25.
WAP_LAUNCH_TIMEOUT_SECONDS = 600


def materialize_wap(config: RunConfig) -> WapRun:
    """Launch the generated ingestion asset through the public WAP CLI path."""
    token = service_token("phlo-api", wap_service_secret(config))
    runtime_user = dagster_runtime_user(config)
    environment = dict(os.environ)
    environment["PHLO_DAGSTER_ACCESS_TOKEN"] = token
    environment["PHLO_LOG_FILE_TEMPLATE"] = f"/tmp/phlo-{config.project_name}-{{YMD}}.log"
    # The in-container CLI is a standalone launcher: keyed materialization claims
    # a durable journal before submitting, and the project bind mount is the one
    # directory the host-side operations calls and this launcher both persist to.
    environment["PHLO_OPERATIONS_JOURNAL_DIR"] = "/app/.phlo/operations-journal"
    try:
        result = run(
            command(
                *compose_command(
                    config,
                    "exec",
                    "--no-TTY",
                    "--user",
                    runtime_user,
                    "--env",
                    "PHLO_DAGSTER_ACCESS_TOKEN",
                    "--env",
                    "PHLO_LOG_FILE_TEMPLATE",
                    "--env",
                    "PHLO_OPERATIONS_JOURNAL_DIR",
                    "--workdir",
                    "/app",
                    "dagster",
                ),
                "phlo",
                "run",
                "dlt_events",
                "--partition",
                config.partition,
                "--json",
            ),
            cwd=config.project_dir,
            env=environment,
            capture_output=True,
            timeout=WAP_LAUNCH_TIMEOUT_SECONDS,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"WAP materialization failed: {exc.stdout}\n{exc.stderr}") from exc
    except subprocess.TimeoutExpired as exc:
        # A launch that never returns would otherwise run into the job timeout
        # with its output captured and lost.
        raise RuntimeError(
            f"WAP materialization did not finish in {WAP_LAUNCH_TIMEOUT_SECONDS}s: "
            f"{exc.stdout!r}\n{exc.stderr!r}"
        ) from exc
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"WAP launch did not return a JSON envelope: {result.stdout!r} {result.stderr!r}"
        ) from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise RuntimeError(f"WAP launch did not return a Dagster run ID: {result.stdout!r}")
    logical_run_id = data.get("logical_run_id")
    dagster_run_id = data.get("run_id")
    if (
        not isinstance(logical_run_id, str)
        or not logical_run_id
        or not isinstance(dagster_run_id, str)
        or not dagster_run_id
    ):
        raise RuntimeError(f"WAP launch did not return a Dagster run ID: {result.stdout!r}")
    return WapRun(logical_run_id=logical_run_id, dagster_run_id=dagster_run_id)


def wait_for_wap_promotion(config: RunConfig, wap_run: WapRun) -> None:
    """Require the launched WAP run to succeed and promote its owned branch."""
    token = service_token("phlo-api", wap_service_secret(config))
    dagster_url = service_url(config, "dagster", 3000, "/graphql")
    run_query = """query Run($runId: ID!) {
  pipelineRunOrError(runId: $runId) {
    __typename
    ... on Run { status tags { key value } }
    ... on PythonError { message }
  }
}"""
    deadline = time.monotonic() + WAP_RUN_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        payload = graphql(dagster_url, run_query, {"runId": wap_run.dagster_run_id}, token)
        run_data = (payload.get("data", {}) if isinstance(payload.get("data"), dict) else {}).get(
            "pipelineRunOrError", {}
        )
        if not isinstance(run_data, dict):
            raise RuntimeError(f"Dagster did not return WAP run data: {run_data!r}")
        status = run_data.get("status")
        if status in {"FAILURE", "CANCELED", "CANCELING"}:
            raise RuntimeError(f"WAP Dagster run finished with {status}")
        if status == "SUCCESS":
            break
        _sleep(1)
    else:
        raise TimeoutError(f"WAP Dagster run did not finish: {wap_run.dagster_run_id}")

    deadline = time.monotonic() + WAP_PROMOTION_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        payload = graphql(dagster_url, run_query, {"runId": wap_run.dagster_run_id}, token)
        run_data = (payload.get("data", {}) if isinstance(payload.get("data"), dict) else {}).get(
            "pipelineRunOrError", {}
        )
        tags = (
            {
                str(tag.get("key")): str(tag.get("value"))
                for tag in run_data.get("tags", [])
                if isinstance(tag, dict)
                and tag.get("key") is not None
                and tag.get("value") is not None
            }
            if isinstance(run_data, dict)
            else {}
        )
        if tags.get("phlo/wap_promoted") == "true":
            return
        _sleep(1)
    raise TimeoutError(f"WAP run was not promoted: {wap_run.dagster_run_id}")


def configure_report_token(
    config: RunConfig,
    wap_run: WapRun,
    token: str,
    extra: dict[str, dict[str, object]] | None = None,
) -> None:
    """Register a reader scoped to the actual CLI-created run, then reload the API."""
    tokens = {
        token: {
            "subject": "release-golden-path-report-reader",
            "attributes": {
                "qa001_role": "report_reader",
                "phlo.run_report_resource_id": (
                    f"project_id={config.project_name}|run_id={wap_run.logical_run_id}|attempt=1"
                ),
            },
        },
        **(extra or {}),
    }
    env_local = settings_env_path(config.project_dir / ".phlo")
    lines = env_local.read_text(encoding="utf-8").splitlines()
    lines = [line for line in lines if not line.startswith("PHLO_AUTH_SERVICE_TOKENS=")]
    lines.append(f"PHLO_AUTH_SERVICE_TOKENS={json.dumps(tokens)}")
    env_local.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run(
        compose_command(
            config,
            "up",
            "--wait",
            "--wait-timeout",
            "60",
            "--no-build",
            "--no-deps",
            "--force-recreate",
            "phlo-api",
        ),
        cwd=config.project_dir,
    )


def fetch_run_report(config: RunConfig, wap_run: WapRun, token: str) -> dict[str, object]:
    """Read one exact run report, waiting for its durable projection."""
    url = service_url(
        config,
        "phlo-api",
        4000,
        f"/api/v1/projects/{config.project_name}/runs/{wap_run.logical_run_id}/attempts/1/report",
    )
    deadline = time.monotonic() + RUN_REPORT_TIMEOUT_SECONDS
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(
                url,
                headers={"Authorization": f"Bearer {token}"},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = json.load(response)
            if isinstance(payload, dict) and payload.get("run_id") == wap_run.logical_run_id:
                return payload
            raise RuntimeError(f"run report returned the wrong run: {payload!r}")
        except (urllib.error.HTTPError, urllib.error.URLError, RuntimeError) as exc:
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            last_error = exc
            _sleep(1)
    else:
        raise RuntimeError(
            f"run report was not available for {wap_run.logical_run_id}: {last_error}"
        )


def verify_run_report(config: RunConfig, wap_run: WapRun) -> None:
    """Prove the scoped service token reads its report and no other report."""
    fetch_run_report(config, wap_run, config.report_token)

    other_url = service_url(
        config,
        "phlo-api",
        4000,
        f"/api/v1/projects/{config.project_name}/runs/{wap_run.logical_run_id}-other/attempts/1/report",
    )
    request = urllib.request.Request(
        other_url,
        headers={"Authorization": f"Bearer {config.report_token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10):
            pass
    except urllib.error.HTTPError as exc:
        with exc:
            body = json.load(exc)
        if exc.code == 403 and body == {
            "error": {"code": "forbidden", "message": "run_report_scope_mismatch"},
        }:
            return
        raise RuntimeError(f"unexpected scoped report response: {exc.code} {body!r}") from exc
    raise RuntimeError("scoped report token read another run report")


#: A signed-in caller the policy grants nothing, for the API's 403 response.
UNPRIVILEGED_SUBJECT = "release-golden-path-unprivileged"


def api_response(url: str, token: str | None = None) -> tuple[int, object]:
    """Return one API response's status and JSON body, including error responses."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(
            request, timeout=30
        ) as response:  # reason: URL is the local stack API
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        with exc:
            raw = exc.read()
        status = exc.code
    try:
        return status, json.loads(raw or b"null")
    except json.JSONDecodeError:
        return status, raw.decode("utf-8", "replace")


def enable_api_audit(config: RunConfig) -> None:
    """Opt the stack in to durable API audit, the one phlo.yaml setting."""
    config_file = config.project_dir / "phlo.yaml"
    text = config_file.read_text(encoding="utf-8")
    if re.search(r"^api:", text, re.MULTILINE):
        raise RuntimeError("generated project config already has an api section")
    config_file.write_text(text.rstrip("\n") + "\napi:\n  audit: true\n", encoding="utf-8")


def _stack_psql(config: RunConfig, query: str) -> str:
    """Run one query in the stack's metadata database and return its bare output."""
    result = run(
        compose_command(
            config,
            "exec",
            "--no-TTY",
            "postgres",
            "sh",
            "-c",
            'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"',
            "sh",
            query,
        ),
        cwd=config.project_dir,
        capture_output=True,
    )
    return result.stdout.strip()


def audited_denials(config: RunConfig, subject: str) -> int:
    """Count sealed API denial records for one caller in the durable audit log.

    The audit table is created with the first sealed record, so a stack that
    has not audited anything yet has none: that counts as zero records.
    """
    if _stack_psql(config, "SELECT to_regclass('compliance_audit_log') IS NOT NULL") != "t":
        return 0
    query = (
        "SELECT count(*) FROM compliance_audit_log WHERE surface = 'phlo-api' "
        f"AND event_data->>'actor_subject' = '{subject}' "
        "AND event_data->>'decision' = 'deny'"
    )
    return int(_stack_psql(config, query) or 0)


def verify_promoted_run_evidence_complete(config: RunConfig, wap_run: WapRun) -> None:
    """Require the promoted WAP run's evidence to reconcile complete.

    Promotion reconciles the run against the WAP evidence profile of the
    providers it used; any stage, record or terminal event those providers did
    not record leaves it incomplete. The WAP report names what was missing.
    """
    deadline = time.monotonic() + RUN_REPORT_TIMEOUT_SECONDS
    completeness: object = None
    while time.monotonic() < deadline:
        payload = fetch_run_report(config, wap_run, config.report_token)
        lifecycle = payload.get("lifecycle")
        run = lifecycle.get("run") if isinstance(lifecycle, dict) else None
        completeness = run.get("evidence_completeness") if isinstance(run, dict) else None
        if completeness == "complete":
            return
        _sleep(1)
    report_path = config.project_dir / ".phlo" / "wap-reports" / f"{wap_run.logical_run_id}.json"
    try:
        wap_report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        wap_report = {}
    raise RuntimeError(
        f"promoted WAP run {wap_run.logical_run_id} evidence is {completeness!r}, not complete; "
        f"missing: {wap_report.get('missing_evidence')!r}, "
        f"profile: {wap_report.get('evidence_profile')!r}"
    )


def verify_api_access_matrix(config: RunConfig, wap_run: WapRun) -> dict[str, object]:
    """Demonstrate the API's 401, 403 and 503 responses on the running stack.

    Anonymous callers get 401, a signed-in caller without a grant gets 403 and
    is recorded in the durable audit log, and a stopped metadata database gives
    503 rather than a partial answer, then recovers once it is back.
    """
    unprivileged = secrets.token_hex(32)
    configure_report_token(
        config,
        wap_run,
        config.report_token,
        {unprivileged: {"subject": UNPRIVILEGED_SUBJECT, "attributes": {}}},
    )
    url = service_url(
        config,
        "phlo-api",
        4000,
        f"/api/v1/projects/{config.project_name}/runs/{wap_run.logical_run_id}/attempts/1/report",
    )
    fetch_run_report(config, wap_run, config.report_token)
    matrix: dict[str, object] = {}

    status, body = api_response(url)
    if status != 401:
        raise CandidateError(f"anonymous API request was not refused with 401: {status} {body!r}")
    matrix["anonymous"] = status

    before = audited_denials(config, UNPRIVILEGED_SUBJECT)
    status, body = api_response(url, unprivileged)
    if status != 403 or body != {"error": {"code": "forbidden", "message": "access_denied"}}:
        raise CandidateError(f"ungranted API caller was not refused with 403: {status} {body!r}")
    matrix["insufficient_grant"] = status
    if audited_denials(config, UNPRIVILEGED_SUBJECT) != before + 1:
        raise CandidateError("the 403 denial was not sealed into the durable API audit log")
    matrix["denial_audited"] = True

    run(compose_command(config, "stop", "postgres"), cwd=config.project_dir, capture_output=True)
    try:
        status, body = api_response(url, config.report_token)
    finally:
        run(
            compose_command(
                config,
                "up",
                "--wait",
                "--wait-timeout",
                "120",
                "--no-build",
                "--no-deps",
                "postgres",
            ),
            cwd=config.project_dir,
            capture_output=True,
        )
    if status != 503:
        raise CandidateError(f"API did not answer 503 with its database stopped: {status} {body!r}")
    matrix["backend_unavailable"] = status
    code = None
    if isinstance(body, dict):
        error, detail = body.get("error"), body.get("detail")
        if isinstance(error, dict):
            code = error.get("code")
        elif isinstance(detail, dict):
            code = detail.get("error")
    matrix["backend_unavailable_code"] = code
    fetch_run_report(config, wap_run, config.report_token)
    matrix["recovered"] = True
    return matrix


def verify_rejected_wap_report(config: RunConfig, wap_run: WapRun) -> None:
    """Require durable rejected-quality evidence and prove that run was not promoted."""
    payload = fetch_run_report(config, wap_run, config.rejection_report_token)
    deadline = time.monotonic() + RUN_REPORT_TIMEOUT_SECONDS
    while True:
        catalog_changes = payload.get("catalog_changes")
        if isinstance(catalog_changes, list) and any(
            isinstance(change, dict) and change.get("merge_outcome") == "rejected_quality"
            for change in catalog_changes
        ):
            break
        if time.monotonic() >= deadline:
            break
        _sleep(1)
        payload = fetch_run_report(config, wap_run, config.rejection_report_token)

    quality = payload.get("quality")
    if not isinstance(quality, list) or not any(
        isinstance(result, dict)
        and result.get("blocking") is True
        and result.get("passed") is False
        for result in quality
    ):
        raise RuntimeError(
            f"rejected WAP report lacks a blocking failed quality result: {payload!r}"
        )
    if not isinstance(catalog_changes, list) or not any(
        isinstance(change, dict) and change.get("merge_outcome") == "rejected_quality"
        for change in catalog_changes
    ):
        raise RuntimeError(f"rejected WAP report lacks rejection evidence: {payload!r}")

    token = service_token("phlo-api", wap_service_secret(config))
    dagster_url = service_url(config, "dagster", 3000, "/graphql")
    run_query = """query Run($runId: ID!) {
  pipelineRunOrError(runId: $runId) {
    __typename
    ... on Run { tags { key value } }
    ... on PythonError { message }
  }
}"""
    response = graphql(dagster_url, run_query, {"runId": wap_run.dagster_run_id}, token)
    run_data = (response.get("data", {}) if isinstance(response.get("data"), dict) else {}).get(
        "pipelineRunOrError", {}
    )
    if not isinstance(run_data, dict):
        raise RuntimeError(f"Dagster did not return rejected WAP run data: {run_data!r}")
    tags = {
        str(tag.get("key")): str(tag.get("value"))
        for tag in run_data.get("tags", [])
        if isinstance(tag, dict) and tag.get("key") is not None and tag.get("value") is not None
    }
    if tags.get("phlo/wap_promoted") == "true":
        raise RuntimeError(f"quality-rejected WAP run was promoted: {wap_run.dagster_run_id}")


def verify_rows(
    config: RunConfig, table: str = "raw.events", expected_count: int = FIXTURE_ROW_COUNT
) -> None:
    """Require an Iceberg table's Trino row count to match expectations."""
    query = f"SELECT count(*) FROM iceberg.{table}"
    try:
        result = run(
            compose_command(config, "exec", "--no-TTY", "trino", "trino", "--execute", query),
            cwd=config.project_dir,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        details = "\n".join(
            output.strip() for output in (exc.stdout, exc.stderr) if output and output.strip()
        )
        raise RuntimeError(f"Trino query failed for {table}: {details or exc}") from exc
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    try:
        last_line = result.stdout.strip().splitlines()[-1].strip()
        if len(last_line) >= 2 and last_line[0] == last_line[-1] and last_line[0] in "'\"":
            last_line = last_line[1:-1].strip()
        if not last_line.isdigit():
            raise ValueError(last_line)
        count = int(last_line)
    except (IndexError, ValueError) as exc:
        raise RuntimeError(f"Trino returned no row count for {table}: {result.stdout!r}") from exc
    if count != expected_count:
        raise RuntimeError(
            f"{table} row count {count} does not match expected {expected_count} "
            f"for partition {config.partition}"
        )


def emit_runtime_diagnostics(config: RunConfig) -> None:
    """Keep raw service logs private; provider output can contain credentials."""
    directory = Path(
        tempfile.mkdtemp(prefix="phlo-runtime-private-", dir=config.project_dir.parent)
    )
    for service in RUNTIME_DIAGNOSTIC_SERVICES:
        try:
            result = run(
                compose_command(config, "logs", "--no-color", "--timestamps", service),
                cwd=config.project_dir,
                capture_output=True,
            )
            descriptor = os.open(
                directory / f"{service}.log", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(result.stdout + result.stderr)
        except Exception as exc:
            print(
                f"release golden path diagnostics failed for {service}: {type(exc).__name__}",
                file=sys.stderr,
            )
    print(f"Private runtime diagnostics retained at {directory}", file=sys.stderr)


def emit_missing_raw_diagnostics(config: RunConfig) -> None:
    """Report recent Dagster run IDs and statuses when raw-table verification fails."""
    query = """query RecentRuns {
  runsOrError(limit: 5) {
    __typename
    ... on Runs { results { runId status jobName } }
    ... on PythonError { message }
  }
}"""
    try:
        payload = graphql(
            service_url(config, "dagster", 3000, "/graphql"),
            query,
            {},
            service_token("phlo-api", wap_service_secret(config)),
        )
        run_data = (
            payload.get("data", {}).get("runsOrError", {})
            if isinstance(payload.get("data"), dict)
            else {}
        )
        print(f"release golden path Dagster runs: {json.dumps(run_data, sort_keys=True)}")
    except Exception as exc:
        print(f"release golden path Dagster run diagnostics failed: {exc}", file=sys.stderr)


def cleanup(
    config: RunConfig,
    *,
    owned_paths: set[Path],
    temporary_root: Path | None = None,
) -> list[Exception]:
    """Tear down the stack and delete owned paths, returning any failures."""
    errors: list[Exception] = []
    if config.compose_file.exists():
        try:
            run(
                compose_command(
                    config, "--profile", "api", "down", "--volumes", "--remove-orphans"
                ),
                cwd=config.project_dir,
            )
        except Exception as exc:
            errors.append(exc)
    # Only after the stack is down: Compose read its secrets from this server.
    from release_integrations_acceptance import cleanup as cleanup_integrations

    cleanup_integrations(config)
    paths = set(owned_paths)
    if temporary_root:
        paths.add(temporary_root)
    for path in sorted(paths, key=lambda candidate: len(candidate.parts), reverse=True):
        try:
            remove_tree(path)
        except Exception as exc:
            errors.append(exc)
    return errors


# The recorder may still write here too, as in `_remove_while_written`.
_EMPTY_CLEANUP = (
    "for attempt in 1 2 3 4 5; do "
    "rm -rf /cleanup/* /cleanup/.[!.]* /cleanup/..?* && exit 0; sleep 1; "
    "done; exit 1"
)


def remove_tree(path: Path) -> None:
    """Delete a run-owned directory, including files containers wrote as root."""
    try:
        _remove_while_written(path)
    except FileNotFoundError:
        pass
    except PermissionError:
        # Containers write root-owned files the host user cannot delete;
        # remove them through a throwaway container and retry as the host.
        run(
            command(
                "docker",
                "run",
                "--rm",
                "--volume",
                f"{path}:/cleanup",
                "alpine:3.25.1",
                "sh",
                "-c",
                _EMPTY_CLEANUP,
            ),
            cwd=path.parent,
        )
        _remove_while_written(path)


def _remove_while_written(path: Path, *, attempts: int = 5) -> None:
    """Delete a directory that the project's service recorder may still write to.

    The recorder is a process of its own that outlives ``compose down`` for a
    short time, so a file can appear while its folder is being deleted.
    """
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except OSError as exc:
            if exc.errno != errno.ENOTEMPTY or attempt == attempts - 1:
                raise
            _sleep(1.0)


# ---------------------------------------------------------------------------
# Candidate mode: the complete runtime journey is bound to one
# immutable candidate BOM, producing one canonical evidence bundle.
# ---------------------------------------------------------------------------


class CandidateError(RuntimeError):
    """The candidate journey cannot continue against the staged BOM."""


def bom_artifacts(bom: dict[str, object], kind: str) -> list[dict[str, object]]:
    """Return every BOM artifact of one kind."""
    return [dict(artifact) for artifact in bom["artifacts"] if artifact["kind"] == kind]  # type: ignore[arg-type]


def bom_release_version(bom: dict[str, object]) -> str:
    """Return the candidate's release version from the source artifact."""
    sources = bom_artifacts(bom, bom_module.KIND_SOURCE)
    if len(sources) != 1:
        raise CandidateError("BOM must carry exactly one source identity artifact")
    return str(sources[0]["version"])


def bom_package_requirements(bom: dict[str, object], packages: tuple[str, ...]) -> list[str]:
    """Pin dependency resolution to each package's independently versioned BOM wheel."""
    versions = {
        str(artifact["name"]): str(artifact["version"])
        for artifact in bom_artifacts(bom, bom_module.KIND_WHEEL)
    }
    return [f"{name}=={versions[name]}" for name in packages]


def verify_candidate_bom(config: RunConfig) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Re-derive every BOM invariant and verify every staged distribution digest."""
    bom = config.bom
    assert bom is not None and config.staging_dir is not None
    bom_module.verify_staged_distributions(bom, config.staging_dir)
    distributions = bom_artifacts(bom, bom_module.KIND_SDIST) + bom_artifacts(
        bom, bom_module.KIND_WHEEL
    )
    first_party = bom_artifacts(bom, bom_module.KIND_FIRST_PARTY_IMAGE)
    providers = bom_artifacts(bom, bom_module.KIND_PROVIDER_IMAGE)
    result = {
        "canonical_candidate_digest": bom["canonical_candidate_digest"],
        "release_commit": bom["release_commit"],
        "distribution_count": len(distributions),
        "first_party_image_count": len(first_party),
        "provider_image_count": len(providers),
        "staging_dir": str(config.staging_dir),
        "source_checkout": False,
    }
    exercised = bom_artifacts(bom, bom_module.KIND_SUPPORT_MANIFEST) + bom_artifacts(
        bom, bom_module.KIND_SOURCE
    )
    return result, exercised


_REQUIREMENT_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _wheel_requirements(wheel: Path) -> set[str]:
    """Return the distribution names a wheel requires outside its extras.

    Other markers are not evaluated: callers keep only first-party BOM wheels,
    and no first-party requirement carries one. This runs under the runner's
    bare python3, which may lack ``packaging``.
    """
    import zipfile

    with zipfile.ZipFile(wheel) as archive:
        metadata = next(name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        text = archive.read(metadata).decode("utf-8")
    names: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("Requires-Dist:"):
            continue
        requirement = line.removeprefix("Requires-Dist:")
        if ";" in requirement and "extra ==" in requirement.split(";", 1)[1]:
            continue
        match = _REQUIREMENT_NAME.match(requirement)
        if match:
            names.add(match.group(1).lower().replace("_", "-"))
    return names


_SUPPORT_MANIFEST = Path(__file__).resolve().parents[1] / bom_module.SUPPORT_MANIFEST_PATH


def operator_wheels(config: RunConfig) -> list[dict[str, object]]:
    """Return the BOM wheels an operator of the core stack installs.

    Every package is published, but the golden path proves the blessed core a
    fresh project gets, so optional plugins stay out of the operator
    environment. First-party dependencies of the core come along.
    """
    bom = config.bom
    assert bom is not None
    wheels = {
        str(artifact["name"]): artifact for artifact in bom_artifacts(bom, bom_module.KIND_WHEEL)
    }
    # The candidate pins its own support manifest; the checkout's is a fallback.
    pinned = bom.get("support_manifest")
    support = json.loads(
        pinned if isinstance(pinned, str) else _SUPPORT_MANIFEST.read_text(encoding="utf-8")
    )
    pending = [
        str(package["name"])
        for package in support["packages"]
        if package.get("scope") == "blessed_core" and package["name"] in wheels
    ]
    staged: dict[str, Path] = {}
    if config.staging_dir is not None:
        distributions = config.staging_dir / "distributions"
        staged = {bom_module.file_sha256(path): path for path in distributions.glob("*.whl")}
    selected: set[str] = set()
    while pending:
        name = pending.pop()
        if name in selected:
            continue
        selected.add(name)
        # verify_candidate_bom owns digest checks; an unstaged wheel adds no dependencies.
        wheel = staged.get(str(wheels[name]["digest"]))
        if wheel is not None:
            pending.extend(
                dependency for dependency in _wheel_requirements(wheel) if dependency in wheels
            )
    return [wheels[name] for name in sorted(selected)]


def write_hashed_requirements(config: RunConfig, path: Path) -> Path:
    """Pin each operator wheel with its exact digest for hash-enforced installation."""
    bom = config.bom
    assert bom is not None
    lines = []
    for artifact in operator_wheels(config):
        lines.append(
            f"{artifact['name']}=={artifact['version']} --hash=sha256:{artifact['digest']}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def install_operator_from_bom(
    config: RunConfig,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Install the operator venv from exact BOM bytes with installer-side hashes."""
    bom = config.bom
    assert bom is not None and config.staging_dir is not None
    distributions = config.staging_dir / "distributions"
    wheels = operator_wheels(config)
    packages = tuple(str(artifact["name"]) for artifact in wheels)
    requirements = write_hashed_requirements(
        config, config.operator_env.parent / "candidate-requirements.txt"
    )
    run(command("uv", "venv", str(config.operator_env), "--python", "3.12"), cwd=config.repo_root)
    # Exact bytes first: the installer itself rejects any wheel whose content
    # does not hash to its BOM digest. --no-config keeps the workspace's own
    # [tool.uv] constraints (unpinned ranges) out of this hash-only install.
    run(
        command(
            "uv",
            "pip",
            "install",
            "--no-config",
            "--python",
            str(config.operator_python),
            "--no-index",
            "--no-deps",
            "--require-hashes",
            "--find-links",
            str(distributions),
            "-r",
            str(requirements),
        ),
        cwd=config.repo_root,
    )
    # Dependency closure from PyPI with first-party packages version-pinned;
    # the final force-local reinstall below restores exact BOM bytes.
    run(
        command(
            "uv",
            "pip",
            "install",
            "--python",
            str(config.operator_python),
            "--find-links",
            str(distributions),
            *bom_package_requirements(bom, packages),
        ),
        cwd=config.repo_root,
    )
    force_local_install(config, config.operator_python, *packages)
    installed = verify_installed_versions(config)
    return (
        {
            "requirement_hashes_enforced": True,
            "installed_versions": installed,
            "no_source_import": True,
        },
        bom_artifacts(bom, bom_module.KIND_SDIST) + wheels,
    )


def verify_installed_versions(config: RunConfig) -> dict[str, str]:
    """Require every installed first-party distribution to match its BOM version."""
    bom = config.bom
    assert bom is not None
    result = run(
        command("uv", "pip", "freeze", "--python", str(config.operator_python)),
        cwd=config.repo_root,
        capture_output=True,
    )
    installed: dict[str, str] = {}
    for line in result.stdout.splitlines():
        name, separator, version = line.strip().partition("==")
        if separator:
            installed[name.lower().replace("_", "-")] = version
    mismatches = {}
    expected = operator_wheels(config)
    for artifact in expected:
        name, version = str(artifact["name"]), str(artifact["version"])
        actual = installed.get(name)
        if actual != version:
            mismatches[name] = f"expected {version}, installed {actual!r}"
    if mismatches:
        raise CandidateError(f"installed artifacts do not match the BOM: {mismatches!r}")
    return {
        name: installed[name]
        for name in installed
        if name in {str(artifact["name"]) for artifact in expected}
    }


def install_project_dependencies_from_bom(config: RunConfig) -> None:
    """Install plugin dependencies into the generated project venv from the BOM."""
    bom = config.bom
    assert bom is not None
    run(command("uv", "venv", str(config.project_env), "--python", "3.12"), cwd=config.project_dir)
    run(
        command(
            "uv",
            "pip",
            "install",
            "--python",
            str(config.project_python),
            "--find-links",
            str(config.wheelhouse),
            *bom_package_requirements(bom, PROJECT_PACKAGES),
        ),
        cwd=config.project_dir,
    )
    force_local_install(config, config.project_python, *PROJECT_PACKAGES)


def write_quality_gate_fixture(config: RunConfig) -> None:
    """Install the directive-driven WAP quality check used by candidate mode."""
    fixture = config.project_dir / "domains" / "csv" / "ingest" / "release_wap_check.py"
    fixture.write_text(
        f"""import json
from pathlib import Path

import dagster as dg


@dg.asset_check(asset="dlt_events")
def release_golden_path_wap_check(context) -> dg.AssetCheckResult:
    directive = {{}}
    try:
        directive = json.loads(Path({QUALITY_DIRECTIVE_CONTAINER_PATH!r}).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    rejected = directive.get("reject_next_run") is True
    return dg.AssetCheckResult(
        passed=not rejected,
        metadata={{"reason": "intentional_quality_rejection" if rejected else "happy_path"}},
    )
""",
        encoding="utf-8",
    )


def write_operations_policy(config: RunConfig) -> None:
    """Grant the run's service principal the operations and lakehouse backup actions."""
    authorization_dir = config.project_dir / "access"
    roles_path = authorization_dir / "roles.yaml"
    if not roles_path.exists():
        roles_path.write_text(
            "version: 1\n"
            "roles:\n"
            "  operators:\n"
            "    description: Release golden-path operator principal\n"
            "subjects:\n"
            "  services:\n"
            f"    {OPERATOR_SERVICE_ACCOUNT}:\n"
            "      - operators\n",
            encoding="utf-8",
        )
    policies_path = authorization_dir / "policies.yaml"
    if not policies_path.exists():
        policies_path.write_text("policies: []\n", encoding="utf-8")
    with policies_path.open("a", encoding="utf-8") as stream:
        stream.write(
            "  - policy_id: release-golden-path-operations\n"
            "    effect: allow\n"
            "    principal:\n"
            "      roles:\n"
            "        - operators\n"
            "    action: operations.*\n"
            "    resource:\n"
            '      type: "*"\n'
            '      id_pattern: "*"\n'
            "  - policy_id: release-golden-path-lakehouse-backup\n"
            "    effect: allow\n"
            "    principal:\n"
            "      roles:\n"
            "        - operators\n"
            "    action: lakehouse.*\n"
            "    resource:\n"
            "      type: lakehouse\n"
            '      id_pattern: "*"\n'
        )


def compose_config_json(config: RunConfig) -> dict[str, object]:
    """Return the normalized Compose configuration as JSON."""
    result = run(
        compose_command(config, "--profile", "api", "config", "--format", "json"),
        cwd=config.project_dir,
        capture_output=True,
    )
    return dict(json.loads(result.stdout))


def shared_compose_network(document: dict[str, object]) -> str:
    """Return the one non-internal Compose network that acceptance services join.

    Internal networks, such as the private Dagster code-server network, isolate
    services from everything else; attaching a test service to one would make it
    unreachable, so they never count as the shared network.
    """
    networks = document.get("networks")
    if not isinstance(networks, dict):
        raise CandidateError("Acceptance requires one explicit shared test network")
    shared = [
        definition
        for definition in networks.values()
        if isinstance(definition, dict) and not definition.get("internal")
    ]
    if len(shared) != 1:
        raise CandidateError("Acceptance requires one explicit shared test network")
    name = shared[0].get("name")
    if not isinstance(name, str) or not name:
        raise CandidateError("Acceptance shared network has no resolved name")
    return name


def pin_candidate_images(config: RunConfig) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Rewrite every generated image reference to its exact BOM digest."""
    bom = config.bom
    assert bom is not None
    phlo_images = {
        str(artifact["name"]): artifact
        for artifact in (
            bom_artifacts(bom, bom_module.KIND_FIRST_PARTY_IMAGE)
            + bom_artifacts(bom, bom_module.KIND_PROVIDER_IMAGE)
        )
        if str(artifact["name"]).startswith(bom_module.FIRST_PARTY_IMAGE_PREFIX)
    }
    providers = {
        (str(artifact["name"]), str(artifact["digest"])): artifact
        for artifact in bom_artifacts(bom, bom_module.KIND_PROVIDER_IMAGE)
    }
    compose = compose_config_json(config)
    services = compose.get("services")
    if not isinstance(services, dict) or not services:
        raise CandidateError("generated Compose configuration has no services")
    replacements: dict[str, str] = {}
    pinned: list[dict[str, object]] = []
    for service_name, service in sorted(services.items()):
        if not isinstance(service, dict):
            continue
        image = service.get("image")
        if not isinstance(image, str) or not image:
            raise CandidateError(f"service {service_name!r} has no image reference")
        name, tag, digest = bom_module.parse_image_reference(image)
        if name.startswith(bom_module.FIRST_PARTY_IMAGE_PREFIX):
            entry = phlo_images.get(name)
            if entry is None:
                raise CandidateError(f"phlo-owned image {image!r} is not part of the candidate BOM")
            # A reference already pinned to the exact BOM digest is the candidate
            # image; otherwise its tag must name the BOM version.
            if digest is not None:
                if digest != entry["digest"] or tag not in ("", str(entry["version"])):
                    raise CandidateError(
                        f"phlo-owned image {image!r} does not match the BOM digest "
                        f"{entry['digest']!r}"
                    )
            elif str(entry["version"]) != tag:
                raise CandidateError(
                    f"phlo-owned image {image!r} does not match the BOM version "
                    f"{entry['version']!r}"
                )
            replacement = f"{name}@{entry['digest']}"
        else:
            if digest is None or (name, digest) not in providers:
                raise CandidateError(
                    f"image {image!r} is not pinned in the candidate BOM; "
                    "candidate mode never consumes a mutable tag"
                )
            replacement = image
        replacements[service_name] = replacement
        pinned.append(
            {
                "kind": entry["kind"]
                if name.startswith(bom_module.FIRST_PARTY_IMAGE_PREFIX)
                else bom_module.KIND_PROVIDER_IMAGE,
                "name": name,
                "digest": replacement.split("@", 1)[1] if "@" in replacement else str(digest),
                "service": service_name,
            }
        )
    candidate_layer = config.project_dir / ".phlo" / "compose.candidate.json"
    candidate_layer.write_text(
        json.dumps(
            {"services": {name: {"image": image} for name, image in replacements.items()}},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    normalized = compose_config_json(config)
    normalized_services = normalized.get("services", {})
    if not isinstance(normalized_services, dict):
        raise CandidateError("normalized Compose configuration has no service mapping")
    actual = {
        name: service.get("image")
        for name, service in normalized_services.items()
        if isinstance(service, dict)
    }
    if actual != replacements:
        raise CandidateError("normalized Compose images do not match the candidate BOM pins")
    return (
        {
            "digest_pinned_images": sorted(set(replacements.values())),
            "build_fallback": "disabled (--no-build; every reference is a digest)",
        },
        pinned,
    )


def pull_with_retries(pull: Callable[[], object], *, attempts: int = 3) -> None:
    """Pull images by digest, trying again when a registry drops a request.

    The digests are fixed, so another attempt can only fetch the same images.
    """
    for attempt in range(1, attempts + 1):
        try:
            pull()
            return
        except subprocess.CalledProcessError as exc:
            reason = "\n".join((exc.stderr or "").strip().splitlines()[-5:])
            print(f"Image pull {attempt} of {attempts} failed. {reason}", flush=True)
            if attempt == attempts:
                raise
            _sleep(10.0 * attempt)


def start_stack_candidate(config: RunConfig) -> None:
    """Pull exact digests and start the stack without any build fallback."""
    try:
        pull_with_retries(
            lambda: run(
                compose_command(config, "--profile", "api", "pull"),
                cwd=config.project_dir,
                capture_output=True,
            )
        )
        run(
            compose_command(config, "--profile", "api", "up", "--detach", "--no-build"),
            cwd=config.project_dir,
            capture_output=True,
        )
    except subprocess.CalledProcessError:
        emit_runtime_diagnostics(config)
        raise


def preflight_environment(config: RunConfig) -> dict[str, str]:
    """The operator environment, plus consent to the generated host layer.

    On a host whose user is not the images' runtime user, ``services init``
    writes ``overrides/compose.host.yaml`` to map runtime UIDs. A protected
    environment refuses Compose layers unless allowed, and the live readiness
    adapters reach backends through Compose, so the run allows that layer.
    The golden path writes no other layer.
    """
    environment = ops_environment(config, authorized=False)
    if (config.project_dir / ".phlo" / "overrides" / "compose.host.yaml").is_file():
        environment["PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS"] = "true"
    return environment


def production_preflight(config: RunConfig) -> dict[str, object]:
    """Require the live production readiness report to pass on the running stack."""
    result = subprocess.run(
        command(
            str(config.operator_bin), "services", "preflight", "--production", "--live", "--json"
        ),
        cwd=config.project_dir,
        env=preflight_environment(config),
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        envelope = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CandidateError(
            f"preflight (exit {result.returncode}) returned no JSON report: "
            f"{result.stdout!r} {result.stderr!r}"
        ) from exc
    if (
        result.returncode != 0
        or not isinstance(envelope, dict)
        or envelope.get("schema_version") != 1
        or envelope.get("status") != "success"
        or envelope.get("exit_code") != 0
        or envelope.get("errors") != []
        or not isinstance(envelope.get("data"), dict)
        or not envelope["data"].get("passed")
    ):
        raise CandidateError(
            f"production preflight failed (exit {result.returncode}): {envelope!r} {result.stderr!r}"
        )
    report = envelope["data"]
    return {
        "environment": report.get("environment"),
        "stage": report.get("stage"),
        "checks": [
            {"id": check.get("id"), "state": str(check.get("state"))}
            for check in report.get("checks", [])
            if isinstance(check, dict)
        ],
    }


def compose_service_port(config: RunConfig, service: str, container_port: int) -> str:
    """Resolve one published dynamic host port for a Compose service."""
    result = run(
        compose_command(config, "port", service, str(container_port)),
        cwd=config.project_dir,
        capture_output=True,
    )
    address = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
    try:
        return address.rsplit(":", 1)[1]
    except IndexError as exc:
        raise CandidateError(
            f"could not resolve {service} port {container_port}: {address!r}"
        ) from exc


def operator_identity_environment(*, authorized: bool) -> dict[str, str]:
    """Return the regulated operator identity, without stack ports or secrets.

    Backup and restore read the project's own Compose and env files, and must
    work while the stack is down, so they get nothing else.
    """
    environment = dict(os.environ)
    environment["PHLO_REGULATED"] = "true"
    environment.pop("PHLO_SERVICE_ACCOUNT", None)
    environment.pop("PHLO_AUTH_SUBJECT", None)
    if authorized:
        environment["PHLO_SERVICE_ACCOUNT"] = OPERATOR_SERVICE_ACCOUNT
    return environment


def ops_environment(config: RunConfig, *, authorized: bool = False) -> dict[str, str]:
    """Build the operator environment for guarded operations against the stack."""
    environment = operator_identity_environment(authorized=authorized)
    for service, container_port, variable in COMPOSE_PORT_PROBES:
        environment[variable] = compose_service_port(config, service, container_port)
    environment["ICEBERG_S3_ENDPOINT"] = f"http://127.0.0.1:{environment['MINIO_API_PORT']}"
    values = read_project_env(config.project_dir / ".phlo", [str(config.operator_bin)])
    for key in (
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
    ):
        if key in values:
            environment[key] = values[key]
    environment.setdefault("POSTGRES_USER", "phlo")
    environment.setdefault("POSTGRES_DB", "phlo")
    minio_user = environment.get("MINIO_ROOT_USER", "minio")
    minio_password = environment.get("MINIO_ROOT_PASSWORD", "")
    if minio_password:
        environment["ICEBERG_S3_ACCESS_KEY"] = minio_user
        environment["ICEBERG_S3_SECRET_KEY"] = minio_password
    environment["PHLO_OPERATIONS_JOURNAL_DIR"] = str(
        config.project_dir / ".phlo" / "operations-journal"
    )
    return environment


def run_operations(
    config: RunConfig,
    *args: str,
    environment: dict[str, str],
) -> dict[str, object]:
    """Run one operations CLI command and parse its JSON envelope."""
    try:
        result = run(
            command(str(config.operator_bin), "operations", *args),
            cwd=config.project_dir,
            env=environment,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CandidateError(
            f"operations {' '.join(args[:2])} failed (exit {exc.returncode}): "
            f"{exc.stdout!r} {exc.stderr!r}"
        ) from exc
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CandidateError(
            f"operations {' '.join(args[:2])} returned no JSON envelope: "
            f"{result.stdout!r} {result.stderr!r}"
        ) from exc
    if isinstance(payload, dict) and {"schema_version", "data"} <= payload.keys():
        payload = payload["data"] or {}
    if isinstance(payload, dict) and payload.get("accepted") is False:
        raise CandidateError(f"operations {' '.join(args[:2])} was not accepted: {payload!r}")
    return dict(payload)


def negative_security(config: RunConfig) -> dict[str, object]:
    """Require an unauthenticated operations mutation to be refused."""
    environment = ops_environment(config, authorized=False)
    plan = config.project_dir / ".phlo" / "unauthorized-plan.json"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text("{}\n", encoding="utf-8")
    result = subprocess.run(
        command(
            str(config.operator_bin),
            "operations",
            "maintenance",
            "apply",
            "--plan",
            str(plan),
            "--confirmation-token",
            "not-a-token",
        ),
        cwd=config.project_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        raise CandidateError("unauthorized operations mutation was allowed")
    if "Authorization denied" not in result.stderr + result.stdout:
        raise CandidateError(
            f"unauthorized mutation failed for the wrong reason: "
            f"{result.stdout!r} {result.stderr!r}"
        )
    return {
        "denied_command": "operations.maintenance.apply",
        "denial": "authorization_denied",
        "exit_code": result.returncode,
    }


def run_plan_first_maintenance(config: RunConfig) -> dict[str, object]:
    """Prove inventory, mutation-free planning, and a token-bound maintenance apply."""
    environment = ops_environment(config, authorized=True)
    # Container writers have finished. Advertise the host endpoint to the
    # remaining operator clients without changing Nessie's internal S3 endpoint.
    layer_path = config.project_dir / ".phlo" / "compose.candidate.json"
    layer = json.loads(layer_path.read_text(encoding="utf-8"))
    layer["services"]["nessie"]["environment"] = {
        "nessie.catalog.service.s3.default-options.external-endpoint": environment[
            "ICEBERG_S3_ENDPOINT"
        ]
    }
    layer_path.write_text(json.dumps(layer, indent=2) + "\n", encoding="utf-8")
    # Regulated backup commands reject development override files. Freeze this
    # owned stack's effective configuration, including its image digests, as base.
    effective = compose_config_json(config)
    config.compose_file.write_text(json.dumps(effective, indent=2) + "\n", encoding="utf-8")
    for override in project_compose_layers(config.project_dir / ".phlo")[1:]:
        override.unlink(missing_ok=True)
    layer_path.unlink()
    run(
        compose_command(
            config, "up", "--wait", "--wait-timeout", "60", "--no-build", "--no-deps", "nessie"
        ),
        cwd=config.project_dir,
    )
    environment = ops_environment(config, authorized=True)
    inventory = run_operations(
        config, "maintenance", "inventory", "--json", environment=environment
    )
    tables = inventory.get("tables")
    if not isinstance(tables, list) or not tables:
        raise CandidateError("maintenance inventory is empty")
    plan = run_operations(
        config,
        "maintenance",
        "plan",
        "--operation",
        "snapshot_expiry",
        "--table",
        "raw.events",
        "--ref",
        "main",
        "--json",
        environment=environment,
    )
    plan_path = config.project_dir / ".phlo" / "maintenance-plan.json"
    plan_path.write_text(json.dumps(plan, indent=2, sort_keys=True), encoding="utf-8")
    applied = run_operations(
        config,
        "maintenance",
        "apply",
        "--plan",
        str(plan_path),
        "--confirmation-token",
        str(plan.get("plan_token", "")),
        "--json",
        environment=environment,
    )
    return {"inventory_tables": len(tables), "operation": "snapshot_expiry", "apply": applied}


def run_phlo_json(
    config: RunConfig,
    *args: str,
    environment: dict[str, str],
) -> dict[str, object]:
    """Run one phlo command with --json and return the envelope's data."""
    try:
        result = run(
            command(str(config.operator_bin), *args, "--json"),
            cwd=config.project_dir,
            env=environment,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        raise CandidateError(
            f"phlo {' '.join(args[:2])} failed (exit {exc.returncode}): "
            f"{exc.stdout!r} {exc.stderr!r}"
        ) from exc
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CandidateError(
            f"phlo {' '.join(args[:2])} returned no JSON envelope: "
            f"{result.stdout!r} {result.stderr!r}"
        ) from exc
    if not isinstance(payload, dict) or payload.get("status") != "success":
        raise CandidateError(f"phlo {' '.join(args[:2])} did not succeed: {payload!r}")
    return dict(payload.get("data") or {})


def create_lakehouse_backup(config: RunConfig) -> dict[str, object]:
    """Back up the whole candidate lakehouse with the shipped CLI."""
    data = run_phlo_json(
        config,
        "backup",
        "create",
        "--reason",
        "release-qualification",
        environment=operator_identity_environment(authorized=True),
    )
    if not isinstance(data.get("backup_id"), str) or not data["backup_id"]:
        raise CandidateError(f"backup create returned no backup id: {data!r}")
    return data


def verify_lakehouse_backup(config: RunConfig, backup_id: str) -> dict[str, object]:
    """Independently verify the backup's manifest and digests (read-only)."""
    data = run_phlo_json(
        config,
        "backup",
        "verify",
        backup_id,
        environment=operator_identity_environment(authorized=True),
    )
    if data.get("ok") is not True:
        raise CandidateError(f"backup verification rejected the backup: {data!r}")
    return data


def wipe_and_restore(config: RunConfig, backup_id: str) -> dict[str, object]:
    """Destroy every volume and the generated secrets, then restore in place.

    The final row queries after this step only pass if the restore brought
    back the catalogue, the lakehouse's objects and the credentials together.
    """
    # Wait for exactly the services that were running. One-shot setup services
    # such as minio-setup exit when done, and `up --wait` fails on any targeted
    # container that has exited, even with status 0.
    running = run(
        compose_command(config, "--profile", "*", "ps", "--services", "--status", "running"),
        cwd=config.project_dir,
        capture_output=True,
    ).stdout.split()
    if not running:
        raise CandidateError("no services were running before the wipe")
    run(
        compose_command(config, "--profile", "*", "down", "--volumes", "--timeout", "30"),
        cwd=config.project_dir,
        capture_output=True,
    )
    # Lose the secrets with the data: the restore must bring back whichever
    # form the project keeps (encrypted for a fresh project).
    encrypted = config.project_dir / ".phlo" / ENCRYPTED_SECRETS_FILE
    was_encrypted = encrypted.is_file()
    shutil.rmtree(config.project_dir / ".phlo" / "secrets")
    encrypted.unlink(missing_ok=True)
    data = run_phlo_json(
        config,
        "restore",
        backup_id,
        "--confirm",
        backup_id,
        environment=operator_identity_environment(authorized=True),
    )
    restored_secrets = (
        encrypted if was_encrypted else config.project_dir / ".phlo" / "secrets" / ".env"
    )
    if not restored_secrets.is_file():
        raise CandidateError("restore did not bring back the generated secrets")
    try:
        run(
            compose_command(
                config, "--profile", "*", "up", "--detach", "--no-build", "--wait", *sorted(running)
            ),
            cwd=config.project_dir,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        emit_runtime_diagnostics(config)
        # Compose's own progress output names the container that failed and
        # carries no environment values, so it is safe to surface.
        detail = (exc.stderr or "").strip()[-2000:]
        raise CandidateError(f"the restored stack did not become ready:\n{detail}") from exc
    return {"backup_id": backup_id, "restored": data, "services": sorted(running)}


def verify_support_boundary(config: RunConfig) -> dict[str, object]:
    """Run the trusted validator with the inspected commit tree as data only."""
    bom = config.bom
    assert bom is not None and config.staging_dir is not None
    release_ref = str(bom["release_commit"])
    tree_dir = config.staging_dir.parent / f"release-tree-{str(bom['release_commit'])[:12]}"
    archive_path = tree_dir.with_suffix(".tar")
    if not tree_dir.exists():
        run(
            command("git", "archive", "--format=tar", "-o", str(archive_path), release_ref),
            cwd=config.repo_root,
        )
        tree_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive_path) as archive:
            archive.extractall(tree_dir, filter="data")
    manifest_path = tree_dir / bom_module.SUPPORT_MANIFEST_PATH
    expected = bom_artifacts(bom, bom_module.KIND_SUPPORT_MANIFEST)
    if len(expected) != 1 or bom_module.file_sha256(manifest_path) != expected[0]["digest"]:
        raise CandidateError("support manifest bytes do not match the BOM")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors = validate_support_manifest.validate_manifest(manifest, repo_root=tree_dir)
    if errors:
        raise CandidateError(f"support boundary validation failed: {errors!r}")
    return {
        "validator": "scripts/validate_support_manifest.py",
        "release_ref": release_ref,
        "exit_code": 0,
    }


class EvidenceRecorder:
    """Record one structured result per journey step into the evidence bundle."""

    def __init__(self, bundle: dict[str, object]) -> None:
        self.bundle = bundle

    def step(
        self,
        demonstration_id: str,
        title: str,
        action,
    ) -> None:
        """Run one journey step, recording its structured result or failure."""
        started = release_evidence.utc_now()
        try:
            result, artifacts = action()
        except Exception as exc:
            release_evidence.record_demonstration(
                self.bundle,
                demonstration_id=demonstration_id,
                title=title,
                status=release_evidence.STATUS_FAILED,
                result={},
                error=f"{type(exc).__name__}: {exc}",
                started_utc=started,
            )
            raise
        release_evidence.record_demonstration(
            self.bundle,
            demonstration_id=demonstration_id,
            title=title,
            status=release_evidence.STATUS_PASSED,
            result=result,
            artifacts=artifacts,
            started_utc=started,
        )


_StepOutput = tuple[dict[str, object], list[dict[str, object]]]

#: Each Observatory journey starts its own stack and takes several minutes, so
#: the release build runs them on separate runners beside the core journey and
#: merges the evidence. Every part first verifies the candidate BOM.
PART_STEPS: dict[str, frozenset[str]] = {
    "observatory-fresh": frozenset({"candidate_bom_verification", "observatory_fresh_install"}),
    "observatory-upgrade": frozenset(
        {"candidate_bom_verification", "observatory_retained_upgrade"}
    ),
    "lakehouse-upgrade": frozenset({"candidate_bom_verification", "lakehouse_upgrade_rollback"}),
    "lakehouse-upgrade-skip": frozenset(
        {"candidate_bom_verification", "lakehouse_upgrade_skip_release"}
    ),
}
PARTS = ("all", "core", *PART_STEPS)


def in_part(demonstration_id: str, part: str) -> bool:
    """True when this golden-path part runs the demonstration."""
    if part == "all":
        return True
    if part == "core":
        observatory = set().union(*PART_STEPS.values()) - {"candidate_bom_verification"}
        return demonstration_id not in observatory
    return demonstration_id in PART_STEPS[part]


class _CandidateJourney:
    """The ordered candidate demonstrations and the state they hand to each other."""

    def __init__(
        self,
        config: RunConfig,
        bundle: dict[str, object],
        bom_path: Path,
        previous_bom: Path | None = None,
        observatory_artifacts: Path | None = None,
        part: str = "all",
        upgrade_scope: str = "full",
        qualification: str = "auto",
        skip_release_bom: Path | None = None,
    ) -> None:
        self.config = config
        self.skip_release_bom = skip_release_bom
        self.part = part
        self.requested_qualification = qualification
        self.upgrade_scope = upgrade_scope
        self.bundle = bundle
        self.bom_path = bom_path
        self.previous_bom = previous_bom
        self.observatory_artifacts = (
            observatory_artifacts or config.project_dir.parent / "observatory-evidence"
        )
        self.stack_started = False
        self.promoted_wap_run: WapRun | None = None
        self.backup_id: str | None = None

    def qualification(self) -> str:
        """The candidate's required qualification, or production when asked for.

        Production scope runs every demonstration, so it may qualify an alpha
        candidate more strictly than its manifest requires, never less.
        """
        required = bom_module.qualification_profile(bom_module.load_bom(self.bom_path))
        return "production" if self.requested_qualification == "production" else required

    def observatory_fresh(self) -> _StepOutput:
        from release_observatory_acceptance import run_fresh

        return run_fresh(self.config, artifacts=self.observatory_artifacts)

    def observatory_upgrade(self) -> _StepOutput:
        from release_observatory_acceptance import run_upgrade

        return run_upgrade(
            self.config,
            previous_bom=self.previous_bom,
            artifacts=self.observatory_artifacts,
            upgrade_scope=self.upgrade_scope,
        )

    def lakehouse_upgrade(self) -> _StepOutput:
        from release_upgrade_acceptance import run_lakehouse_upgrade

        return run_lakehouse_upgrade(self.config, previous_bom=self.previous_bom)

    def lakehouse_upgrade_skip(self) -> _StepOutput:
        """Upgrade from the release before the previous one (N-2), as the skip policy promises."""
        from release_upgrade_acceptance import run_lakehouse_upgrade

        if self.skip_release_bom is None:
            raise CandidateError(
                "the skip-release upgrade needs the BOM of the release before the previous one"
            )
        return run_lakehouse_upgrade(self.config, previous_bom=self.skip_release_bom)

    def bind_candidate(self) -> _StepOutput:
        bom = bom_module.load_bom(self.bom_path)
        self.bundle["candidate"] = {
            "release_commit": bom["release_commit"],
            "canonical_candidate_digest": bom["canonical_candidate_digest"],
            "artifact_count": len(bom["artifacts"]),
        }
        self.bundle["qualification"] = self.qualification()
        self.bundle["checksum"] = {
            "algorithm": "sha256",
            "value": release_evidence.bundle_checksum(self.bundle),
        }
        self.config.__dict__.update(bom=bom)
        return verify_candidate_bom(self.config)

    def scaffold_project(self) -> _StepOutput:
        config = self.config
        create_project(config)
        write_transform_fixture(config)
        write_quality_gate_fixture(config)
        align_project_name(config)
        install_project_dependencies_from_bom(config)
        configure_non_dev_compose(config)
        write_report_policy_fixture(config)
        write_operations_policy(config)
        enable_api_audit(config)
        return {}, []

    def start_stack(self) -> _StepOutput:
        pinned, pinned_artifacts = pin_candidate_images(self.config)
        start_stack_candidate(self.config)
        self.stack_started = True
        return pinned, pinned_artifacts

    def materialize(self) -> _StepOutput:
        materialize_partition(self.config)
        return {"partition": self.config.partition, "asset": "dlt_events"}, []

    def storage(self) -> _StepOutput:
        verify_minio_storage(self.config)
        return {"probe": "minio-ready-and-owned-write"}, []

    def transform(self) -> _StepOutput:
        materialize_transform(self.config)
        return {"partition": self.config.partition, "asset": "events_mart"}, []

    def wap_config(self) -> _StepOutput:
        configure_wap(self.config)
        return {"wap": "enabled", "job": "__ASSET_JOB"}, []

    def promote_wap(self) -> _StepOutput:
        wap_run = materialize_wap(self.config)
        wait_for_wap_promotion(self.config, wap_run)
        self.promoted_wap_run = wap_run
        return {
            "logical_run_id": wap_run.logical_run_id,
            "dagster_run_id": wap_run.dagster_run_id,
            "promoted": True,
        }, []

    def reject_wap(self) -> _StepOutput:
        directive = self.config.project_dir / ".phlo" / "quality_gate.json"
        directive.parent.mkdir(parents=True, exist_ok=True)
        directive.write_text('{"reject_next_run": true}\n', encoding="utf-8")
        try:
            wap_run = materialize_wap(self.config)
            configure_report_token(self.config, wap_run, self.config.rejection_report_token)
            verify_rejected_wap_report(self.config, wap_run)
        finally:
            directive.unlink(missing_ok=True)
        return {
            "logical_run_id": wap_run.logical_run_id,
            "dagster_run_id": wap_run.dagster_run_id,
            "merge_outcome": "rejected_quality",
            "promoted": False,
        }, []

    def prove_run_report(self) -> _StepOutput:
        wap_run = self.promoted_wap_run
        assert isinstance(wap_run, WapRun)
        configure_report_token(self.config, wap_run, self.config.report_token)
        verify_run_report(self.config, wap_run)
        verify_promoted_run_evidence_complete(self.config, wap_run)
        return {
            "logical_run_id": wap_run.logical_run_id,
            "scope_mismatch_denied": True,
            "evidence_completeness": "complete",
        }, []

    def prove_api_access_matrix(self) -> _StepOutput:
        wap_run = self.promoted_wap_run
        assert isinstance(wap_run, WapRun)
        return verify_api_access_matrix(self.config, wap_run), []

    def create_backup(self) -> _StepOutput:
        payload = create_lakehouse_backup(self.config)
        self.backup_id = str(payload["backup_id"])
        return payload, []

    def created_backup_id(self) -> str:
        if not self.backup_id:
            raise CandidateError("no backup was created by an earlier demonstration")
        return self.backup_id

    def secrets_from_openbao(self) -> _StepOutput:
        from release_integrations_acceptance import secrets_from_openbao

        return secrets_from_openbao(self.config), []

    def deliver_alerts(self) -> _StepOutput:
        from release_integrations_acceptance import alert_delivery

        return alert_delivery(self.config), []

    def final_rows(self) -> _StepOutput:
        return {
            "raw_events": _verify_rows_result(self.config, "raw.events"),
            "events_mart": _verify_rows_result(self.config, "raw_marts.events_mart"),
        }, []

    def steps(self) -> list[tuple[str, str, Callable[[], _StepOutput]]]:
        """Return every demonstration in the order the evidence bundle records it."""
        config = self.config
        steps = [
            ("candidate_bom_verification", "Candidate BOM verification", self.bind_candidate),
            (
                "operator_installation",
                "Exact BOM artifact installation",
                lambda: install_operator_from_bom(config),
            ),
            (
                "observatory_fresh_install",
                "Fresh installed Observatory journey",
                self.observatory_fresh,
            ),
            (
                "observatory_retained_upgrade",
                "Retained-volume Observatory upgrade journey",
                self.observatory_upgrade,
            ),
            (
                "lakehouse_upgrade_rollback",
                "In-place upgrade from the previous release and rollback",
                self.lakehouse_upgrade,
            ),
            (
                "lakehouse_upgrade_skip_release",
                "In-place upgrade from the release before the previous one (N-2) and rollback",
                self.lakehouse_upgrade_skip,
            ),
            (
                "project_scaffold",
                "Project scaffold from installed artifacts",
                self.scaffold_project,
            ),
            ("stack_start", "Exact image digest stack start without build", self.start_stack),
            (
                "production_preflight",
                "Production readiness preflight",
                lambda: (production_preflight(config), []),
            ),
            (
                "negative_security",
                "Negative security enforcement",
                lambda: (negative_security(config), []),
            ),
            ("ingestion_materialization", "Ingestion materialization", self.materialize),
            ("storage_probe", "Object storage readiness and owned write", self.storage),
            (
                "row_query_initial",
                "Initial row query",
                lambda: (_verify_rows_result(config, "raw.events"), []),
            ),
            (
                "transformation_materialization",
                "Transformation materialization",
                self.transform,
            ),
            (
                "row_query_transform",
                "Transformed row query",
                lambda: (_verify_rows_result(config, "raw_marts.events_mart"), []),
            ),
            ("wap_configuration", "WAP configuration", self.wap_config),
            ("wap_promotion", "WAP materialization and promotion", self.promote_wap),
            ("wap_rejection", "WAP quality rejection", self.reject_wap),
            ("run_report", "Run report and scoped denial", self.prove_run_report),
            (
                "api_access_matrix",
                "API access matrix (401, 403 with audit, 503)",
                self.prove_api_access_matrix,
            ),
            (
                "alert_delivery",
                "Alert delivery from one alerts: setting",
                self.deliver_alerts,
            ),
            (
                "plan_first_maintenance",
                "Plan-first table maintenance",
                lambda: (run_plan_first_maintenance(config), []),
            ),
            ("backup_creation", "Whole-lakehouse backup creation", self.create_backup),
            (
                "backup_verification",
                "Independent backup verification",
                lambda: (verify_lakehouse_backup(config, self.created_backup_id()), []),
            ),
            (
                "restore_in_place",
                "Wipe and in-place restore",
                lambda: (wipe_and_restore(config, self.created_backup_id()), []),
            ),
            ("row_query_final", "Final row query", self.final_rows),
            (
                "openbao_secret_provider",
                "Stack secrets from OpenBao (phlo secrets use openbao)",
                self.secrets_from_openbao,
            ),
            (
                "support_boundary_consistency",
                "Support-boundary consistency",
                lambda: (verify_support_boundary(config), []),
            ),
        ]
        required = dict(release_evidence.required_demonstrations(self.qualification()))
        return [step for step in steps if step[0] in required and in_part(step[0], self.part)]


def _candidate_bundle() -> dict[str, object]:
    return release_evidence.new_bundle(
        release_commit="pending",
        canonical_candidate_digest="pending",
        artifact_count=0,
        environment={
            "runner": "scripts/release_golden_path.py --candidate-bom",
            "host": platform_module.node(),
            "platform": f"{platform_module.system()} {platform_module.machine()}",
            "python": sys.version.split()[0],
            "promoting": False,
        },
    )


def main_candidate(args: argparse.Namespace) -> int:
    """Run the artifact-bound candidate journey and emit its evidence bundle."""
    repo_root = args.repo_root.resolve()
    bom_path = args.candidate_bom.resolve()
    evidence_path = args.evidence_output.resolve()
    staging_dir = bom_path.parent
    temporary_root = Path(tempfile.mkdtemp(prefix=".phlo-release-candidate-", dir=repo_root))
    project_dir = temporary_root / f"csv-batch-{os.getpid()}"
    project_dir.parent.mkdir(parents=True, exist_ok=True)
    config = RunConfig(
        repo_root=repo_root,
        project_dir=project_dir,
        wheelhouse=staging_dir / "distributions",
        operator_env=temporary_root / "operator-env",
        project_name=project_name(),
        partition=args.partition,
        staging_dir=staging_dir,
    )
    bundle = _candidate_bundle()
    recorder = EvidenceRecorder(bundle)
    journey = _CandidateJourney(
        config,
        bundle,
        bom_path,
        previous_bom=getattr(args, "previous_candidate_bom", None),
        observatory_artifacts=evidence_path.parent / f"{evidence_path.stem}-observatory",
        part=getattr(args, "part", "all"),
        upgrade_scope=getattr(args, "upgrade_scope", "full"),
        qualification=getattr(args, "qualification", "auto"),
        skip_release_bom=getattr(args, "skip_release_candidate_bom", None),
    )
    primary_error: Exception | None = None
    cleanup_errors: list[Exception] = []
    try:
        for demonstration_id, title, action in journey.steps():
            recorder.step(demonstration_id, title, action)
    except Exception as exc:
        primary_error = exc
    finally:
        release_evidence.finalize_bundle(bundle)
        try:
            release_evidence.write_bundle(bundle, evidence_path)
        except Exception as exc:
            print(f"release golden path could not write evidence: {exc}", file=sys.stderr)
        if not args.keep_project:
            cleanup_errors = cleanup(
                config,
                owned_paths={project_dir, config.operator_env},
                temporary_root=temporary_root,
            )
        else:
            print(f"kept project at {project_dir}")

    if primary_error:
        print(f"release candidate golden path failed: {primary_error}", file=sys.stderr)
        if journey.stack_started and config.compose_file.exists():
            emit_runtime_diagnostics(config)
    for error in cleanup_errors:
        print(f"release golden path cleanup failed: {error}", file=sys.stderr)
    if primary_error or cleanup_errors:
        return 1
    print(
        f"release candidate golden path passed: candidate "
        f"{bundle['candidate']['canonical_candidate_digest']}, "
        f"evidence at {evidence_path}"
    )
    return 0


def _verify_rows_result(config: RunConfig, table: str) -> dict[str, object]:
    verify_rows(config, table=table, expected_count=FIXTURE_ROW_COUNT)
    return {"table": table, "expected_count": FIXTURE_ROW_COUNT}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse release golden path CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--project-dir", type=Path)
    parser.add_argument("--keep-project", action="store_true")
    parser.add_argument("--partition", default=PARTITION)
    parser.add_argument(
        "--candidate-bom",
        type=Path,
        help=(
            "Run the artifact-bound candidate mode against one staged immutable "
            "candidate BOM (the staging directory next to it must hold distributions/)."
        ),
    )
    parser.add_argument(
        "--evidence-output",
        type=Path,
        help="Path for the canonical evidence bundle (required with --candidate-bom).",
    )
    parser.add_argument(
        "--previous-candidate-bom",
        type=Path,
        help="Exact previous artifact BOM for the required retained-volume Observatory journey.",
    )
    parser.add_argument(
        "--skip-release-candidate-bom",
        type=Path,
        help="Exact BOM of the release before the previous one, for the N-2 upgrade journey.",
    )
    parser.add_argument(
        "--part",
        choices=PARTS,
        default="all",
        help="Run one part of the candidate journey; merge the parts' evidence to validate it.",
    )
    parser.add_argument(
        "--upgrade-scope",
        choices=("full", "upgrade"),
        default="full",
        help=(
            "How much of the Observatory journey the retained-volume upgrade repeats. "
            "'upgrade' stops after the upgrade-only checks and is refused unless the "
            "candidate is a rehearsal; Release always runs 'full'."
        ),
    )
    parser.add_argument(
        "--qualification",
        choices=("auto", "production"),
        default="auto",
        help=(
            "'auto' runs what the candidate's support manifest requires (an alpha "
            "candidate skips the production readiness preflight). 'production' runs "
            "every demonstration, so the evidence can move the support manifest's "
            "release gates even before a release is production ready."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the full release golden path and return its exit code."""
    args = parse_args(argv)
    if args.candidate_bom or args.evidence_output:
        if not (args.candidate_bom and args.evidence_output):
            print(
                "candidate mode requires both --candidate-bom and --evidence-output",
                file=sys.stderr,
            )
            return 2
        return main_candidate(args)
    return main_source(args)


def main_source(args: argparse.Namespace) -> int:
    repo_root = args.repo_root.resolve()
    temporary_root: Path | None = None
    if args.project_dir:
        project_dir = args.project_dir.resolve()
        wheelhouse = project_dir.parent / "wheelhouse"
        operator_env = project_dir.parent / "operator-env"
        existing_paths = [path for path in (project_dir, wheelhouse, operator_env) if path.exists()]
        if existing_paths:
            print(
                "refusing to use existing project artifacts: "
                + ", ".join(str(path) for path in existing_paths),
                file=sys.stderr,
            )
            return 2
    else:
        temporary_root = Path(tempfile.mkdtemp(prefix=".phlo-release-golden-path-", dir=repo_root))
        project_dir = temporary_root / f"csv-batch-{os.getpid()}"
        wheelhouse = project_dir.parent / "wheelhouse"
        operator_env = project_dir.parent / "operator-env"
    owned_paths = {path for path in (project_dir, wheelhouse, operator_env) if not path.exists()}
    config = RunConfig(
        repo_root=repo_root,
        project_dir=project_dir,
        wheelhouse=wheelhouse,
        operator_env=operator_env,
        project_name=project_name(),
        partition=args.partition,
    )
    project_dir.parent.mkdir(parents=True, exist_ok=True)
    primary_error: Exception | None = None
    cleanup_errors: list[Exception] = []
    stack_started = False
    try:
        build_wheelhouse(config)
        install_operator(config)
        create_project(config)
        write_transform_fixture(config)
        align_project_name(config)
        install_project_dependencies(config)
        enable_api_audit(config)
        configure_non_dev_compose(config)
        write_report_policy_fixture(config)
        start_stack(config)
        stack_started = True
        materialize_partition(config)
        verify_minio_storage(config)
        verify_rows(config, expected_count=FIXTURE_ROW_COUNT)
        materialize_transform(config)
        verify_rows(config, table="raw_marts.events_mart", expected_count=FIXTURE_ROW_COUNT)
        configure_wap(config)
        promoted_wap_run = materialize_wap(config)
        wait_for_wap_promotion(config, promoted_wap_run)
        configure_report_token(config, promoted_wap_run, config.report_token)
        verify_run_report(config, promoted_wap_run)
        verify_promoted_run_evidence_complete(config, promoted_wap_run)
        verify_api_access_matrix(config, promoted_wap_run)
    except Exception as exc:
        primary_error = exc
    finally:
        if primary_error and stack_started:
            if "raw.events" in str(primary_error):
                emit_missing_raw_diagnostics(config)
            emit_runtime_diagnostics(config)
        if not args.keep_project:
            cleanup_errors = cleanup(
                config,
                owned_paths=owned_paths,
                temporary_root=temporary_root,
            )
        elif temporary_root:
            print(f"kept project at {project_dir}")

    if primary_error:
        print(f"release golden path failed: {primary_error}", file=sys.stderr)
    for error in cleanup_errors:
        print(f"release golden path cleanup failed: {error}", file=sys.stderr)
    if primary_error or cleanup_errors:
        return 1
    print("release golden path passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
