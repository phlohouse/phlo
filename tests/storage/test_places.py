"""What else takes up the disk is named after what it is for."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from phlo.infrastructure.container_disk import DiskUse, SharedUse, read_disk_use
from phlo.storage.places import folder_bytes, places

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

MB = 1_000_000


def _file(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _runtime(use: DiskUse | None) -> Any:
    return SimpleNamespace(name="docker", disk_use=lambda _project: use)


def _titles(report: dict[str, Any]) -> dict[str, int]:
    return {place["title"]: place["bytes"] for place in report["places"]}


def test_folders_and_volumes_are_named_after_what_they_hold(tmp_path: Path) -> None:
    phlo = tmp_path / ".phlo"
    _file(phlo / "backups" / "monday" / "data", 3 * MB)
    _file(phlo / "runs" / "one", 20)
    _file(phlo / "logs" / "two", 5)
    _file(phlo / "trino" / "config", 7)
    (phlo / "docker-compose.yml").write_text(
        "services:\n"
        "  postgres-volume-setup: {volumes: ['postgres-data:/data']}\n"
        "  postgres: {restart: unless-stopped, volumes: ['postgres-data:/data', './x:/x']}\n"
    )
    use = DiskUse(
        volumes={"shop_postgres-data": 2 * MB, "shop_superset-home": 4 * MB},
        images=SharedUse(bytes=9 * MB, unused_bytes=MB, command="docker image prune --all"),
    )
    report = places(
        tmp_path, project_name="shop", services=["postgres", "trino"], runtime=_runtime(use)
    )
    compose = (phlo / "docker-compose.yml").stat().st_size
    assert _titles(report) == {
        "Container images": 9 * MB,
        "superset-home": 4 * MB,
        "Backups": 3 * MB,
        "postgres": 2 * MB,
        "Logs and run history": 25,
        # A service that only has settings gets no line of its own.
        "Everything else phlo keeps": compose + 7,
    }
    [left] = [place for place in report["places"] if place["kind"] == "leftover"]
    assert left["command"] == "phlo storage clear leftover:superset-home"
    assert left["runs"] == "docker volume rm shop_superset-home"
    [shared] = [place for place in report["places"] if place["kind"] == "computer"]
    assert shared["command"] == "phlo storage clear computer:images"
    assert shared["runs"] == "docker image prune --all"
    assert report["disk"]["total_bytes"] >= report["disk"]["free_bytes"] > 0
    assert report["problems"] == []


def test_a_runtime_that_does_not_answer_is_a_problem_and_not_a_zero(tmp_path: Path) -> None:
    for runtime in (_runtime(None), object(), _runtime(DiskUse(volumes=None))):
        report = places(tmp_path, project_name="shop", services=[], runtime=runtime)
        assert len(report["problems"]) == 1


def test_a_project_without_containers_is_not_asked_about_them(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    _file(tmp_path / ".phlo" / "postgres" / "data", 2 * MB)
    report = places(tmp_path, project_name="shop", services=["postgres"], runtime=None)
    assert (_titles(report), report["problems"]) == ({"postgres": 2 * MB}, [])


def test_a_tool_beside_processes_has_its_volume_counted(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    _file(tmp_path / ".phlo" / "postgres" / "data", 2 * MB)
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  clickhouse: {volumes: ['clickhouse-data:/data']}\n"
    )
    use = DiskUse(volumes={"shop_clickhouse-data": 3 * MB})
    names = ["postgres", "clickhouse"]
    report = places(tmp_path, project_name="shop", services=names, runtime=_runtime(use))
    titles = _titles(report)
    assert (titles["postgres"], titles["clickhouse"]) == (2 * MB, 3 * MB)


def test_links_are_not_followed(tmp_path: Path) -> None:
    _file(tmp_path / "far" / "large", 5_000)
    (tmp_path / "here").mkdir()
    (tmp_path / "here" / "link").symlink_to(tmp_path / "far")
    assert folder_bytes(tmp_path / "here") < 5_000


def test_the_runtime_is_read_for_this_project_only(monkeypatch: pytest.MonkeyPatch) -> None:
    label = "com.docker.compose.project"
    volumes = [
        {"Name": "shop_data", "Size": "1.5GB", "Labels": f"{label}=shop,x=y"},
        {"Name": "shop2_data", "Size": "9GB", "Labels": f"{label}=shop2"},
    ]
    kinds = [
        {"Type": "Images", "Size": "30.2GB", "Reclaimable": "10.9GB (36%)"},
        {"Type": "Build Cache", "Size": "2GB", "Reclaimable": "1GB"},
    ]

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        lines = [volumes] if "-v" in command else kinds
        return subprocess.CompletedProcess(command, 0, "\n".join(map(json.dumps, lines)), "")

    monkeypatch.setattr("phlo.infrastructure.container_disk.subprocess.run", run)
    use = read_disk_use("docker", "shop", sizes_volumes=True)
    assert use is not None and use.images is not None and use.build_cache is not None
    assert use.volumes == {"shop_data": 1_500_000_000}
    assert (use.images.bytes, use.images.unused_bytes) == (30_200_000_000, 10_900_000_000)
    assert use.build_cache.command == "docker builder prune"


def test_a_runtime_that_fails_answers_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "phlo.infrastructure.container_disk.subprocess.run",
        lambda command, **_: subprocess.CompletedProcess(command, 1, "", "no daemon"),
    )
    assert read_disk_use("docker", "shop", sizes_volumes=True) is None
