#!/usr/bin/env python3
"""Tell the checks that run on main what to compare with, and report what broke.

``bases`` prints, for each lane, the commit where it last passed, so that each run covers
every merge since then: those that no run was started for, and those whose run failed.
A lane that passed in a red run does not run again for the lanes that failed there.
``details`` describes a red run for the issue "ci: main is broken".
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterable
from typing import Any

import github_api as github
from select_optional_lanes import LANE_PATHS

WORKFLOW = "optional-checks.yml"
MERGES_SHOWN = 50
RETRY_SECONDS = (5, 20)


def _retried(read: Callable[..., Any], *args: str) -> Any:
    """Read from GitHub, trying again when it does not answer."""
    for wait in RETRY_SECONDS:
        try:
            return read(*args)
        except subprocess.CalledProcessError as error:
            # Standard output is the answer, which the workflow reads.
            print(f"GitHub did not answer; trying again. {error.stderr}", file=sys.stderr)
            time.sleep(wait)
    return read(*args)


def last_green(run_id: int) -> tuple[int, str]:
    """Return the newest green run before this one, and its commit.

    Until there is one, everything merged since the first run is unproven, so this is
    the commit before that run's.
    """
    listing = f"repos/{github.REPOSITORY}/actions/workflows/{WORKFLOW}/runs?branch=main&event=push"
    # Asked for by result: most runs are cancelled while they wait, so it can be far back.
    green = _retried(github.api, f"{listing}&status=success&per_page=100")["workflow_runs"]
    if before := [run for run in green if run["id"] < run_id]:
        newest = max(before, key=lambda run: run["id"])
        return newest["id"], newest["head_sha"]
    runs = _retried(github.pages, listing, "workflow_runs")
    if not runs:
        raise ValueError(f"GitHub lists no run of {WORKFLOW} on main")
    first = min(runs, key=lambda run: run["id"])["head_sha"]
    parents = _retried(github.api, f"repos/{github.REPOSITORY}/commits/{first}")["parents"]
    return 0, parents[0]["sha"]


def _jobs(run_id: int) -> list[dict[str, Any]]:
    return _retried(
        github.pages, f"repos/{github.REPOSITORY}/actions/runs/{run_id}/jobs?filter=latest", "jobs"
    )


def passed_lanes(jobs: list[dict[str, Any]], lanes: Iterable[str]) -> set[str]:
    """Return the lanes that ran and of which no job failed or was stopped."""
    passed = set()
    for lane in lanes:
        results = {job["conclusion"] for job in jobs if job["name"].startswith(f"{lane} / ")}
        if "success" in results and results <= {"success", "skipped"}:
            passed.add(lane)
    return passed


def lane_bases(run_id: int, lanes: Iterable[str]) -> dict[str, str]:
    """Return the commit where each lane last passed, in a green run or a red one."""
    green_id, green_sha = last_green(run_id)
    bases = dict.fromkeys(lanes, green_sha)
    listing = f"repos/{github.REPOSITORY}/actions/workflows/{WORKFLOW}/runs?branch=main&event=push"
    red = _retried(github.api, f"{listing}&status=failure&per_page=100")["workflow_runs"]
    for run in sorted(red, key=lambda run: run["id"]):
        if green_id < run["id"] < run_id:
            bases.update(dict.fromkeys(passed_lanes(_jobs(run["id"]), bases), run["head_sha"]))
    return bases


def red_run_details(run_id: int, base: str, head: str) -> str:
    """List a run's failed jobs, and the merges since the last green run, in Markdown."""
    jobs = _jobs(run_id)
    lines = ["Failed jobs:", ""]
    lines += [
        f"- [{job['name']}]({job['html_url']})"
        for job in jobs
        if job["conclusion"] in ("failure", "cancelled", "timed_out")
    ]
    if base:
        commits = _retried(github.api, f"repos/{github.REPOSITORY}/compare/{base}...{head}")[
            "commits"
        ]
        lines += ["", "Merged since the last green run, newest first:", ""]
        lines += [
            f"- {commit['sha'][:9]} {commit['commit']['message'].splitlines()[0]}"
            for commit in reversed(commits[-MERGES_SHOWN:])
        ]
        if len(commits) > MERGES_SHOWN:
            lines.append(f"- and {len(commits) - MERGES_SHOWN} before those")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bases", help="print GitHub step outputs named base and bases")
    details = commands.add_parser("details", help="print a GitHub step output named details")
    details.add_argument("--base", required=True, help="empty when selecting the lanes failed")
    args = parser.parse_args()
    run_id = int(os.environ["GITHUB_RUN_ID"])
    if args.command == "bases":
        print(f"base={last_green(run_id)[1]}")
        print(f"bases={json.dumps(lane_bases(run_id, LANE_PATHS), separators=(',', ':'))}")
        return
    end = uuid.uuid4().hex
    text = red_run_details(run_id, args.base, os.environ["GITHUB_SHA"])
    print(f"details<<{end}\n{text}\n{end}")


if __name__ == "__main__":
    main()
