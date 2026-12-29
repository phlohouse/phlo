"""A development container runs the mounted source of the packages it has installed, and no other.

The source folder of a package also announces its plugins. A package that is not
installed lacks the libraries it needs, so a run that loads its plugins would fail.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize("orchestrator", ["dagster", "airflow", "dbos"])
def test_only_installed_packages_are_importable_from_the_mounted_source(
    orchestrator: str, tmp_path: Path
) -> None:
    entrypoint = (
        ROOT / f"packages/phlo-{orchestrator}/src/phlo_{orchestrator}/entrypoint.sh"
    ).read_text()
    start = entrypoint.index("# Development stacks mount the complete repository.")
    end = entrypoint.index("\nfi\n", start) + len("\nfi\n")

    checkout = tmp_path / "checkout"
    for source in ("src", "packages/phlo-files/src", "packages/phlo-stencil/src"):
        (checkout / source).mkdir(parents=True)
    installed = tmp_path / "site-packages" / "phlo_files-0.2.0.dist-info"
    installed.mkdir(parents=True)
    (installed / "METADATA").write_text("Metadata-Version: 2.1\nName: phlo_files\nVersion: 0.2.0\n")
    # The container's Python, with only phlo-files installed.
    python = tmp_path / "python"
    python.write_text(
        f'#!/usr/bin/env bash\nPYTHONPATH="{installed.parent}" exec "{sys.executable}" -S "$@"\n'
    )
    python.chmod(0o755)

    script = (
        f"set -euo pipefail\ndev_python={python}\n"
        + entrypoint[start:end].replace("/opt/phlo-dev", str(checkout))
        + 'echo "$PYTHONPATH"\n'
    )
    path = subprocess.run(
        ["bash", "-c", script],
        env={**os.environ, "PHLO_DEV_MODE": "true", "PYTHONPATH": "/app"},
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    assert set(path.split(os.pathsep)) == {
        "/app",
        str(checkout / "src"),
        str(checkout / "packages/phlo-files/src"),
    }
