"""The checks on main cover every merge since the last green run, and say what broke."""

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import main_checks  # noqa: E402  # reason: scripts are importable only from their folder

OPTIONAL = yaml.safe_load((ROOT / ".github/workflows/optional-checks.yml").read_text())


def _run(number: int, conclusion: str | None) -> dict:
    return {"id": number, "conclusion": conclusion, "head_sha": f"sha{number}"}


@pytest.mark.parametrize(
    "runs,expected",
    [
        # Cancelled while it waited, and failed: neither proves its merges.
        ([_run(5, None), _run(4, "cancelled"), _run(3, "failure"), _run(2, "success")], "sha2"),
        # A re-run of an old run must not compare with a newer commit.
        ([_run(9, "success"), _run(5, None), _run(2, "success")], "sha2"),
        # No green run yet: from before the first run on.
        ([_run(5, None), _run(4, "failure")], "parent-of-sha4"),
        ([_run(5, None)], "parent-of-sha5"),
        # Many were cancelled while they waited, so the green one is pages back.
        (
            [_run(5000, None), *[_run(n, "cancelled") for n in range(4999, 4700, -1)]]
            + [_run(3, "success")],
            "sha3",
        ),
        # A green run that is run again does not take itself for proof.
        ([_run(5, "success"), _run(3, "success")], "sha3"),
    ],
)
def test_a_run_starts_from_the_last_green_one(monkeypatch, runs, expected) -> None:
    def api(path: str) -> dict:
        if "/commits/" in path:
            return {"parents": [{"sha": f"parent-of-{path.rsplit('/', 1)[1]}"}]}
        assert "optional-checks.yml/runs?branch=main&event=push" in path
        listed = [r for r in runs if "status=success" not in path or r["conclusion"] == "success"]
        page = int(path.rsplit("&page=", 1)[1]) if "&page=" in path else 1
        start = 100 * (page - 1)
        return {"total_count": len(listed), "workflow_runs": listed[start : start + 100]}

    monkeypatch.setattr(main_checks.github, "api", api)
    this = 5000 if len(runs) > 100 else 5
    assert main_checks.last_green(this)[1] == expected


def _job(name: str, conclusion: str) -> dict:
    return {"name": name, "conclusion": conclusion}


def test_a_lane_that_passed_in_a_red_run_starts_from_there(monkeypatch) -> None:
    jobs = {
        3: [_job("wap / a", "success"), _job("wap / b", "failure"), _job("course / x", "success")],
        4: [
            _job("wap / a", "success"),
            _job("wap / b", "success"),
            _job("course / x", "cancelled"),
            # A lane that was not selected passed nothing.
            _job("scale", "skipped"),
        ],
        # A later run proves nothing for a re-run of this one.
        9: [_job("scale / x", "success")],
    }

    def api(path: str) -> dict:
        result = "failure" if "status=failure" in path else "success"
        runs = [_run(2, "success"), *(_run(number, "failure") for number in jobs)]
        return {"workflow_runs": [run for run in runs if run["conclusion"] == result]}

    monkeypatch.setattr(main_checks.github, "api", api)
    monkeypatch.setattr(
        main_checks.github, "pages", lambda path, _: jobs[int(path.split("/runs/")[1][0])]
    )
    assert main_checks.lane_bases(5, ["wap", "course", "scale"]) == {
        "wap": "sha4",
        "course": "sha3",
        "scale": "sha2",
    }


def test_every_lane_is_a_job_of_the_workflow_whose_checks_carry_its_name() -> None:
    """GitHub names the checks of a called workflow after the job, unless it has a name."""
    lanes = {key: job for key, job in OPTIONAL["jobs"].items() if "uses" in job}
    assert set(lanes) == set(main_checks.LANE_PATHS)
    assert not any("name" in job for job in lanes.values())


def test_a_lost_answer_is_asked_for_again_and_then_fails(monkeypatch) -> None:
    calls = []

    def api(path: str) -> dict:
        calls.append(path)
        raise subprocess.CalledProcessError(1, "gh", stderr="502")

    monkeypatch.setattr(main_checks.github, "api", api)
    monkeypatch.setattr(main_checks, "RETRY_SECONDS", (0, 0))
    with pytest.raises(subprocess.CalledProcessError):
        main_checks.last_green(5)
    assert len(calls) == 3


def test_details_name_the_failed_jobs_and_the_merges(monkeypatch) -> None:
    jobs = [
        {"name": "optional / select", "html_url": "u1", "conclusion": "success"},
        {"name": "wap / dagster", "html_url": "u2", "conclusion": "failure"},
        {"name": "scale / envelope", "html_url": "u3", "conclusion": "cancelled"},
        {"name": "optional / report", "html_url": "u4", "conclusion": None},
    ]
    commits = [
        {"sha": f"{n:040d}", "commit": {"message": f"feat: change {n} (#{n})\n\nbody"}}
        for n in range(1, main_checks.MERGES_SHOWN + 3)
    ]
    monkeypatch.setattr(main_checks.github, "pages", lambda *_: jobs)
    monkeypatch.setattr(main_checks.github, "api", lambda _: {"commits": commits})
    lines = main_checks.red_run_details(5, "base", "head").splitlines()
    assert lines[2:4] == ["- [wap / dagster](u2)", "- [scale / envelope](u3)"]
    assert lines[7].endswith(" feat: change 52 (#52)")
    assert lines[-1] == "- and 2 before those"
    # When selecting the lanes failed, there is no base to compare with.
    assert main_checks.red_run_details(5, "", "head").splitlines() == lines[:4]


def test_main_runs_one_at_a_time_and_every_lane_is_reported() -> None:
    triggers = OPTIONAL[True]
    assert triggers["push"] == {"branches": ["main"]}
    assert "labeled" in triggers["pull_request"]["types"]
    # Only a pull request's new push stops a run; GitHub keeps the newest that waits.
    concurrency = OPTIONAL["concurrency"]
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"
    assert "github.event_name == 'push' && 'main'" in concurrency["group"]
    jobs = OPTIONAL["jobs"]
    report = jobs["report"]
    assert set(report["needs"]) == set(jobs) - {"report"}
    assert report["if"] == "${{ !cancelled() && github.event_name == 'push' }}"
    # Without the details, the issue still opens.
    details, issue = report["steps"][1:]
    assert details["continue-on-error"] is True
    assert issue["uses"] == "./.github/actions/report-red-run"
    for result in ("failure", "cancelled"):
        assert f"contains(needs.*.result, '{result}')" in report["env"]["RED"]


def test_a_run_on_main_does_not_stop_nightly_or_a_release() -> None:
    """They share the branch, so a lane's group must not rest on the branch alone."""
    workflows = ROOT / ".github/workflows"
    for job in OPTIONAL["jobs"].values():
        if "uses" not in job or job["uses"].endswith("release-build.yml"):
            continue
        group = yaml.safe_load((ROOT / job["uses"]).read_text())["concurrency"]["group"]
        assert "${{ github.event_name }}" in group, job["uses"]
    images = yaml.safe_load((workflows / "build-service-images.yml").read_text())
    assert "inputs.rehearsal && github.run_id" in images["concurrency"]["group"]
