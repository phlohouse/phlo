#!/usr/bin/env python3
"""Fail when a unit-lane JUnit XML report contains a test over the duration budget."""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def _load_allowlist(path: Path | None) -> set[str]:
    if path is None:
        return set()
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }


def find_slow_tests(
    junit_paths: list[Path],
    *,
    max_seconds: float = 5.0,
    allowlist: set[str] | None = None,
) -> list[tuple[float, str]]:
    """Return ``(seconds, node_label)`` for tests strictly exceeding ``max_seconds``."""
    allowed = allowlist or set()
    offenders: list[tuple[float, str]] = []
    for path in junit_paths:
        tree = ET.parse(path)
        for case in tree.iter("testcase"):
            raw_time = case.attrib.get("time")
            if raw_time is None:
                continue
            try:
                seconds = float(raw_time)
            except ValueError:
                continue
            if seconds <= max_seconds:
                continue
            classname = case.attrib.get("classname", "")
            name = case.attrib.get("name", "")
            label = f"{classname}::{name}" if classname else name
            if label not in allowed:
                offenders.append((seconds, label))
    return sorted(offenders, reverse=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("junit_xml", nargs="+", type=Path, help="JUnit XML report paths")
    parser.add_argument("--max-seconds", type=float, default=5.0)
    parser.add_argument(
        "--allowlist",
        type=Path,
        default=None,
        help="Optional newline-separated file of fully qualified classname::name labels to allow",
    )
    parser.add_argument(
        "--warn",
        action="store_true",
        help="Emit GitHub Actions ::warning annotations, ignore missing reports, and exit 0",
    )
    args = parser.parse_args(argv)

    junit_paths = [p for p in args.junit_xml if p.is_file()] if args.warn else args.junit_xml
    if args.warn and not junit_paths:
        return 0

    offenders = find_slow_tests(
        junit_paths,
        max_seconds=args.max_seconds,
        allowlist=_load_allowlist(args.allowlist),
    )
    if offenders:
        if args.warn:
            for seconds, label in offenders:
                print(f"::warning::Slow test ({seconds:.2f}s > {args.max_seconds:.1f}s): {label}")
            return 0
        print(
            f"Found {len(offenders)} test(s) exceeding {args.max_seconds:.1f}s:",
            file=sys.stderr,
        )
        for seconds, label in offenders:
            print(f"  {seconds:6.2f}s  {label}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
