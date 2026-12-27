"""Contracts for the separately reported core-regression CI partition.

The ``core_regression`` marker must select a nonempty, disjoint subset of the
integration-excluded test suite, and ci.yml must run both partitions with
their own steps.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _collect_core_regression(marker: str, files: list[str]) -> set[str]:
    """Collect only the files that use the marker; collecting the whole suite takes a minute."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "addopts=",
            "-p",
            "no:xdist",
            "-p",
            "no:cov",
            "-p",
            "no:hypothesis",
            "--collect-only",
            "--quiet",
            "--import-mode=importlib",
            *files,
            "-m",
            marker,
        ],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode in {0, pytest.ExitCode.NO_TESTS_COLLECTED}, (
        result.stdout + result.stderr
    )
    return {
        line.strip()
        for line in result.stdout.splitlines()
        if line.startswith("tests/") and "::" in line
    }


def test_ci_keeps_core_regression_attributable_and_disjoint() -> None:
    workflow = CI_WORKFLOW.read_text(encoding="utf-8")
    makefile = (CI_WORKFLOW.parents[2] / "Makefile").read_text(encoding="utf-8")

    # PR/queue CI runs non-integration tests via test-unit-shard, and post-merge
    # coverage runs the full workspace coverage shards; core_regression stays a
    # disjoint local entry point.
    assert "make test-unit-shard" in workflow
    unit_recipe = makefile.split("test-unit-shard:", 1)[1].split("\n\n", 1)[0]
    assert "-m 'not integration'" in unit_recipe
    workspace_recipe = makefile.split("test-coverage-workspace:", 1)[1].split("\n\n", 1)[0]
    assert "-m 'not integration'" in workspace_recipe
    assert "-m core_regression" in makefile

    files = [
        str(path.relative_to(REPO_ROOT))
        for path in sorted((REPO_ROOT / "tests").rglob("test_*.py"))
        if "pytest.mark.core_regression" in path.read_text(encoding="utf-8")
    ]
    assert files
    # Both partitions leave integration tests out, so a core test must not be one:
    # it would run in the core partition and be missing from the workspace run.
    assert _collect_core_regression("core_regression and not integration", files)
    assert not _collect_core_regression("core_regression and integration", files)
