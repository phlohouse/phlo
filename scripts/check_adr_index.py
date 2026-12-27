"""Check the ADR records and render their index table for the docs site.

The table is generated from the records, not committed: parallel pull requests
that each add an ADR used to collide on the same last rows of a committed table
and its sidebar list, which knocked them out of the merge queue. The committed
index keeps only the prose; ``--write`` fills in the table when the docs are
built.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ROOT / "docs/architecture/decisions"
INDEX = DECISIONS / "index.md"
RECORD = "[0-9][0-9][0-9][0-9]-*.md"
STATUS = re.compile(r"\b(Accepted|Proposed|Rejected|Superseded|Deprecated)\b", re.IGNORECASE)
TABLE_MARKER = "<!-- adr-table -->"


def status_text(text: str) -> str | None:
    inline = re.search(r"^- \*\*Status:\*\*\s*(.+)$", text, re.MULTILINE)
    if inline:
        return inline.group(1)
    lines = text.splitlines()
    try:
        start = next(index for index, line in enumerate(lines) if line == "## Status") + 1
    except StopIteration:
        return None
    status_lines = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        status_lines.append(line)
    return " ".join(status_lines)


def record_status(path: Path) -> str | None:
    text = status_text(path.read_text())
    match = STATUS.search(text) if text else None
    return match.group(1).title() if match else None


def index_status(path: Path) -> str | None:
    """The status as the index shows it, with historical and partial supersession noted."""
    status = record_status(path)
    text = status_text(path.read_text()) or ""
    if status == "Accepted" and re.search(r"\bhistorical\b", text, re.IGNORECASE):
        return "Accepted (historical)"
    if status == "Accepted" and re.search(r"\bsuperseded\b", text, re.IGNORECASE):
        return "Accepted, superseded in part"
    return status


def record_title(path: Path) -> str:
    return next(
        (line[2:].strip() for line in path.read_text().splitlines() if line.startswith("# ")),
        path.stem,
    )


def records() -> list[Path]:
    return sorted(DECISIONS.glob(RECORD))


def failures() -> list[str]:
    problems: list[str] = []
    by_number: dict[str, list[str]] = {}
    for path in records():
        by_number.setdefault(path.stem[:4], []).append(path.name)
        if record_status(path) is None:
            problems.append(f"ADR {path.stem[:4]} has no recognised status")
    for number, names in sorted(by_number.items()):
        if len(names) > 1:
            problems.append(
                f"ADR number {number} is used by {', '.join(names)}; renumber the newer record"
            )
    if TABLE_MARKER not in INDEX.read_text():
        problems.append(f"{INDEX.name} has no {TABLE_MARKER} line for the generated table")
    return problems


def table() -> str:
    rows = [
        f"| [{path.stem[:4]}]({path.name}) | {record_title(path)} | {index_status(path)} |"
        for path in records()
    ]
    return "\n".join(["| ADR | Title | Status |", "| --- | --- | --- |", *rows])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="replace the table marker in the index with the generated table (the website's build only)",
    )
    args = parser.parse_args(argv)
    problems = failures()
    if problems:
        print("ADR record problems:", file=sys.stderr)
        print("\n".join(problems), file=sys.stderr)
        return 1
    if args.write:
        INDEX.write_text(INDEX.read_text().replace(TABLE_MARKER, table()))
        print(f"Wrote the ADR table for {len(records())} records to {INDEX}.")
        return 0
    print(f"ADR records have unique numbers and recognised statuses ({len(records())} records).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
