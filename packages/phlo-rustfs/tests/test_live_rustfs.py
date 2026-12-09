"""Live test: the default pipeline runs with RustFS in place of MinIO.

Creates a fresh project, swaps the object store in ``phlo.yaml`` the way a
user would, starts the whole default stack and runs the template pipeline.
The table must land in RustFS and be readable through Trino, with no MinIO
container anywhere in the stack.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from phlo_testing.live import LiveProject, live_project
from pyarrow import fs

pytestmark = [pytest.mark.integration, pytest.mark.live]


def _swap_object_store(config: dict[str, Any]) -> None:
    services = config.setdefault("services", {})
    services["enabled"] = ["rustfs"]
    services["disabled"] = ["minio"]


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project(
        "rustfs", template="csv-batch", dev=True, configure=_swap_object_store
    ) as project:
        project.start(ready_timeout=900)
        project.phlo("materialize", "--select", "*", timeout=900)
        yield project


def test_stack_runs_without_minio(project: LiveProject) -> None:
    running = {entry["service"] for entry in project.phlo_json("services", "status")}
    assert "rustfs" in running
    assert not {name for name in running if name.startswith("minio")}
    assert {"trino", "nessie", "dagster", "phlo-api"} <= running


def test_ingested_table_is_readable_through_trino(project: LiveProject) -> None:
    result = project.phlo("trino", "--", "--execute", "select count(*) from iceberg.raw.events")
    assert result.stdout.strip().strip('"') == "2"


def test_table_files_are_stored_in_rustfs(project: LiveProject) -> None:
    store = fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{project.host_port('rustfs', 9000)}",
        scheme="http",
        access_key=project.setting("RUSTFS_ACCESS_KEY", "rustfsadmin"),
        secret_key=project.secret("RUSTFS_SECRET_KEY"),
        region="us-east-1",
    )
    files = store.get_file_info(fs.FileSelector("lake", recursive=True))
    data_files = [info.path for info in files if info.path.endswith(".parquet")]
    assert any("events" in path for path in data_files), [info.path for info in files][:20]
