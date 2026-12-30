"""A throwaway DuckLake in a temporary project for every test."""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pyarrow import fs

from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings

if TYPE_CHECKING:
    from collections.abc import Iterator

MINIO = "ghcr.io/phlohouse/phlo-minio:0.17.7"
KEY_ID = "phlotest"
SECRET = "phlotest-secret-key"
BUCKET = "lake"


def _wait_until_live(port: int) -> None:
    import urllib.request

    deadline = time.monotonic() + 60
    while True:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/minio/health/live", timeout=2):
                return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)  # reason: MinIO in Docker gives no event when it is ready


@pytest.fixture(scope="session")
def minio_port() -> Iterator[int]:
    docker = shutil.which("docker")
    assert docker, "this test starts MinIO in Docker"
    name = f"phlo-ducklake-s3-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        [
            docker,
            "run",
            "-d",
            "--name",
            name,
            "-p",
            "127.0.0.1::9000",
            "--tmpfs",
            "/bitnami/minio/data:uid=1001",
            "-e",
            f"MINIO_ROOT_USER={KEY_ID}",
            "-e",
            f"MINIO_ROOT_PASSWORD={SECRET}",
            MINIO,
        ],
        check=True,
        capture_output=True,
    )
    try:
        mapped = subprocess.run(
            [docker, "port", name, "9000/tcp"], check=True, capture_output=True, text=True
        ).stdout.splitlines()[0]
        port = int(mapped.rsplit(":", 1)[1])
        _wait_until_live(port)
        bucket_fs(port).create_dir(BUCKET)
        yield port
    finally:
        subprocess.run([docker, "rm", "-f", name], capture_output=True)


def bucket_fs(port: int) -> fs.S3FileSystem:
    return fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{port}",
        scheme="http",
        access_key=KEY_ID,
        secret_key=SECRET,
        region="us-east-1",
        allow_bucket_creation=True,
    )


@pytest.fixture
def open_buckets(minio_port: int) -> fs.S3FileSystem:
    """What is in MinIO, read past the lakehouse."""
    return bucket_fs(minio_port)


@pytest.fixture
def lake_settings(tmp_path: Path) -> DuckLakeSettings:
    settings = DuckLakeSettings(_project_root=tmp_path)
    settings._lake_root = tmp_path
    # Reuse one extension download across tests and runs.
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return settings


@pytest.fixture
def store(lake_settings: DuckLakeSettings) -> DuckLakeResource:
    return DuckLakeResource(lake_settings)
