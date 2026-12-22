#!/usr/bin/env python3
"""Wait until a pull request's required check has passed.

Optional lanes run this first, so that they do not take runners from the checks
a merge waits for. A failed required check fails this step too, and the lanes do
not start: the fix brings a new run. After ``--timeout`` minutes they start anyway.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time

REQUIRED = "pr / required"


def required_check_conclusion(sha: str) -> str | None:
    """Return the result of this commit's newest required check once it has completed."""
    result = subprocess.run(
        [
            "gh",
            "api",
            "-X",
            "GET",
            f"repos/{os.environ['GITHUB_REPOSITORY']}/commits/{sha}/check-runs",
            "-f",
            f"check_name={REQUIRED}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        print(f"GitHub did not answer; trying again. {result.stderr.strip()}", flush=True)
        return None
    runs = json.loads(result.stdout)["check_runs"]
    newest = max(runs, key=lambda run: run["id"], default={"status": None})
    return newest["conclusion"] if newest["status"] == "completed" else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha", help="head commit of the pull request")
    parser.add_argument("--timeout", type=float, default=60.0, help="minutes")
    parser.add_argument("--interval", type=float, default=20.0, help="seconds")
    args = parser.parse_args()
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
    print(f"{REQUIRED} has passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
