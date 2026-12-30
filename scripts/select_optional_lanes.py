#!/usr/bin/env python3
"""Pick which optional lanes, and which of their jobs, a change needs.

Every lane runs in full every night, or every week for the longest two. GitHub gives the
organisation 20 jobs at a time, so a merge, or a pull request that asks, runs only what its
changes can break; without ``--base`` (scheduled and manual runs) every job is selected.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LIVE_WORKFLOW = ".github/workflows/live-packages.yml"
LIVE_HARNESS = "packages/phlo-testing/src/phlo_testing/"
# A quick package that proves a change to the lane's own workflow file.
LIVE_SAMPLE = "phlo-postgrest"
# Packages whose live tests also prove another package's code.
LIVE_ALSO = {"phlo-api": "phlo-mcp"}

WAP_DAGSTER = {"orchestrator": "dagster", "secure": False}
WAP_AIRFLOW = {"orchestrator": "airflow", "secure": False}
WAP_DBOS = {"orchestrator": "dbos", "secure": False}
WAP_DAGSTER_TLS = {"orchestrator": "dagster", "secure": True}
AIRFLOW_PACKAGE = "packages/phlo-airflow/"
DBOS_PACKAGE = "packages/phlo-dbos/"
SELECTOR = "scripts/select_optional_lanes.py"
OPTIONAL_WORKFLOW = ".github/workflows/optional-checks.yml"
# The default services, and Airflow and DBOS, whose images a release builds.
REHEARSED_SERVICES = (
    "airflow",
    "api",
    "dagster",
    "dbos",
    "minio",
    "nessie",
    "oauth2-proxy",
    "observatory",
    "observe-plugin",
    "postgres",
    "trino",
)
# What goes into the images of a release.
IMAGE_PATHS = (
    "**Dockerfile*",
    ".github/workflows/build-*",
    "scripts/generated_image_matrix*",
    # Only the service files of packages that the release images or a default
    # project install: the rehearsal starts no other service.
    *(f"packages/phlo-{name}/**service.yaml" for name in REHEARSED_SERVICES),
)
# The changes that can break each lane; names are workflow files.
LANE_PATHS = {
    "coverage": (
        "src/phlo/**",
        "packages/*/src/**",
        "packages/*/tests/**",
        "tests/**",
        "scripts/**",
        "Makefile",
        "pyproject.toml",
        "uv.lock",
        ".github/workflows/coverage.yml",
    ),
    "provider-artifacts": (
        "src/phlo/**",
        "packages/*/pyproject.toml",
        "packages/*/setup.py",
        "packages/*/src/**service.yaml",
        "packages/phlo-monitor/go/**",
        "packages/phlo-observatory/build_backend.py",
        "**Dockerfile*",
        "pyproject.toml",
        "uv.lock",
        "scripts/verify_installed_provider_artifacts.py",
        ".github/actions/build-minio-image/action.yml",
        ".github/actions/docker-mirror/action.yml",
        ".github/workflows/provider-artifacts.yml",
    ),
    # The pages, the project they start from, and what an install from GitHub builds.
    "course": (
        "docs/learn/*",
        "examples/online-shop/**",
        "scripts/run_course.py",
        "scripts/course_accounts.py",
        # It opens and uses every page of Observatory.
        "scripts/course_browser.py",
        "scripts/install_browser_driver.sh",
        "packages/phlo-observatory/src/phlo_observatory/src/**",
        "src/phlo/cli/python_support.py",
        "src/phlo/cli/templates/builtin.py",
        "src/phlo/cli/templates/online_shop/**",
        # It moves an older shop to today's folders.
        "src/phlo/codemods/**",
        "pyproject.toml",
        "packages/*/pyproject.toml",
        "packages/*/setup.py",
        "packages/phlo-observatory/build_backend.py",
        ".github/workflows/course.yml",
    ),
    "crash-recovery": (
        "scripts/benchmarks/crash_recovery.py",
        ".github/workflows/crash-recovery.yml",
    ),
    "ducklake-stack": (
        "packages/phlo-ducklake/**",
        "packages/phlo-duckdb/**",
        # Its last step asks a question on the Query page, in a browser.
        "packages/phlo-observatory/src/phlo_observatory/src/routes/_app/query.tsx",
        "packages/phlo-observatory/src/phlo_observatory/src/components/query/**",
        "scripts/golden_path_ducklake.py",
        "scripts/install_browser_driver.sh",
        "scripts/run_golden_path.py",
        ".github/workflows/ducklake-stack.yml",
    ),
    "live-packages": (
        ".github/workflows/live-packages.yml",
        "packages/phlo-testing/src/phlo_testing/live.py",
        "packages/phlo-testing/src/phlo_testing/warehouse_emulators/**",
        "packages/*/tests/test_live_*.py",
        "scripts/select_optional_lanes.py",
        ".github/workflows/optional-checks.yml",
    ),
    "lived-in-project": (
        "scripts/lived_in_project.py",
        ".github/workflows/lived-in-project.yml",
    ),
    "platform-support": (
        ".github/workflows/platform-support.yml",
        "scripts/check_image_platforms.py",
    ),
    "release-build": (
        *IMAGE_PATHS,
        ".github/workflows/release-*",
        ".github/actions/report-red-run/**",
        "scripts/release_*",
        "scripts/install_browser_driver*",
        "scripts/github_api*",
        "scripts/check_published_extras*",
        "scripts/golden_path_common*",
        "scripts/run_golden_path*",
        "security/container-waivers.yml",
        "relx.toml",
        "registry/support/**",
        # This lane upgrades a project of the last release that containers have written in.
        "src/phlo/codemods/**",
        "src/phlo/upgrade/**",
    ),
    "scale-benchmark": (
        "scripts/benchmarks/scale_envelope.py",
        "scripts/benchmarks/scale-envelope.json",
        ".github/workflows/scale-benchmark.yml",
    ),
    "transform-stack": (
        "packages/phlo-transform/**",
        "packages/phlo-dagster/src/phlo_dagster/Dockerfile",
        "packages/phlo-api/src/phlo_api/Dockerfile",
        "src/phlo/plugins/compose/image_build.py",
        "src/phlo/plugins/base/image_build.py",
        "scripts/golden_path_transform.py",
        "src/phlo/backup/**",
        "src/phlo/run_evidence/**",
        ".github/workflows/transform-stack.yml",
    ),
    "wap-matrix": (
        "scripts/benchmarks/wap_matrix.py",
        "scripts/select_optional_lanes.py",
        ".github/workflows/wap-matrix.yml",
        "src/phlo/orchestrators/wap/**",
        "packages/phlo-dagster/src/phlo_dagster/wap_*.py",
        "packages/phlo-airflow/src/phlo_airflow/wap*.py",
        "packages/phlo-dbos/src/phlo_dbos/wap.py",
        "packages/phlo-dbos/src/phlo_dbos/engine.py",
        "src/phlo/wap_discard.py",
        "src/phlo/cli/launcher_link.py",
        "src/phlo/capabilities/orchestrator_reads.py",
        "packages/phlo-dagster/src/phlo_dagster/adapter.py",
        "packages/phlo-dagster/src/phlo_dagster/cli_run.py",
        "packages/phlo-airflow/src/phlo_airflow/read_model.py",
        "packages/phlo-airflow/src/phlo_airflow/runs.py",
        "packages/phlo-airflow/src/phlo_airflow/dags.py",
        "packages/phlo-airflow/src/phlo_airflow/cli.py",
        "src/phlo/cli/commands/wap.py",
    ),
}
# The lanes that run in full every week and before a release, not after a merge.
WEEKLY_LANES = ("course", "wap-matrix")
# After a merge, the release build waits for the nightly rehearsal unless an image changed.
MERGE_PATHS = {
    lane: IMAGE_PATHS if lane == "release-build" else patterns
    for lane, patterns in LANE_PATHS.items()
    if lane not in WEEKLY_LANES
}


def path_matches(pattern: str, path: str) -> bool:
    """Match like a workflow path filter: ``*`` stays in one folder, ``**`` does not."""
    expression = re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
    return re.fullmatch(expression, path) is not None


def optional_lanes(
    paths: set[str] | None, lanes: dict[str, tuple[str, ...]] = LANE_PATHS
) -> list[str]:
    """Return the lanes that ``paths`` can break; ``None`` means all of them."""
    return [
        lane
        for lane, patterns in lanes.items()
        if paths is None
        or any(path_matches(pattern, path) for pattern in patterns for path in paths)
        or (lane == "live-packages" and live_packages(paths))
    ]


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
    changed = {path.split("/")[1] for path in paths if path_matches("packages/*/src/**", path)}
    selected |= (changed | {LIVE_ALSO[name] for name in changed & LIVE_ALSO.keys()}) & packages
    if not selected and {LIVE_WORKFLOW, OPTIONAL_WORKFLOW, SELECTOR} & paths:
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


def lanes_since(bases: dict[str, str]) -> list[str]:
    """Return the lanes to run after a merge, each for the changes since its own commit."""
    changed = {base: changed_paths(base) for base in set(bases.values())}
    return [
        lane for lane in MERGE_PATHS if lane in optional_lanes(changed[bases[lane]], MERGE_PATHS)
    ]


def changed_paths(base: str, root: Path = ROOT) -> set[str]:
    """Return the files that differ between ``base`` and the checked-out commit."""
    output = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, "HEAD"], cwd=root
    )
    return {path for path in output.decode().split("\0") if path}


def main() -> None:
    """Print the selected lanes, or the selected jobs of one lane, as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lane", choices=("lanes", "live", "wap"))
    parser.add_argument("--base", help="commit to compare with; omit to select every job")
    parser.add_argument("--bases", help="JSON with a commit for each lane, to select lanes with")
    args = parser.parse_args()
    if args.bases:
        print(json.dumps(lanes_since(json.loads(args.bases)), separators=(",", ":")))
        return
    paths = changed_paths(args.base) if args.base else None
    select = {"lanes": optional_lanes, "live": live_packages, "wap": wap_matrix}[args.lane]
    selection = select(paths)
    print(json.dumps(selection, separators=(",", ":")))


if __name__ == "__main__":
    main()
