#!/usr/bin/env python3
"""Reject commits that carry a coding tool's identity or attribution.

Every commit in a pull request must be authored and committed by a person, and
its message must not carry tool attribution: co-author trailers, session links
or "Generated with" lines. GitHub folds each branch commit author into the
squash commit as a Co-authored-by trailer, so one stray merge commit made under
a tool's default git identity puts that tool on main.

Usage: check_commit_identity.py BASE HEAD   (checks BASE..HEAD; BASE is the newest main)
       check_commit_identity.py --message-file PATH
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

# "cursor" alone is no tool here: phlo reads databases, which have cursors too.
TOOL = r"(\bclaude\b|anthropic|cursor ?agent|@cursor\.com|\bcursor <|\bcopilot\b|\bcodex\b)"
TOOL_IDENTITY = re.compile(TOOL, re.IGNORECASE)
ATTRIBUTION = re.compile(
    rf"^co-authored-by:(.*{TOOL}|\s*cursor\b)"
    r"|claude\.(ai|com)/"
    r"|(generated|made|created) (with|by) \[?((github|openai|anthropic) )?"
    r"(claude\b|copilot\b|codex\b|cursor(?=\s*($|[\[\]().,])))"
    r"|^claude-session:",
    re.IGNORECASE | re.MULTILINE,
)
SEPARATOR = "\x1e"
FIELD = "\x1f"


def problems(sha: str, author: str, committer: str, message: str) -> list[str]:
    """Describe what is wrong with one commit, if anything."""
    found = [
        f"{sha[:10]}: {role} is {who}"
        for role, who in (("author", author), ("committer", committer))
        if TOOL_IDENTITY.search(who)
    ]
    found += [
        f"{sha[:10]}: message has {line.strip()!r}"
        for line in message.splitlines()
        if ATTRIBUTION.search(line.strip())
    ]
    return found


def commits(base: str, head: str) -> list[tuple[str, str, str, str]]:
    """Read every commit in base..head."""
    log = subprocess.run(
        [
            "git",
            "log",
            f"--format=%H{FIELD}%an <%ae>{FIELD}%cn <%ce>{FIELD}%B{SEPARATOR}",
            f"{base}..{head}",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    entries = [entry.strip("\n") for entry in log.split(SEPARATOR) if entry.strip()]
    rows = []
    for entry in entries:
        sha, author, committer, message = entry.split(FIELD, 3)
        rows.append((sha, author, committer, message))
    return rows


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--message-file":
        found = problems("message", "", "", Path(argv[1]).read_text(encoding="utf-8"))
    elif len(argv) == 2:
        found = [problem for commit in commits(*argv) for problem in problems(*commit)]
    else:
        print(__doc__)
        return 2
    if found:
        print("Commits must not carry a coding tool's identity or attribution:")
        print("\n".join(f"  {problem}" for problem in found))
        print(
            "Set git user.name/user.email to a person and drop the trailers, then rewrite the branch."
        )
        return 1
    print("Commit identities and messages are clean.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
