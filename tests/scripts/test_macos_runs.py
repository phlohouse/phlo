"""A macOS job that never got a Mac is asked for again; a failure is reported instead."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import macos_runs  # noqa: E402  # reason: scripts/ is put on the path above

PASSED = {"name": "macos / tests", "conclusion": "success", "runner_name": "GitHub Actions 1"}
MISSING = {"name": "macos / lake", "conclusion": "cancelled", "runner_name": ""}
TIMED_OUT = {"name": "macos / slow", "conclusion": "cancelled", "runner_name": "GitHub Actions 2"}
FAILED = {"name": "macos / broken", "conclusion": "failure", "runner_name": "GitHub Actions 3"}
REPORT = {"name": "report", "conclusion": None, "runner_name": "GitHub Actions 4"}


@pytest.mark.parametrize(
    ("status", "jobs", "outcome"),
    [
        ("completed", [PASSED, REPORT], "green"),
        ("completed", [PASSED, MISSING, REPORT], "none"),
        ("completed", [PASSED, FAILED, REPORT], "red"),
        ("completed", [MISSING, FAILED], "red"),
        # A job that started and ran out of time did fail.
        ("completed", [PASSED, TIMED_OUT], "red"),
        ("completed", [REPORT], "red"),
        ("in_progress", [PASSED, MISSING], "none"),
    ],
)
def test_only_a_run_that_lacks_nothing_but_a_mac_is_asked_for_again(
    monkeypatch, capsys, status, jobs, outcome
) -> None:
    posts = []

    def github(*args):
        if args[0] == "-X":
            posts.append(args)
            return {}
        if "/jobs?" in args[0]:
            return {"jobs": jobs}
        assert "macos.yml/runs?branch=main" in args[0]
        return {"workflow_runs": [{"id": 7, "status": status, "html_url": "https://run/7"}]}

    monkeypatch.setattr(macos_runs, "github", github)
    monkeypatch.setattr(sys, "argv", ["macos", "outcome", "--repository", "o/r", "--run", "7"])
    macos_runs.main()
    assert capsys.readouterr().out == f"{outcome}\n"
    monkeypatch.setattr(sys, "argv", ["macos", "rerun", "--repository", "o/r"])
    macos_runs.main()
    again = [("-X", "POST", "repos/o/r/actions/runs/7/rerun-failed-jobs")]
    assert posts == (again if outcome == "none" and status == "completed" else [])


def test_a_run_of_some_jobs_does_not_hide_the_last_run_of_all(monkeypatch) -> None:
    left_out = {"name": "macos / tests", "conclusion": "skipped", "runner_name": ""}
    jobs = {3: [MISSING, left_out], 2: [PASSED, MISSING], 1: [PASSED, MISSING]}
    posts = []

    def github(*args):
        if args[0] == "-X":
            posts.append(args[2])
            return {}
        if "/jobs?" in args[0]:
            return {"jobs": jobs[int(args[0].split("/runs/")[1].split("/")[0])]}
        return {
            "workflow_runs": [
                {"id": run, "status": "completed", "html_url": f"https://run/{run}"} for run in jobs
            ]
        }

    monkeypatch.setattr(macos_runs, "github", github)
    monkeypatch.setattr(sys, "argv", ["macos", "rerun", "--repository", "o/r"])
    macos_runs.main()
    assert posts == [f"repos/o/r/actions/runs/{run}/rerun-failed-jobs" for run in (3, 2)]


def test_the_workflow_names_its_mac_jobs_as_the_script_expects() -> None:
    path = ROOT / ".github" / "workflows" / macos_runs.WORKFLOW
    jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].values()
    named = {job["name"] for job in jobs if job["name"].startswith(macos_runs.PREFIX)}
    assert named == {job["name"] for job in jobs if job["runs-on"].startswith("macos")} != set()
