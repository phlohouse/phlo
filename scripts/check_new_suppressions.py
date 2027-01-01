#!/usr/bin/env python3
"""Inventory newly added suppressions and real sleeps in tests, and require a nearby reason."""

from __future__ import annotations

import argparse
import ast
import contextlib
import io
import re
import subprocess
import tokenize
from pathlib import Path

SUPPRESSION = re.compile(
    r"#\s*(?:noqa\b|type:\s*ignore\b|ty:\s*ignore\b|nosec\b|pragma:\s*no cover\b|fmt:\s*skip\b)"
    r"|\bpytest\.skip\s*\(|@pytest\.mark\.skip\b"
    r"|#\s*ast-grep-ignore\b"
    r"|eslint-disable|@ts-ignore\b|@ts-expect-error\b|@ts-nocheck\b"
)
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
REASON = re.compile(r"(?:#|//|/\*|\*|ast-grep-ignore:.*,)\s*reason:\s*\S", re.IGNORECASE)


def python_suppressions(text: str) -> tuple[set[int], set[int]]:
    """Locate comments and real skip syntax, excluding strings used as test fixtures."""
    comments = {
        token.start[0]
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.COMMENT
    }
    skips = {
        node.lineno
        for node in ast.walk(ast.parse(text))
        if (isinstance(node, ast.Call) and ast.unparse(node.func) == "pytest.skip")
        or (isinstance(node, ast.Attribute) and ast.unparse(node) == "pytest.mark.skip")
    }
    return comments, skips


def real_sleeps(text: str) -> set[int]:
    """Locate calls that wait on the real clock; ``sleep(0)`` only gives up its turn."""
    nodes = list(ast.walk(ast.parse(text)))
    names = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            names |= {
                f"{alias.asname or alias.name}.sleep"
                for alias in node.names
                if alias.name in {"time", "asyncio"}
            }
        elif isinstance(node, ast.ImportFrom) and node.module in {"time", "asyncio"}:
            names |= {alias.asname or alias.name for alias in node.names if alias.name == "sleep"}
    return {
        node.lineno
        for node in nodes
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) in names
        and not (node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0)
    }


def added_suppressions(diff: str, root: Path) -> list[str]:
    """Report additions with no reason on the same or immediately preceding line."""
    inventory: list[str] = []
    violations: list[str] = []
    path = ""
    lines: list[str] = []
    comments: set[int] = set()
    skips: set[int] = set()
    line_no = 0
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:].rstrip("\t")  # git ends a path with a space in it with a tab
            file = root / path
            lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
            comments = set()
            skips = set()
            if path.endswith(".py"):
                with contextlib.suppress(tokenize.TokenError):
                    comments, skips = python_suppressions("\n".join(lines))
                if (
                    file.name.startswith("test_")
                    or file.name == "conftest.py"
                    or "tests" in Path(path).parts
                ):
                    skips |= real_sleeps("\n".join(lines))
        elif match := HUNK.match(line):
            line_no = int(match[1])
        elif line.startswith("+") and not line.startswith("+++"):
            is_comment = not path.endswith(".py") or line_no in comments
            if (is_comment and SUPPRESSION.search(line[1:])) or line_no in skips:
                label = f"{path}:{line_no}: {line[1:].strip()}"
                inventory.append(label)
                previous = lines[line_no - 2] if 1 < line_no <= len(lines) else ""
                if not REASON.search(line[1:]) and not REASON.search(previous):
                    violations.append(label)
            line_no += 1
        elif line.startswith(" "):
            line_no += 1
    for entry in inventory:
        print(entry)
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", help="defaults to the working tree")
    args = parser.parse_args()
    diff = subprocess.check_output(
        [
            "git",
            "diff",
            "--unified=0",
            "--no-ext-diff",
            args.base,
            *filter(None, [args.head]),
            "--",
        ],
        text=True,
    )
    if not args.head:
        # git diff leaves out files that were never added.
        new = subprocess.check_output(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"], text=True
        )
        for path in filter(None, new.split("\0")):
            command = [
                "git",
                "diff",
                "--unified=0",
                "--no-ext-diff",
                "--no-index",
                "/dev/null",
                path,
            ]
            diff += subprocess.run(command, stdout=subprocess.PIPE, text=True, check=False).stdout
    violations = added_suppressions(diff, Path.cwd())
    if violations:
        print(
            f"{len(violations)} new suppression(s) or test sleep(s) lack an adjacent reason comment"
        )
        print("A test that sleeps is slow and flaky: wait for an event, or pass in a clock.")
        return 1
    print("New suppression inventory checked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
