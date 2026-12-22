"""Live test: SeaweedFS as a process on this machine holds a DuckLake, with no container.

Takes the ``weed`` program out of the pinned image, starts it with
``phlo services start --native`` in a fresh DuckLake project and runs the
template pipeline on this machine. The table must be read back, and must
survive the server being killed.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import requests
from phlo_testing.live import LiveProject, free_port, live_project

from phlo_seaweedfs.plugin import SeaweedfsServicePlugin

pytestmark = [pytest.mark.integration, pytest.mark.live]


@pytest.fixture(scope="module")
def weed_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``weed`` program a user would install, from the image the package pins."""
    target = tmp_path_factory.mktemp("weed")
    image = SeaweedfsServicePlugin().service_definition["image"]
    name = f"phlo-weed-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "create", "--name", name, image], check=True, capture_output=True)
    try:
        subprocess.run(
            ["docker", "cp", f"{name}:/usr/bin/weed", str(target / "weed")],
            check=True,
            capture_output=True,
        )
    finally:
        subprocess.run(["docker", "rm", name], check=True, capture_output=True)
    return target


@pytest.fixture(scope="module")
def project(weed_dir: Path, fill_events: Callable[[Path], int]) -> Iterator[LiveProject]:
    port = free_port()

    def configure(config: dict[str, Any]) -> None:
        config.setdefault("services", {})["enabled"] = ["seaweedfs"]
        config.setdefault("env", {})["SEAWEEDFS_S3_PORT"] = port

    with (
        pytest.MonkeyPatch.context() as patch,
        live_project(
            "seaweednative", template="csv-batch", stack="ducklake", configure=configure
        ) as project,
    ):
        patch.setenv("PATH", f"{weed_dir}{os.pathsep}{os.environ['PATH']}")
        fill_events(project.directory)
        _start(project)
        try:
            _materialize(project)
            yield project
        finally:
            project.phlo("services", "stop", "--native", check=False)


def _start(project: LiveProject) -> None:
    project.phlo("services", "start", "--native", "--service", "seaweedfs", timeout=120)


def _materialize(project: LiveProject) -> None:
    home = project.phlo_dir / "dagster-home"
    home.mkdir(exist_ok=True)
    command = [sys.executable, "-m", "dagster", "asset", "materialize"]
    command += ["-m", "phlo_dagster.framework.definitions", "--select", "*"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    result = subprocess.run(
        [*command, "--partition", "2025-01-15"],
        cwd=project.directory,
        env={**env, "DAGSTER_HOME": str(home), "PHLO_PROJECT_PATH": str(project.directory)},
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr[-4000:]


def _count(project: LiveProject) -> str:
    result = project.phlo("duckdb", "query", "select count(*) as n from raw.events")
    return result.stdout.split()[-1]


def _server_pid(project: LiveProject) -> int:
    state = json.loads((project.phlo_dir / "native-processes.json").read_text(encoding="utf-8"))
    return int(state["seaweedfs"]["pid"])


def test_the_lake_is_in_the_native_store(project: LiveProject) -> None:
    assert _count(project) == "20000"
    assert not list((project.phlo_dir / "ducklake").rglob("*.parquet"))
    status = project.phlo_json("services", "status", "--service", "seaweedfs")
    assert [row["service"] for row in status if row.get("native")] == ["seaweedfs"]


def test_unsigned_requests_are_refused(project: LiveProject) -> None:
    port = project.setting("SEAWEEDFS_S3_PORT")
    response = requests.get(f"http://127.0.0.1:{port}/lake?list-type=2", timeout=10)
    assert response.status_code == 403


def test_the_lake_survives_the_server_being_killed(project: LiveProject) -> None:
    os.kill(_server_pid(project), signal.SIGKILL)
    _start(project)
    assert _count(project) == "20000"
    _materialize(project)
    assert _count(project) == "20000"
