#!/usr/bin/env python3
"""Wait until a commit's required check has passed and no other one needs a runner.

Optional lanes run this first, so that they do not take runners from the checks
a merge waits for: the commit's own, those of the merge queue, and those of other
pull requests. A failed required check fails this step too, and the lanes do
not start: the fix brings a new run. After ``--timeout`` minutes they start anyway.

``--release`` waits for a running release instead, however long it takes: until it has
published, main names packages and images that do not exist.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from typing import Any

REQUIRED = "pr / required"
# The workflow that reports it, for pull requests and for the merge queue.
REQUIRED_WORKFLOW = "pr.yml"
# It looks at every push to main, and takes long only when it publishes.
RELEASE_WORKFLOW = "release-promotion.yml"
# A pull request that has just passed takes up to half a minute to enter the queue.
QUIET_SECONDS = 60


def _github(path: str, **fields: str) -> dict[str, Any] | None:
    """Return GitHub's answer, or None when it did not give one."""
    command = ["gh", "api", "-X", "GET", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"]
    for name, value in fields.items():
        command += ["-f", f"{name}={value}"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        print(f"GitHub did not answer; trying again. {result.stderr.strip()}", flush=True)
        return None
    return json.loads(result.stdout)


def required_check_conclusion(sha: str) -> str | None:
    """Return the result of this commit's newest required check once it has completed."""
    answer = _github(f"commits/{sha}/check-runs", check_name=REQUIRED)
    if answer is None:
        return None
    newest = max(answer["check_runs"], key=lambda run: run["id"], default={"status": None})
    return newest["conclusion"] if newest["status"] == "completed" else None


def is_running(workflow: str) -> bool:
    """Whether any run of this workflow has not finished; also when GitHub does not say."""
    for status in ("in_progress", "queued"):
        answer = _github(f"actions/workflows/{workflow}/runs", status=status, per_page="1")
        if answer is None or answer["total_count"]:
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha", nargs="?", help="commit whose required check must pass")
    parser.add_argument("--release", action="store_true", help="wait for a running release")
    parser.add_argument("--timeout", type=float, default=60.0, help="minutes")
    parser.add_argument("--interval", type=float, default=20.0, help="seconds")
    args = parser.parse_args()
    if args.release == bool(args.sha):
        parser.error("give either a commit or --release")
    if args.release:
        while is_running(RELEASE_WORKFLOW):
            time.sleep(args.interval)
        print("No release is running")
        return 0
    deadline = time.monotonic() + args.timeout * 60
    while (conclusion := required_check_conclusion(args.sha)) is None:
        if time.monotonic() >= deadline:
            print(f"::warning::{REQUIRED} has not finished; starting the optional lanes anyway")
            return 0
        time.sleep(args.interval)
    if conclusion != "success":
        print(
            f"::error::{REQUIRED} ended with {conclusion}, so the optional lanes did not start. "
            "A new push starts them; after a re-run that passes, re-run this job."
        )
        return 1
    print(f"{REQUIRED} has passed", flush=True)
    quiet_since = time.monotonic()
    while time.monotonic() - quiet_since < QUIET_SECONDS:
        if time.monotonic() >= deadline:
            print(
                "::warning::Required checks are still running; starting the optional lanes anyway"
            )
            return 0
        time.sleep(args.interval)
        if is_running(REQUIRED_WORKFLOW):
            quiet_since = time.monotonic()
    print("No required checks are running")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
