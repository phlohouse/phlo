#!/usr/bin/env python3
"""Tell the checks that run on main what to compare with, and report what broke.

``base`` prints the commit of the last green run, so that each run covers every
merge since then: those that no run was started for, and those whose run failed.
``details`` describes a red run for the issue "ci: main is broken".
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from typing import Any

import github_api as github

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


def last_green_commit(run_id: int) -> str:
    """Return the commit of the newest green run before this one.

    Until there is one, everything merged since the first run is unproven, so this is
    the commit before that run's.
    """
    runs = _retried(
        github.api,
        f"repos/{github.REPOSITORY}/actions/workflows/{WORKFLOW}/runs"
        "?branch=main&event=push&per_page=100",
    )["workflow_runs"]
    earlier = [run for run in runs if run["id"] <= run_id]
    if not earlier:
        raise ValueError(f"GitHub does not list run {run_id} of {WORKFLOW}")
    green = [run for run in earlier if run["id"] < run_id and run["conclusion"] == "success"]
    if green:
        return max(green, key=lambda run: run["id"])["head_sha"]
    first = min(earlier, key=lambda run: run["id"])["head_sha"]
    return _retried(github.api, f"repos/{github.REPOSITORY}/commits/{first}")["parents"][0]["sha"]


def red_run_details(run_id: int, base: str, head: str) -> str:
    """List a run's failed jobs, and the merges since the last green run, in Markdown."""
    jobs = _retried(
        github.pages, f"repos/{github.REPOSITORY}/actions/runs/{run_id}/jobs?filter=latest", "jobs"
    )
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
    commands.add_parser("base")
    details = commands.add_parser("details", help="print a GitHub step output named details")
    details.add_argument("--base", required=True, help="empty when selecting the lanes failed")
    args = parser.parse_args()
    run_id = int(os.environ["GITHUB_RUN_ID"])
    if args.command == "base":
        print(last_green_commit(run_id))
        return
    end = uuid.uuid4().hex
    text = red_run_details(run_id, args.base, os.environ["GITHUB_SHA"])
    print(f"details<<{end}\n{text}\n{end}")


if __name__ == "__main__":
    main()
