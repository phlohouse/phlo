#!/usr/bin/env python3
"""Run an isolated phlo backup, total-loss and restore drill.

The drill builds a small phlo-shaped project (Postgres, MinIO and Nessie with
generated credentials and a project state directory), writes an Iceberg table,
run evidence and an object, backs it up with ``phlo.backup``, destroys the
volumes, secrets and state, starts an empty stack with new credentials,
restores in place and verifies everything came back.

This is a continuity exercise, not an atomic production cutover. It records
observed backup and restore duration but deliberately makes no RTO or RPO claim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

POSTGRES_IMAGE = "postgres:18-alpine"
MINIO_IMAGE = "ghcr.io/phlohouse/phlo-minio:0.17.7"
NESSIE_IMAGE = "ghcr.io/projectnessie/nessie:0.108.3"
MC_IMAGE = MINIO_IMAGE
HELPER_IMAGE = "python@sha256:2f17fc044b579bab302c2e8054d3a686e2cb9a83de48e70534b94cd8ebbe06a9"
#: The Python in that image, for which its libraries are installed.
HELPER_PYTHON = "3.12"
OWNER_MARKER = ".phlo-recovery-drill-owner.json"


class RecoveryDrillError(RuntimeError):
    """The drill could not demonstrate the requested recovery property."""


@dataclass(frozen=True)
class Stack:
    """An isolated, phlo-shaped project: its own Compose project and directory."""

    project: str
    directory: Path

    @property
    def phlo_dir(self) -> Path:
        """Return the project's .phlo directory."""
        return self.directory / ".phlo"

    @property
    def compose_file(self) -> Path:
        """Return the path of the project's generated docker-compose.yml."""
        return self.phlo_dir / "docker-compose.yml"

    @property
    def secrets_file(self) -> Path:
        """Return the project's generated secrets env file."""
        return self.phlo_dir / "secrets" / ".env"


def run(
    command: list[str],
    *,
    input: bytes | None = None,
    timeout: int = 180,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a command; timeouts, spawn failures, and nonzero exits raise RecoveryDrillError."""
    try:
        completed = subprocess.run(
            command,
            input=input,
            capture_output=True,
            timeout=timeout,
            env={**os.environ, **env} if env else None,
        )
    except subprocess.TimeoutExpired as exc:
        raise RecoveryDrillError(
            f"command timed out after {timeout}s: {' '.join(command)}"
        ) from exc
    except OSError as exc:
        raise RecoveryDrillError(f"command could not start: {' '.join(command)}: {exc}") from exc
    if completed.returncode:
        detail = (
            completed.stderr.decode(errors="replace").strip()
            or completed.stdout.decode(errors="replace").strip()
        )
        raise RecoveryDrillError(
            f"command failed ({completed.returncode}): {' '.join(command)}\n{detail}"
        )
    return completed


def compose_yaml(stack: Stack) -> str:
    """Render the compose file defining Postgres, MinIO, and Nessie on a shared network.

    Credentials come from the project's secrets env file, as in a generated
    phlo project, so a restore must bring the matching secrets back with the data.
    """
    return f"""name: {stack.project}
services:
  postgres:
    image: {POSTGRES_IMAGE}
    environment:
      POSTGRES_USER: phlo
      POSTGRES_PASSWORD: ${{POSTGRES_PASSWORD:?}}
      POSTGRES_DB: phlo
    ports: [\"127.0.0.1::5432\"]
    volumes: [postgres-data:/var/lib/postgresql]
    healthcheck:
      test: [\"CMD-SHELL\", \"pg_isready -h 127.0.0.1 -U phlo\"]
      interval: 2s
      timeout: 2s
      retries: 30
  minio:
    image: {MINIO_IMAGE}
    command: [\"server\", \"/bitnami/minio/data\"]
    environment:
      MINIO_ROOT_USER: minio
      MINIO_ROOT_PASSWORD: ${{MINIO_ROOT_PASSWORD:?}}
    ports: [\"127.0.0.1::9000\"]
    volumes: [minio-data:/bitnami/minio/data]
  nessie:
    image: {NESSIE_IMAGE}
    environment:
      NESSIE_VERSION_STORE_TYPE: JDBC
      QUARKUS_DATASOURCE_JDBC_URL: jdbc:postgresql://postgres:5432/phlo?currentSchema=public
      QUARKUS_DATASOURCE_USERNAME: phlo
      QUARKUS_DATASOURCE_PASSWORD: ${{POSTGRES_PASSWORD:?}}
      nessie.catalog.default-warehouse: warehouse
      nessie.catalog.warehouses.warehouse.location: s3://lake/warehouse
      nessie.catalog.service.s3.default-options.endpoint: http://minio:9000/
      nessie.catalog.service.s3.default-options.path-style-access: \"true\"
      nessie.catalog.service.s3.default-options.region: us-east-1
      nessie.catalog.service.s3.default-options.access-key: urn:nessie-secret:quarkus:nessie.catalog.secrets.access-key
      nessie.catalog.secrets.access-key.name: minio
      nessie.catalog.secrets.access-key.secret: ${{MINIO_ROOT_PASSWORD:?}}
    depends_on:
      postgres:
        condition: service_healthy
      minio:
        condition: service_started
    ports: [\"127.0.0.1::19120\"]
    volumes: [\"../state:/state\"]
volumes:
  postgres-data: {{}}
  minio-data: {{}}
"""


def write_project(stack: Stack, token: str) -> None:
    """Write the drill project's phlo.yaml, compose file, env layers and fresh secrets."""
    (stack.directory / "phlo.yaml").write_text(f"name: {stack.project}\n", encoding="utf-8")
    (stack.directory / "state").mkdir(exist_ok=True)
    (stack.phlo_dir / "overrides").mkdir(parents=True, exist_ok=True)
    (stack.phlo_dir / "overrides" / ".env").write_text(f"DRILL_TOKEN={token}\n", encoding="utf-8")
    stack.compose_file.write_text(compose_yaml(stack), encoding="utf-8")
    write_secrets(stack)


def write_secrets(stack: Stack) -> dict[str, str]:
    """Generate new credentials into .phlo/secrets/.env, as `phlo services init` does."""
    values = {
        "POSTGRES_PASSWORD": "pg_" + uuid4().hex,
        "MINIO_ROOT_PASSWORD": "minio_" + uuid4().hex,
    }
    stack.secrets_file.parent.mkdir(parents=True, exist_ok=True)
    stack.secrets_file.write_text(
        "".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8"
    )
    stack.secrets_file.chmod(0o600)
    return values


def secrets(stack: Stack) -> dict[str, str]:
    """Read the project's current credentials."""
    values = {}
    for line in stack.secrets_file.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        values[key] = value
    return values


def compose(
    stack: Stack, *args: str, input: bytes | None = None, timeout: int = 180
) -> subprocess.CompletedProcess[bytes]:
    """Run a docker compose subcommand against this stack's project and compose file."""
    return run(
        [
            "docker",
            "compose",
            "-p",
            stack.project,
            "-f",
            str(stack.compose_file),
            "--env-file",
            str(stack.phlo_dir / "overrides" / ".env"),
            "--env-file",
            str(stack.secrets_file),
            *args,
        ],
        input=input,
        timeout=timeout,
    )


def published_port(stack: Stack, service: str, container_port: int) -> int:
    """Resolve the loopback host port Docker published for a service's container port."""
    output = (
        compose(stack, "port", service, str(container_port), timeout=30).stdout.decode().strip()
    )
    try:
        host, port = output.rsplit(":", 1)
        if host not in {"127.0.0.1", "[::1]"}:
            raise ValueError("published address is not loopback")
        return int(port)
    except ValueError as exc:
        raise RecoveryDrillError(
            f"could not discover loopback port for {stack.project}/{service}"
        ) from exc


def wait_for(url: str, *, name: str, timeout: int = 120) -> None:
    """Poll a URL until it responds with a status below 400 or raise RecoveryDrillError."""
    deadline = time.monotonic() + timeout
    last_error = "not attempted"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status < 400:
                    return
        except Exception as exc:  # the endpoint is expected to be unavailable while starting
            last_error = str(exc)
        time.sleep(2)
    raise RecoveryDrillError(f"{name} did not become healthy within {timeout}s: {last_error}")


def wait_for_postgres(stack: Stack, *, timeout: int = 120) -> None:
    """Poll pg_isready until Postgres accepts connections or the timeout expires."""
    deadline = time.monotonic() + timeout
    last_error = "not attempted"
    while time.monotonic() < deadline:
        try:
            compose(stack, "exec", "-T", "postgres", "pg_isready", "-U", "phlo", timeout=10)
            return
        except RecoveryDrillError as exc:
            last_error = str(exc)
            time.sleep(2)
    raise RecoveryDrillError(
        f"{stack.project} Postgres did not become healthy within {timeout}s: {last_error}"
    )


def start(stack: Stack, *, with_nessie: bool) -> None:
    """Start the requested services and block until each is healthy."""
    services = ["postgres", "minio"] + (["nessie"] if with_nessie else [])
    compose(stack, "up", "-d", *services, timeout=300)
    wait_for_postgres(stack)
    wait_for(
        f"http://127.0.0.1:{published_port(stack, 'minio', 9000)}/minio/health/ready",
        name=f"{stack.project} MinIO",
    )
    if with_nessie:
        wait_for(
            f"http://127.0.0.1:{published_port(stack, 'nessie', 19120)}/api/v1/config",
            name=f"{stack.project} Nessie",
            timeout=180,
        )


def mc(
    stack: Stack, command: str, *, mounts: list[tuple[Path, str]] = (), timeout: int = 180
) -> subprocess.CompletedProcess[bytes]:
    """Run an mc shell command in a container joined to the stack's compose network.

    The project's current MinIO password reaches the container through the
    environment, never the command line.
    """
    host_user = ["--user", f"{os.getuid()}:{os.getgid()}"] if os.name == "posix" else []
    args = [
        "docker",
        "run",
        "--rm",
        *host_user,
        "-e",
        "HOME=/tmp",
        "-e",
        "MINIO_PASSWORD",
        "--network",
        f"{stack.project}_default",
    ]
    for source, target in mounts:
        args.extend(["-v", f"{source.resolve()}:{target}"])
    alias = 'mc alias set lake http://minio:9000 minio "$MINIO_PASSWORD" >/dev/null && '
    args.extend(["--entrypoint", "/bin/sh", MC_IMAGE, "-c", alias + command])
    return run(args, timeout=timeout, env={"MINIO_PASSWORD": secrets(stack)["MINIO_ROOT_PASSWORD"]})


def prepare_bucket(stack: Stack, probe: Path, key: str) -> None:
    """Create the lakehouse bucket and copy the probe file into it under key."""
    mc(
        stack,
        f"mc mb --ignore-existing lake/lake >/dev/null && mc cp /probe/{probe.name} lake/lake/{key} >/dev/null",
        mounts=[(probe.parent, "/probe")],
    )


def object_checksum(stack: Stack, key: str) -> str:
    """Return the sha256 hex digest of the lakehouse object stored under key."""
    return mc(stack, f"mc cat lake/lake/{key} | sha256sum").stdout.decode().split()[0]


def helper_source() -> str:
    """Return the in-network helper script that creates or verifies an Iceberg fixture table."""
    return """import json, sys
import pyarrow as pa
from pyiceberg.catalog import load_catalog
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField, StringType

import os
request = json.load(open(sys.argv[1], encoding="utf-8"))
catalog = load_catalog("recovery_drill", type="rest", uri="http://nessie:19120/iceberg/main", warehouse="s3://lake/warehouse", **{"s3.endpoint": "http://minio:9000", "s3.access-key-id": "minio", "s3.secret-access-key": os.environ["MINIO_PASSWORD"], "s3.path-style-access": "true", "s3.region": "us-east-1"})
if request["action"] == "create":
    catalog.create_namespace(request["namespace"])
    table = catalog.create_table(request["table_name"], Schema(NestedField(1, "id", LongType(), required=True), NestedField(2, "value", StringType(), required=False)))
    table.append(pa.Table.from_arrays([pa.array([1, 2, 3], type=pa.int64()), pa.array(["alpha", "beta", "gamma"])], schema=pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("value", pa.string())])))
    snapshot = table.current_snapshot()
    if snapshot is None: raise RuntimeError("Iceberg fixture did not create a snapshot")
    print(json.dumps({"table_name": request["table_name"], "snapshot_id": str(snapshot.snapshot_id)}))
elif request["action"] == "verify":
    table = catalog.load_table(request["table_name"])
    snapshot = table.current_snapshot()
    print(json.dumps({"snapshot_id": None if snapshot is None else str(snapshot.snapshot_id), "row_count": table.scan().to_arrow().num_rows}))
else: raise RuntimeError("unsupported recovery helper action")
"""


def prepare_helper(directory: Path) -> None:
    """Write the helper script and the libraries it needs, at their locked versions, into directory.

    Both helper containers read them from there, so neither has to install anything.
    """
    requirements = directory / "requirements.txt"
    run(
        [
            "uv",
            "export",
            "--locked",
            "--package",
            "phlo-iceberg",
            "--no-dev",
            "--prune",
            "phlo",
            "--no-emit-workspace",
            "--no-editable",
            "--format",
            "requirements-txt",
            "--output-file",
            str(requirements),
        ]
    )
    machine = {"arm64": "aarch64", "AMD64": "x86_64"}.get(platform.machine(), platform.machine())
    run(
        [
            "uv",
            "pip",
            "install",
            "--require-hashes",
            "--only-binary",
            ":all:",
            "--python-version",
            HELPER_PYTHON,
            "--python-platform",
            f"{machine}-manylinux_2_28",
            "--target",
            str(directory / "libraries"),
            "--requirement",
            str(requirements),
        ],
        timeout=600,
    )
    (directory / "iceberg_helper.py").write_text(helper_source(), encoding="utf-8")


def helper(stack: Stack, directory: Path, request: dict[str, str]) -> dict[str, Any]:
    """Run the Iceberg helper container and return its final JSON output as a dict."""
    request_path = directory / "request.json"
    request_path.write_text(json.dumps(request, sort_keys=True), encoding="utf-8")
    result = run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            f"{stack.project}_default",
            "-e",
            "MINIO_PASSWORD",
            "-v",
            f"{directory.resolve()}:/work:ro",
            "-e",
            "PYTHONPATH=/work/libraries",
            HELPER_IMAGE,
            "python",
            "/work/iceberg_helper.py",
            "/work/request.json",
        ],
        timeout=600,
        env={"MINIO_PASSWORD": secrets(stack)["MINIO_ROOT_PASSWORD"]},
    )
    try:
        return json.loads(result.stdout.decode().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise RecoveryDrillError("in-network Iceberg helper did not return JSON evidence") from exc


def create_fixture(stack: Stack, token: str, helper_dir: Path) -> dict[str, Any]:
    """Create an Iceberg table and matching run evidence, returning fixture identifiers."""
    table_name = f"recovery_{token}.rows"
    result = helper(
        stack,
        helper_dir,
        {"action": "create", "namespace": f"recovery_{token}", "table_name": table_name},
    )
    snapshot_id = result.get("snapshot_id")
    if not isinstance(snapshot_id, str):
        raise RecoveryDrillError("in-network Iceberg helper returned no snapshot")
    from phlo.run_evidence import (
        EvidenceCompleteness,
        PipelineRun,
        PostgresRunEvidenceStore,
        RunCatalogChange,
        RunResource,
    )

    project_id = f"recovery-drill-{token}"
    store = PostgresRunEvidenceStore(postgres_dsn(stack))
    store.append_pipeline_run(
        PipelineRun(
            project_id=project_id,
            run_id="fixture",
            pipeline_name="recovery-drill",
            status="success",
            evidence_completeness=EvidenceCompleteness.COMPLETE,
        )
    )
    store.append_resource(
        RunResource(
            project_id=project_id,
            run_id="fixture",
            resource_id="rows",
            resource_kind="iceberg_table",
            role="output",
            table_name=table_name,
            catalog="iceberg",
            ref_name="main",
            record_count=3,
            snapshot_after=snapshot_id,
        )
    )
    store.append_catalog_change(
        RunCatalogChange(
            project_id=project_id,
            run_id="fixture",
            catalog_change_id="main",
            catalog_ref="main",
            content_key=table_name,
            operation="create_or_replace",
            snapshot_after=snapshot_id,
        )
    )
    return {
        "project_id": project_id,
        "table_name": table_name,
        "snapshot_id": snapshot_id,
    }


def verify_fixture(
    stack: Stack, fixture: dict[str, Any], expected_checksum: str, key: str, helper_dir: Path
) -> None:
    """Compare restored snapshot, rows, object checksum, and evidence against the fixture."""
    from phlo.run_evidence import PostgresRunEvidenceStore

    result = helper(
        stack, helper_dir, {"action": "verify", "table_name": str(fixture["table_name"])}
    )
    if result.get("snapshot_id") != fixture["snapshot_id"]:
        raise RecoveryDrillError("restored Iceberg snapshot does not match the backup fixture")
    if result.get("row_count") != 3:
        raise RecoveryDrillError("restored Iceberg table does not contain the expected three rows")
    if object_checksum(stack, key) != expected_checksum:
        raise RecoveryDrillError("restored object checksum does not match the backup fixture")
    store = PostgresRunEvidenceStore(postgres_dsn(stack))
    verify_evidence(store, fixture)


def verify_evidence(store: Any, fixture: dict[str, Any]) -> None:
    """Assert the stored pipeline run, resources, and catalogue changes match the fixture."""
    project_id, run_id, snapshot_id = fixture["project_id"], "fixture", fixture["snapshot_id"]
    run_evidence = store.get_run(project_id, run_id)
    if (
        run_evidence is None
        or run_evidence.get("status") != "success"
        or run_evidence.get("evidence_completeness") != "complete"
    ):
        raise RecoveryDrillError("restored PipelineRun evidence does not match the fixture")
    resources = store.list_resources(project_id, run_id)
    changes = store.list_catalog_changes(project_id, run_id)
    expected_resource = {
        "resource_id": "rows",
        "resource_kind": "iceberg_table",
        "role": "output",
        "table_name": fixture["table_name"],
        "catalog": "iceberg",
        "ref_name": "main",
        "record_count": 3,
        "snapshot_after": snapshot_id,
    }
    expected_change = {
        "catalog_change_id": "main",
        "content_key": fixture["table_name"],
        "catalog_ref": "main",
        "operation": "create_or_replace",
        "snapshot_after": snapshot_id,
    }
    if not any(
        all(item.get(key) == value for key, value in expected_resource.items())
        for item in resources
    ):
        raise RecoveryDrillError("restored RunResource evidence does not match the Iceberg fixture")
    if not any(
        all(item.get(key) == value for key, value in expected_change.items()) for item in changes
    ):
        raise RecoveryDrillError(
            "restored RunCatalogChange evidence does not match the Iceberg fixture"
        )


def postgres_dsn(stack: Stack) -> str:
    """Return a loopback DSN with the project's current Postgres password."""
    password = secrets(stack)["POSTGRES_PASSWORD"]
    return f"postgresql://phlo:{password}@127.0.0.1:{published_port(stack, 'postgres', 5432)}/phlo"


def wipe(stack: Stack, state_file: Path) -> None:
    """Lose everything: containers, volumes, secrets and project state."""
    compose(stack, "down", "--volumes", "--remove-orphans", timeout=180)
    shutil.rmtree(stack.secrets_file.parent)
    state_file.unlink()


def cleanup(stack: Stack) -> RecoveryDrillError | None:
    """Tear down a stack's containers and volumes, returning any failure instead of raising."""
    if not stack.compose_file.exists():
        return None
    try:
        compose(stack, "down", "--volumes", "--remove-orphans", timeout=180)
    except RecoveryDrillError as exc:
        return exc
    return None


def cleanup_all(stacks: tuple[Stack, ...]) -> RecoveryDrillError | None:
    """Tear down every stack, aggregating individual failures into one error."""
    failures = [f"{stack.project}: {error}" for stack in stacks if (error := cleanup(stack))]
    if failures:
        return RecoveryDrillError(
            "cleanup failed; owned diagnostics preserved: " + "; ".join(failures)
        )
    return None


def owned_directory(path: Path, token: str) -> None:
    """Create a new directory stamped with this run's owner marker."""
    path.mkdir(parents=True, exist_ok=False)
    (path / OWNER_MARKER).write_text(json.dumps({"token": token}), encoding="utf-8")


# Delete only when the marker proves this run created the directory; anything
# else (foreign data, a marker from another run) is left in place.
def remove_owned(path: Path, token: str) -> None:
    """Delete a directory only when its owner marker matches this run's token."""
    marker = path / OWNER_MARKER
    if marker.exists() and json.loads(marker.read_text(encoding="utf-8")).get("token") == token:
        shutil.rmtree(path)


def drill(root: Path, *, keep_artifacts: bool = False) -> dict[str, float]:
    """Back up a live stack with phlo, wipe it, restore it in place, and verify it."""
    from phlo.backup import create_backup, restore_backup

    token = uuid4().hex[:12]
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    run_dir = root / f"recovery-drill-{token}"
    stack = Stack(f"phlo-recovery-{token}", run_dir / "project")
    owned_directory(run_dir, token)
    try:
        owned_directory(stack.directory, token)
        write_project(stack, token)
        helper_dir = run_dir / "helper"
        helper_dir.mkdir()
        prepare_helper(helper_dir)
        probe = helper_dir / "probe.json"
        probe.write_text(
            json.dumps({"created_at": datetime.now(UTC).isoformat(), "token": token}),
            encoding="utf-8",
        )
        key = f"recovery-drill/{token}/probe.json"
        checksum = hashlib.sha256(probe.read_bytes()).hexdigest()
        state_file = stack.directory / "state" / "observatory-settings.json"
        state_file.write_text(json.dumps({"token": token}), encoding="utf-8")
        start(stack, with_nessie=True)
        prepare_bucket(stack, probe, key)
        fixture = create_fixture(stack, token, helper_dir)
        original_secrets = secrets(stack)

        backup_started = time.monotonic()
        backup = create_backup(stack.directory, reason="recovery-drill")
        backup_seconds = time.monotonic() - backup_started

        # Total loss, then a fresh, empty stack with newly generated credentials,
        # exactly what an operator has after re-running `phlo services init`.
        wipe(stack, state_file)
        write_secrets(stack)
        start(stack, with_nessie=True)

        restore_started = time.monotonic()
        restore_backup(stack.directory, backup.backup_id, confirm=backup.backup_id)
        wait_for(
            f"http://127.0.0.1:{published_port(stack, 'nessie', 19120)}/api/v1/config",
            name=f"{stack.project} Nessie",
            timeout=180,
        )
        if secrets(stack) != original_secrets:
            raise RecoveryDrillError("restore did not bring back the generated secrets")
        if not state_file.is_file() or json.loads(state_file.read_text())["token"] != token:
            raise RecoveryDrillError("restore did not bring back the project state files")
        verify_fixture(stack, fixture, checksum, key, helper_dir)
        return {
            "backup_seconds": round(backup_seconds, 3),
            "restore_seconds": round(time.monotonic() - restore_started, 3),
        }
    finally:
        cleanup_error = cleanup_all((stack,))
        if cleanup_error is not None:
            raise cleanup_error
        if not keep_artifacts:
            remove_owned(run_dir, token)


def main() -> int:
    """Parse CLI arguments, run the drill, and return the process exit code."""
    parser = argparse.ArgumentParser(
        description="Run an isolated phlo backup and recovery continuity drill."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("PHLO_TESTING_ROOT", Path.home() / "Developer/phlo-testing")),
        help="directory for a new owned disposable drill directory",
    )
    parser.add_argument(
        "--keep-artifacts",
        action="store_true",
        help="keep only this drill's owned files after cleanup for diagnosis",
    )
    args = parser.parse_args()
    try:
        result = drill(args.root, keep_artifacts=args.keep_artifacts)
    except Exception as exc:
        print(
            json.dumps(
                {"outcome": "failed", "continuity_drill": True, "error": str(exc)[-4000:]},
                sort_keys=True,
            ),
            file=sys.stderr,
        )
        return 1
    print(json.dumps({"outcome": "verified", "continuity_drill": True, **result}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
