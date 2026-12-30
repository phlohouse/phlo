"""Live test: the default pipeline runs with SeaweedFS in place of MinIO.

Creates a fresh project, swaps the object store in ``phlo.yaml`` the way a
user would, starts the whole default stack and runs the template pipeline.
The table must land in SeaweedFS, be readable through Trino, survive the
store being killed and restarted, and SeaweedFS must refuse unsigned requests.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any

import botocore.session
import pytest
import requests
from botocore.config import Config
from phlo_testing.live import LiveProject, live_project
from pyarrow import fs

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]


def _swap_object_store(config: dict[str, Any]) -> None:
    services = config.setdefault("services", {})
    services["enabled"] = ["seaweedfs"]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "seaweedfs", template="csv-batch", dev=True, configure=_swap_object_store
    ) as project:
        project.start(ready_timeout=900)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def _store(project: LiveProject) -> fs.S3FileSystem:
    return fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{project.host_port('seaweedfs', 8333)}",
        scheme="http",
        access_key=project.setting("SEAWEEDFS_ACCESS_KEY", "phloadmin"),
        secret_key=project.secret("SEAWEEDFS_SECRET_KEY"),
        region="us-east-1",
    )


def _count(project: LiveProject) -> str:
    result = project.phlo("trino", "--", "--execute", "select count(*) from iceberg.raw.events")
    return result.stdout.strip().strip('"')


def test_stack_runs_without_minio(project: LiveProject) -> None:
    running = {entry["service"] for entry in project.phlo_json("services", "status")}
    assert "seaweedfs" in running
    assert not {name for name in running if name.startswith("minio")}
    assert {"trino", "nessie", "dagster", "phlo-api"} <= running


def test_ingested_table_is_readable_through_trino(project: LiveProject) -> None:
    assert _count(project) == "2"


def test_table_files_are_stored_in_seaweedfs(project: LiveProject) -> None:
    files = _store(project).get_file_info(fs.FileSelector("lake", recursive=True))
    data_files = [info.path for info in files if info.path.endswith(".parquet")]
    assert any("events" in path for path in data_files), [info.path for info in files][:20]


def test_starting_the_store_sets_the_unfinished_upload_rule(project: LiveProject) -> None:
    """The post_start hook gave the bucket the rule that clears a killed writer's parts."""
    client = botocore.session.get_session().create_client(
        "s3",
        endpoint_url=f"http://127.0.0.1:{project.host_port('seaweedfs', 8333)}",
        aws_access_key_id=project.setting("SEAWEEDFS_ACCESS_KEY", "phloadmin"),
        aws_secret_access_key=project.secret("SEAWEEDFS_SECRET_KEY"),
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )
    (rule,) = client.get_bucket_lifecycle_configuration(Bucket="lake")["Rules"]
    assert rule["Status"] == "Enabled"
    assert rule["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}


def test_unsigned_requests_are_refused(project: LiveProject) -> None:
    port = project.host_port("seaweedfs", 8333)
    response = requests.get(f"http://127.0.0.1:{port}/lake?list-type=2", timeout=10)
    assert response.status_code == 403


def test_tables_survive_the_store_being_killed(project: LiveProject) -> None:
    container = subprocess.run(
        ["docker", "compose", "-p", project.name, "ps", "-q", "seaweedfs"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    subprocess.run(["docker", "kill", container], check=True, capture_output=True)
    subprocess.run(["docker", "start", container], check=True, capture_output=True)
    project.phlo("services", "start", "--service", "seaweedfs", timeout=300)
    assert _count(project) == "2"
    project.phlo("run", "--select", "*", timeout=900)
    assert _count(project) == "2"
