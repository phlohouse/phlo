#!/usr/bin/env python3
"""Wait until a pull request's required check has finished, whatever its result.

Optional lanes run this first, so that they do not take runners from the checks
a merge waits for. They run after a failed required check too: a re-run of that
check does not start them again. After ``--timeout`` minutes they start anyway.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time

REQUIRED = "pr / required"


def required_check_finished(sha: str) -> bool:
    """Return whether the newest required check of this commit has completed."""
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
        return False
    runs = json.loads(result.stdout)["check_runs"]
    return bool(runs) and max(runs, key=lambda run: run["id"])["status"] == "completed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha", help="head commit of the pull request")
    parser.add_argument("--timeout", type=float, default=60.0, help="minutes")
    parser.add_argument("--interval", type=float, default=20.0, help="seconds")
    args = parser.parse_args()
    deadline = time.monotonic() + args.timeout * 60
    while not required_check_finished(args.sha):
        if time.monotonic() >= deadline:
            print(f"::warning::{REQUIRED} has not finished; starting the optional lanes anyway")
            return
        time.sleep(args.interval)
    print(f"{REQUIRED} has finished")


if __name__ == "__main__":
    main()
