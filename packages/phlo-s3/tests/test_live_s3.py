"""Live test: a fresh project keeps its tables in an S3 bucket outside the stack.

Creates the project with ``phlo init --object-store``, points it at an S3
emulator (LocalStack) the way a user points it at an S3-compatible service,
starts the default stack and runs the template pipeline. The table must land
under the bucket's prefix and be readable through Trino, with no MinIO in the
stack.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from phlo_testing.live import LiveProject, live_project
from pyarrow import fs

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

# Current LocalStack releases need an account's auth token; 4.12 runs without one.
LOCALSTACK = (
    "localstack/localstack:4.12@sha256:"
    "0df3a97da57de03a588c05d9b8f390f15c7033fc7c4512f94619d344bc3cd317"
)
BUCKET = "acme-lake"


def _emulated_endpoint(config: dict[str, Any]) -> None:
    config["object_store"]["endpoint"] = "http://localstack:4566"
    config.setdefault("services", {})["localstack"] = {
        "type": "inline",
        "image": LOCALSTACK,
        "environment": {"SERVICES": "s3"},
        "ports": ["4566"],
    }


def _bucket_store(project: LiveProject) -> fs.S3FileSystem:
    return fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{project.host_port('localstack', 4566)}",
        scheme="http",
        access_key="test",
        secret_key="test",
        region="eu-west-2",
        allow_bucket_creation=True,
    )


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "s3",
        template="csv-batch",
        dev=True,
        init_options=["--object-store", f"s3://{BUCKET}/phlo", "--region", "eu-west-2"],
        configure=_emulated_endpoint,
    ) as project:
        project.phlo("secrets", "set", "S3_ACCESS_KEY_ID", "test")
        project.phlo("secrets", "set", "S3_SECRET_ACCESS_KEY", "test")
        project.start(ready_timeout=900)
        # phlo never creates the project's bucket; the user brings it.
        _bucket_store(project).create_dir(BUCKET)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def test_stack_runs_without_minio(project: LiveProject) -> None:
    running = {entry["service"] for entry in project.phlo_json("services", "status")}
    assert not {name for name in running if name.startswith("minio")}
    assert "s3" not in running
    assert {"trino", "nessie", "dagster", "phlo-api"} <= running


def test_ingested_table_is_readable_through_trino(project: LiveProject) -> None:
    result = project.phlo("trino", "--", "--execute", "select count(*) from iceberg.raw.events")
    assert result.stdout.strip().strip('"') == "2"


def test_table_files_are_stored_under_the_bucket_prefix(project: LiveProject) -> None:
    files = _bucket_store(project).get_file_info(fs.FileSelector(BUCKET, recursive=True))
    data_files = [info.path for info in files if info.path.endswith(".parquet")]
    assert any(
        path.startswith(f"{BUCKET}/phlo/warehouse/") and "events" in path for path in data_files
    ), [info.path for info in files][:20]
