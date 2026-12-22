#!/usr/bin/env python3
"""Pick which live package and WAP matrix jobs a pull request needs.

Both lanes run in full every night. GitHub gives the organisation 20 jobs at a
time, so a pull request runs only the jobs its own changes can break; without
``--base`` (nightly and manual runs) every job is selected.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LIVE_WORKFLOW = ".github/workflows/live-packages.yml"
LIVE_HARNESS = "packages/phlo-testing/src/phlo_testing/"
# A quick package that proves a change to the lane's own workflow file.
LIVE_SAMPLE = "phlo-postgrest"

WAP_DAGSTER = {"orchestrator": "dagster", "secure": False}
WAP_AIRFLOW = {"orchestrator": "airflow", "secure": False}
WAP_DBOS = {"orchestrator": "dbos", "secure": False}
WAP_DAGSTER_TLS = {"orchestrator": "dagster", "secure": True}
AIRFLOW_PACKAGE = "packages/phlo-airflow/"
DBOS_PACKAGE = "packages/phlo-dbos/"
SELECTOR = "scripts/select_optional_lanes.py"


def live_packages(paths: set[str] | None, root: Path = ROOT) -> list[str]:
    """Return the packages whose live tests must run; ``None`` means all of them."""
    tests = {
        path.relative_to(root).as_posix(): path.relative_to(root).parts[1]
        for path in root.glob("packages/*/tests/*.py")
        if "pytest.mark.live" in path.read_text(encoding="utf-8")
    }
    packages = set(tests.values())
    if not packages:
        raise ValueError("No live package tests found")
    if paths is None or any(path.startswith(LIVE_HARNESS) for path in paths):
        return sorted(packages)
    selected = {package for path, package in tests.items() if path in paths}
    if not selected and {LIVE_WORKFLOW, SELECTOR} & paths:
        selected = {LIVE_SAMPLE} & packages
    return sorted(selected)


def wap_matrix(paths: set[str] | None) -> list[dict[str, object]]:
    """Return the WAP matrix entries to run; ``None`` means all of them."""
    if paths is None:
        return [WAP_DAGSTER, WAP_AIRFLOW, WAP_DBOS, WAP_DAGSTER_TLS]
    airflow = any(path.startswith(AIRFLOW_PACKAGE) for path in paths)
    dbos = any(path.startswith(DBOS_PACKAGE) for path in paths)
    # Shared WAP code runs on Dagster, the one most projects use.
    shared = any(
        path.startswith(("src/phlo/", "packages/phlo-dagster/", "scripts/", ".github/"))
        for path in paths
    )
    return (
        [WAP_DAGSTER] * (shared or not (airflow or dbos))
        + [WAP_AIRFLOW] * airflow
        + [WAP_DBOS] * dbos
    )


def changed_paths(base: str, root: Path = ROOT) -> set[str]:
    """Return the files that differ between ``base`` and the checked-out commit."""
    output = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, "HEAD"], cwd=root
    )
    return {path for path in output.decode().split("\0") if path}


def main() -> None:
    """Print the selected jobs of one lane as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lane", choices=("live", "wap"))
    parser.add_argument("--base", help="commit to compare with; omit to select every job")
    args = parser.parse_args()
    paths = changed_paths(args.base) if args.base else None
    selection = live_packages(paths) if args.lane == "live" else wap_matrix(paths)
    print(json.dumps(selection, separators=(",", ":")))


if __name__ == "__main__":
    main()
