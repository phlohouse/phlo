#!/usr/bin/env python3
"""Tell a macOS run that GitHub had no Mac for apart from one that failed, and ask again.

GitHub cancels a job that waits 15 minutes for a hosted macOS runner. ``rerun`` asks
again for those jobs of the latest runs on main, back to one of all jobs, and leaves a
run with a failure alone.
``outcome`` prints what a run says about phlo: green, red, or none while jobs are missing.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from typing import Any

WORKFLOW = "macos.yml"
# The jobs that run on a Mac are named so in the workflow.
PREFIX = "macos / "


def github(*args: str) -> Any:
    """Return the JSON answer of one GitHub API call."""
    answer = subprocess.run(["gh", "api", *args], check=True, stdout=subprocess.PIPE, text=True)
    return json.loads(answer.stdout or "null")


def outcome(jobs: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """Return green, red or none, and the jobs that no runner picked up."""
    # A run by hand can leave jobs out.
    mac = [job for job in jobs if job["name"].startswith(PREFIX) and job["conclusion"] != "skipped"]
    bad = [job for job in mac if job["conclusion"] != "success"]
    missing = [
        job["name"] for job in bad if job["conclusion"] == "cancelled" and not job["runner_name"]
    ]
    if not mac or len(missing) < len(bad):
        return "red", missing
    return ("none" if missing else "green"), missing


def _left_out(job: dict[str, Any]) -> bool:
    return job["name"].startswith(PREFIX) and job["conclusion"] == "skipped"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["outcome", "rerun"])
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--run", default=os.environ.get("GITHUB_RUN_ID"), help="for outcome")
    args = parser.parse_args()
    api = f"repos/{args.repository}/actions"
    if args.command == "outcome":
        print(outcome(github(f"{api}/runs/{args.run}/jobs?per_page=100")["jobs"])[0])
        return
    runs = github(f"{api}/workflows/{WORKFLOW}/runs?branch=main&per_page=10")["workflow_runs"]
    for run in runs:
        if run["status"] != "completed":
            print(f"Not finished yet: {run['html_url']}.")
            return
        jobs = github(f"{api}/runs/{run['id']}/jobs?per_page=100")["jobs"]
        state, missing = outcome(jobs)
        if state == "none":
            print(f"No Mac was free for {', '.join(missing)} in {run['html_url']}. Asking again.")
            github("-X", "POST", f"{api}/runs/{run['id']}/rerun-failed-jobs")
        else:
            print(f"Nothing to ask for again: {run['html_url']} is {state}.")
        # A run by hand of some jobs must not hide the last run of all of them.
        if not any(_left_out(job) for job in jobs):
            return


if __name__ == "__main__":
    main()
