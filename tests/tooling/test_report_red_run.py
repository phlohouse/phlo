"""Scheduled-run issues open on red and close themselves on green."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTION = REPO_ROOT / ".github" / "actions" / "report-red-run" / "action.yml"
WORKFLOW_ROOT = REPO_ROOT / ".github" / "workflows"
TITLE = "ci: nightly is failing"

needs_shell = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("bash") or not shutil.which("jq"),
    reason="the action's step is a bash script that uses jq",
)


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOW_ROOT / name).read_text(encoding="utf-8"))


def _run_action(
    tmp_path: Path, outcome: str, open_issues: list[dict], details: str = ""
) -> tuple[int, list[str]]:
    """Run the action's script with a fake gh that records every call."""
    script = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["runs"]["steps"][0]["run"]
    calls = tmp_path / "calls"
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir(parents=True)
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f'printf "%s\\n" "$(printf "%s " "$@" | tr "\\n" " ")" >> {calls}\n'
        f"if [ \"$1 $2\" = 'issue list' ]; then cat {tmp_path / 'issues.json'}; fi\n",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "issues.json").write_text(json.dumps(open_issues), encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
        "GH_TOKEN": "x",
        "TITLE": TITLE,
        "OUTCOME": outcome,
        "ASSIGNEE": "iamgp",
        "DETAILS": details,
        "RUN_URL": "https://github.com/o/r/actions/runs/1",
        "GITHUB_REPOSITORY": "o/r",
    }
    result = subprocess.run(["bash", "-c", script], env=env, capture_output=True, check=False)
    recorded = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return result.returncode, [line for line in recorded if not line.startswith("issue list")]


@needs_shell
def test_green_closes_the_open_issue_and_red_comments_on_it(tmp_path: Path) -> None:
    issues = [{"number": 7, "title": "something else"}, {"number": 9, "title": TITLE}]
    code, calls = _run_action(tmp_path / "green", "green", issues)
    assert code == 0
    assert len(calls) == 1 and calls[0].startswith("issue close 9 ")
    assert "runs/1" in calls[0]

    code, calls = _run_action(tmp_path / "red", "red", issues)
    assert code == 0
    assert len(calls) == 1 and calls[0].startswith("issue comment 9 ")


@needs_shell
def test_green_without_an_issue_does_nothing_and_red_opens_one(tmp_path: Path) -> None:
    code, calls = _run_action(tmp_path / "green", "green", [])
    assert (code, calls) == (0, [])

    code, calls = _run_action(tmp_path / "red", "red", [])
    assert code == 0
    assert len(calls) == 1 and calls[0].startswith("issue create ")
    assert TITLE in calls[0]


@needs_shell
def test_red_adds_the_details_it_is_given(tmp_path: Path) -> None:
    details = "Failed jobs:\n\n- `wap` $(touch owned) %s"
    _, calls = _run_action(tmp_path, "red", [], details)
    assert "Failed jobs:  - `wap` $(touch owned) %s" in calls[0]
    assert "This issue closes itself" in calls[0]


@needs_shell
def test_an_unknown_outcome_fails_instead_of_guessing(tmp_path: Path) -> None:
    code, calls = _run_action(tmp_path, "amber", [{"number": 9, "title": TITLE}])
    assert code != 0
    assert calls == []


def test_nightly_reports_red_schedules_and_closes_on_green_schedule_or_main_dispatch() -> None:
    report = _workflow("nightly.yml")["jobs"]["report"]
    condition = report["if"]
    assert (
        "needs.nightly-status.result == 'failure' && github.event_name == 'schedule'" in condition
    )
    assert "needs.nightly-status.result == 'success'" in condition
    assert (
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'" in condition
    )
    step = next(s for s in report["steps"] if s.get("uses") == "./.github/actions/report-red-run")
    assert step["with"]["outcome"] == (
        "${{ needs.nightly-status.result == 'success' && 'green' || 'red' }}"
    )


def test_mutation_reports_red_schedules_and_closes_on_green_schedule_or_main_dispatch() -> None:
    report = _workflow("mutation.yml")["jobs"]["report"]
    condition = " ".join(report["if"].split())
    assert report["needs"] == ["mutation", "score"]
    assert (
        "(github.event_name == 'schedule' && "
        "(needs.mutation.result != 'success' || needs.score.result != 'success'))" in condition
    )
    assert (
        "(needs.mutation.result == 'success' && needs.score.result == 'success' && "
        "(github.event_name == 'schedule' ||" in condition
    )
    assert (
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'" in condition
    )
    step = next(s for s in report["steps"] if s.get("uses") == "./.github/actions/report-red-run")
    assert step["with"]["title"] == "ci: weekly mutation tests are failing"
    assert step["with"]["outcome"] == (
        "${{ needs.mutation.result == 'success' && needs.score.result == 'success' "
        "&& 'green' || 'red' }}"
    )


def test_weekly_reports_red_schedules_and_closes_on_green_schedule_or_main_dispatch() -> None:
    report = _workflow("weekly.yml")["jobs"]["report"]
    condition = " ".join(report["if"].split())
    assert report["needs"] == ["course", "wap-matrix"]
    assert (
        "(github.event_name == 'schedule' && "
        "(needs.course.result != 'success' || needs.wap-matrix.result != 'success'))" in condition
    )
    assert (
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'" in condition
    )
    step = next(s for s in report["steps"] if s.get("uses") == "./.github/actions/report-red-run")
    assert step["with"]["outcome"] == (
        "${{ needs.course.result == 'success' && needs.wap-matrix.result == 'success' "
        "&& 'green' || 'red' }}"
    )


def test_an_update_of_the_release_pull_request_that_fails_is_reported() -> None:
    report = _workflow("release.yml")["jobs"]["report"]
    assert report["needs"] == "release-pr"
    assert "always()" in report["if"]
    assert "github.ref == 'refs/heads/main'" in report["if"]
    # A job that runs out of time counts as cancelled.
    assert "needs.release-pr.result != 'skipped'" in report["if"]
    step = next(s for s in report["steps"] if s.get("uses") == "./.github/actions/report-red-run")
    assert step["with"]["outcome"] == (
        "${{ needs.release-pr.result == 'success' && 'green' || 'red' }}"
    )


def test_rehearsal_closes_its_issue_only_after_signing_succeeds() -> None:
    report = _workflow("release-rehearsal.yml")["jobs"]["report"]
    step = next(s for s in report["steps"] if s.get("uses") == "./.github/actions/report-red-run")
    assert step["with"]["outcome"] == "${{ needs.signing.result == 'success' && 'green' || 'red' }}"


def test_arm64_smoke_closes_on_success_and_ignores_a_skipped_smoke() -> None:
    steps = _workflow("release-promotion.yml")["jobs"]["arm64"]["steps"]
    find = next(s for s in steps if s.get("id") == "arm64")["run"]
    assert '[ "$conclusion" = failure ] && outcome=red' in find
    assert '[ "$conclusion" = success ] && outcome=green' in find
    assert "outcome=none" in find
    report = next(s for s in steps if s.get("uses") == "./.github/actions/report-red-run")
    assert report["if"] == "steps.arm64.outputs.outcome != 'none'"
    assert report["with"]["outcome"] == "${{ steps.arm64.outputs.outcome }}"
