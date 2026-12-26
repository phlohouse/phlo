"""Publish JUnit execution, slow tests and skip reasons without treating skips as successes."""

from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

SLOW_SECONDS = 1.0
SLOWEST = 20


def summarize(directory: Path) -> str:
    """Summarize each named lane, its slowest tests, and every skip/xfail reason."""
    rows = ["| Suite | Executed | Skipped/xfail | Failed/error |", "|---|---:|---:|---:|"]
    reasons = []
    slow = []
    for path in sorted(directory.rglob("*.xml")):
        cases = ET.parse(path).findall(".//testcase")
        skips = [case for case in cases if case.find("skipped") is not None]
        failures = sum(
            case.find("failure") is not None or case.find("error") is not None for case in cases
        )
        rows.append(f"| {path.name} | {len(cases) - len(skips)} | {len(skips)} | {failures} |")
        for case in cases:
            seconds = float(case.attrib.get("time", 0))
            if seconds > SLOW_SECONDS:
                name = f"{case.attrib.get('classname', '?')}::{case.attrib.get('name', '?')}"
                slow.append((seconds, name))
        for case in skips:
            skipped = case.find("skipped")
            assert skipped is not None
            reason = skipped.attrib.get("message", "unknown reason").replace("\n", " ")
            reasons.append(f"- `{path.name}::{case.attrib.get('name', '?')}`: {reason}")
    slow.sort(reverse=True)
    slowest = [f"- {seconds:.1f} s `{name}`" for seconds, name in slow[:SLOWEST]]
    if slow:
        total = sum(seconds for seconds, _ in slow)
        heading = f"### {len(slow)} tests over {SLOW_SECONDS:g} s took {total:.0f} s; the slowest"
        rows += ["", heading, *slowest]
    return "\n".join([*rows, "", "### Skip and xfail reasons", *reasons]) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(summarize(parser.parse_args().directory), end="")
