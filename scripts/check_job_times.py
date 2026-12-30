#!/usr/bin/env python3
"""Fail when a job of the pull request checks has become slower than its limit.

GitHub's runners differ: with the same code one job takes 160 seconds and the next time 270.
So one slow run proves nothing and fails no pull request. What counts is the median of the
latest runs that ran everything, begun after the limits last changed. The limits are in
.github/job-time-limits.json, in seconds.
Lower one when its job has become faster, and raise one only with a reason in the pull request.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

LIMITS = Path(__file__).parents[1] / ".github" / "job-time-limits.json"


def seconds(job: dict[str, Any]) -> float:
    """How long a job ran, without its wait for a runner."""
    started, completed = (
        datetime.fromisoformat(job[moment]) for moment in ("started_at", "completed_at")
    )
    return (completed - started).total_seconds()


def judge(
    runs: Iterable[list[dict[str, Any]]], limits: dict[str, int], needed: int
) -> tuple[list[str], list[str]]:
    """Compare the median of each job with its limit; return the report and the problems.

    Only runs in which every limited job succeeded count, since a run for a small change
    leaves tests out.
    """
    times: dict[str, list[float]] = defaultdict(list)
    for jobs in runs:
        ran = {job["name"]: seconds(job) for job in jobs if job["conclusion"] == "success"}
        if limits.keys() <= ran.keys():
            for name in limits:
                times[name].append(ran[name])
    counted = len(next(iter(times.values()), []))
    if counted < needed:
        return [f"Only {counted} full runs, {needed} are needed to judge."], []
    report = ["| Job | Median | Limit |", "|---|---|---|"]
    problems = []
    for name, limit in limits.items():
        median = statistics.median(times[name])
        report.append(f"| {name} | {median:.0f} s | {limit} s |")
        if median > limit:
            problems.append(
                f"{name}: median of the last {counted} full runs is {median:.0f} s, limit {limit} s"
            )
    return report, problems


def fetch(path: str) -> Any:
    """Read one page of GitHub's API."""
    return json.loads(subprocess.run(["gh", "api", path], check=True, capture_output=True).stdout)


def latest_runs(repository: str, count: int) -> list[list[dict[str, Any]]]:
    """The jobs of the latest successful pull request runs since the limits last changed."""
    changed = fetch(f"repos/{repository}/commits?path=.github/{LIMITS.name}&per_page=1")
    since = changed[0]["commit"]["committer"]["date"]
    actions = f"repos/{repository}/actions"
    runs = fetch(
        f"{actions}/workflows/pr.yml/runs?event=pull_request&status=success"
        f"&created=%3E%3D{since}&per_page={count}"
    )
    return [
        fetch(f"{actions}/runs/{run['id']}/jobs?per_page=100")["jobs"]
        for run in runs["workflow_runs"]
    ]


def main(argv: list[str] | None = None) -> int:
    """Print the table and one error for each job above its limit."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--runs", type=int, default=40, help="How many runs to look at")
    parser.add_argument("--needed", type=int, default=8, help="Full runs needed to judge")
    args = parser.parse_args(argv)
    limits = json.loads(LIMITS.read_text(encoding="utf-8"))
    report, problems = judge(latest_runs(args.repository, args.runs), limits, args.needed)
    print("\n".join(report))
    for problem in problems:
        print(f"::error::{problem}", file=sys.stderr)
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
