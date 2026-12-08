"""Tests for the image-architecture check.

Every prebuilt service image and Dockerfile base image must ship linux/amd64
and linux/arm64; the check reads references from package sources and judges
each manifest list.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))

# reason: the script is importable only after the scripts directory is on sys.path.
import check_image_platforms as cip  # noqa: E402

ROOT = Path(__file__).parents[2]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_references_cover_prebuilt_images_and_external_bases(tmp_path: Path) -> None:
    pkg = tmp_path / "packages" / "phlo-demo" / "src" / "phlo_demo"
    digest = "sha256:" + "a" * 64
    _write(pkg / "service.yaml", f"name: db\nimage: ${{DB_IMAGE:-postgres:18@{digest}}}\n")
    _write(
        pkg / "built.yaml",
        "name: api\nimage: ghcr.io/phlohouse/phlo-api:1.0\nbuild:\n  context: .\n",
    )
    _write(pkg / "unpinned.yaml", "name: dev\nimage: example/dev:latest\n")
    _write(
        pkg / "Dockerfile",
        f"FROM python:3.12-slim@{digest} AS build\nFROM build AS runtime\nFROM scratch AS out\n",
    )

    references = cip.image_references(tmp_path)

    assert references == {
        f"postgres:18@{digest}": ["packages/phlo-demo/src/phlo_demo/service.yaml"],
        f"python:3.12-slim@{digest}": ["packages/phlo-demo/src/phlo_demo/Dockerfile"],
    }


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("postgres:18", "mirror.gcr.io/library/postgres:18"),
        ("grafana/loki:3", "mirror.gcr.io/grafana/loki:3"),
        ("docker.io/hyperdx/all:2", "mirror.gcr.io/hyperdx/all:2"),
        ("ghcr.io/dexidp/dex:v2", "ghcr.io/dexidp/dex:v2"),
    ],
)
def test_mirror_rewrites_only_docker_hub(reference: str, expected: str) -> None:
    assert cip.mirrored(reference, {"docker.io": "mirror.gcr.io"}) == expected


def test_single_architecture_and_failed_reads_fail_the_check() -> None:
    manifests = {
        "multi": {
            "manifests": [
                {"platform": {"os": "linux", "architecture": "amd64"}},
                {"platform": {"os": "linux", "architecture": "arm64"}},
                {"platform": {"os": "unknown", "architecture": "unknown"}},
            ]
        },
        "amd64-only": {"manifests": [{"platform": {"os": "linux", "architecture": "amd64"}}]},
        "single-manifest": {"config": {}, "layers": []},
    }

    def inspect(reference: str) -> dict:
        if reference == "unreadable":
            raise RuntimeError("401 Unauthorized")
        return manifests[reference]

    results = {
        result["reference"]: result
        for result in cip.check(
            {name: ["x.yaml"] for name in [*manifests, "unreadable"]}, inspect, {}
        )
    }

    assert results["multi"]["status"] == "ok"
    assert results["amd64-only"]["missing"] == ["linux/arm64"]
    assert results["single-manifest"]["status"] == "missing"
    assert results["unreadable"]["status"] == "error"


def test_repository_references_include_observer_and_base_images() -> None:
    references = cip.image_references(ROOT)

    assert any(
        ref.startswith("ghcr.io/phlohouse/phlo-observe/phlo-observer:") for ref in references
    )
    assert any(ref.startswith("python:3.12-slim@") for ref in references)
    assert not any(ref.startswith("ghcr.io/phlohouse/phlo-api:") for ref in references)
