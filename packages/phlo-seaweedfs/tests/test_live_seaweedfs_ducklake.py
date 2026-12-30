"""Live test: a DuckLake project keeps its data in SeaweedFS, with nothing else set.

Creates a fresh DuckLake project, enables ``seaweedfs`` in ``phlo.yaml`` and
runs the template pipeline in the stack. The Parquet files must land in the
``lake`` bucket and not on disk, and ``phlo duckdb`` on this machine must read
the table back through the published port.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from phlo_testing.live import LiveProject, live_project
from pyarrow import fs

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

pytestmark = [pytest.mark.integration, pytest.mark.live]


def _enable_seaweedfs(config: dict[str, Any]) -> None:
    config.setdefault("services", {})["enabled"] = ["seaweedfs"]


@pytest.fixture(scope="module")
def project(fill_events: Callable[[Path], int]) -> Iterator[LiveProject]:
    with live_project(
        "seaweedlake",
        template="csv-batch",
        stack="puddle",
        init_options=("--orchestrator", "dagster", "--transform", "dbt"),
        dev=True,
        configure=_enable_seaweedfs,
    ) as project:
        fill_events(project.directory)
        project.start("seaweedfs", "dagster", "dagster-daemon", ready_timeout=900)
        project.phlo("run", "--select", "*", timeout=900)
        yield project


def test_the_lakes_files_are_in_seaweedfs_and_not_on_disk(project: LiveProject) -> None:
    store = fs.S3FileSystem(
        endpoint_override=f"127.0.0.1:{project.host_port('seaweedfs', 8333)}",
        scheme="http",
        access_key=project.setting("SEAWEEDFS_ACCESS_KEY", "phloadmin"),
        secret_key=project.secret("SEAWEEDFS_SECRET_KEY"),
        region="us-east-1",
    )
    files = store.get_file_info(fs.FileSelector("lake/ducklake", recursive=True))
    assert any(info.path.endswith(".parquet") for info in files)
    assert not list((project.phlo_dir / "ducklake").rglob("*.parquet"))


def test_this_machine_reads_the_lake_with_no_settings(project: LiveProject) -> None:
    result = project.phlo("duckdb", "query", "select count(*) as n from raw.events")
    assert result.stdout.split()[-1] == "20000"
