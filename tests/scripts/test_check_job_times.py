"""A pull request job is too slow when its median is, not when one run had a slow runner."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location(
    "check_job_times", Path(__file__).resolve().parents[2] / "scripts/check_job_times.py"
)
assert SPEC and SPEC.loader
check_job_times = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_job_times)

LIMITS = {"tests": 100, "lint": 50}


def _job(name: str, seconds: int, conclusion: str = "success") -> dict[str, str]:
    return {
        "name": name,
        "conclusion": conclusion,
        "started_at": "2026-12-30T10:00:00Z",
        "completed_at": f"2026-12-30T10:{seconds // 60:02}:{seconds % 60:02}Z",
    }


def _runs(*tests: int) -> list[list[dict[str, str]]]:
    return [[_job("tests", seconds), _job("lint", 20)] for seconds in tests]


def test_one_slow_runner_is_no_problem():
    report, problems = check_job_times.judge(_runs(90, 90, 300), LIMITS, 3)
    assert problems == []
    assert report[2:] == ["| tests | 90 s | 100 s |", "| lint | 20 s | 50 s |"]


def test_a_job_whose_median_is_above_its_limit_is_named():
    _, problems = check_job_times.judge(_runs(90, 101, 300), LIMITS, 3)
    assert problems == ["tests: median of the last 3 full runs is 101 s, limit 100 s"]


@pytest.mark.parametrize(
    "partial", [[_job("tests", 500)], [_job("tests", 500), _job("lint", 9, "skipped")]]
)
def test_runs_that_left_a_job_out_do_not_count(partial):
    report, problems = check_job_times.judge([*_runs(90, 90), partial], LIMITS, 3)
    assert problems == []
    assert report == ["Only 2 full runs, 3 are needed to judge."]


def test_the_command_reads_the_latest_runs_and_fails_on_a_slow_job(monkeypatch, tmp_path, capsys):
    limits = tmp_path / "limits.json"
    limits.write_text(json.dumps(LIMITS), encoding="utf-8")
    monkeypatch.setattr(check_job_times, "LIMITS", limits)
    asked = []

    def gh(command, **_):
        asked.append(command[-1])
        if "/commits?" in command[-1]:
            answer = [{"commit": {"committer": {"date": "2026-12-30T09:00:00Z"}}}]
        elif "/workflows/" in command[-1]:
            answer = {"workflow_runs": [{"id": 1}, {"id": 2}]}
        else:
            answer = {"jobs": _runs(130)[0]}
        return SimpleNamespace(stdout=json.dumps(answer))

    monkeypatch.setattr(subprocess, "run", gh)
    assert check_job_times.main(["--repository", "o/r", "--needed", "2"]) == 1
    assert "tests: median" in capsys.readouterr().err
    assert "created=%3E%3D2026-12-30T09:00:00Z" in asked[1]
    assert asked[2:] == [
        "repos/o/r/actions/runs/1/jobs?per_page=100",
        "repos/o/r/actions/runs/2/jobs?per_page=100",
    ]
    assert check_job_times.main(["--repository", "o/r", "--needed", "3"]) == 0


def test_every_limit_is_for_a_job_that_exists():
    limits = json.loads(check_job_times.LIMITS.read_text(encoding="utf-8"))
    workflows = check_job_times.LIMITS.parent / "workflows"
    source = "".join(
        (workflows / name).read_text(encoding="utf-8") for name in ("ci.yml", "integration.yml")
    )
    for job in limits:
        name = job.split(" / ", 1)[1]
        assert f"name: {name}" in source or "(shard" in name
