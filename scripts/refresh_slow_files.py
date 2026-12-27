#!/usr/bin/env python3
"""Refresh ``SLOW_FILES`` in ``scripts/ci_shard.py`` from JUnit XML timings.

Reads one or more pytest JUnit XML reports (from CI shards or local runs),
sums each test file's execution time, and formats the ``SLOW_FILES`` mapping
for files at or above ``--min-seconds`` (default 10 s).
"""

from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_SHARD = ROOT / "scripts/ci_shard.py"
_SLOW_BLOCK = re.compile(r"(SLOW_FILES\s*=\s*\{)(.*?)(\n\})", re.DOTALL)


def _classname_to_file(classname: str, root: Path) -> str | None:
    """Resolve a pytest JUnit ``classname`` to a repository-relative test file path."""
    parts = classname.split(".")
    for end in range(len(parts), 0, -1):
        candidate = "/".join(parts[:end]) + ".py"
        if (root / candidate).is_file():
            return candidate
    return None


def file_durations_from_junit(
    paths: list[Path],
    *,
    root: Path = ROOT,
) -> dict[str, float]:
    """Sum testcase durations per repository-relative test file across JUnit XML files."""
    totals: dict[str, float] = defaultdict(float)
    for path in paths:
        tree = ET.parse(path)
        for case in tree.iter("testcase"):
            classname = case.attrib.get("classname", "")
            raw_time = case.attrib.get("time")
            if not classname or raw_time is None:
                continue
            try:
                seconds = float(raw_time)
            except ValueError:
                continue
            file_path = _classname_to_file(classname, root)
            if file_path is not None:
                totals[file_path] += seconds
    return dict(totals)


def compute_slow_files(
    totals: dict[str, float],
    *,
    min_seconds: float = 10.0,
) -> dict[str, int]:
    """Return sorted ``{file: rounded_seconds}`` for files meeting ``min_seconds``."""
    return {
        name: round(seconds)
        for name, seconds in sorted(totals.items())
        if round(seconds) >= min_seconds
    }


def render_slow_files_block(slow_files: dict[str, int]) -> str:
    """Render the body of the ``SLOW_FILES`` dict literal."""
    if not slow_files:
        return ""
    lines = [f'    "{name}": {seconds},' for name, seconds in sorted(slow_files.items())]
    return "\n" + "\n".join(lines)


def update_ci_shard_source(source: str, slow_files: dict[str, int]) -> str:
    """Replace the ``SLOW_FILES`` dictionary in ``scripts/ci_shard.py`` source text."""
    match = _SLOW_BLOCK.search(source)
    if match is None:
        raise ValueError("Could not locate SLOW_FILES dictionary in scripts/ci_shard.py")
    replacement = f"{match.group(1)}{render_slow_files_block(slow_files)}{match.group(3)}"
    return source[: match.start()] + replacement + source[match.end() :]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("junit_xml", nargs="+", type=Path, help="JUnit XML report paths")
    parser.add_argument("--min-seconds", type=float, default=10.0)
    parser.add_argument("--ci-shard", type=Path, default=CI_SHARD)
    parser.add_argument("--write", action="store_true", help="Write updated SLOW_FILES in place")
    args = parser.parse_args(argv)

    totals = file_durations_from_junit(args.junit_xml, root=ROOT)
    slow_files = compute_slow_files(totals, min_seconds=args.min_seconds)
    source = args.ci_shard.read_text(encoding="utf-8")
    updated = update_ci_shard_source(source, slow_files)

    if args.write:
        args.ci_shard.write_text(updated, encoding="utf-8")
        print(f"Updated {args.ci_shard} with {len(slow_files)} slow file(s).")
        return 0

    for name, seconds in slow_files.items():
        print(f"{seconds:4d}s  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
