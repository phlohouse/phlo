#!/usr/bin/env python3
"""Fold per-change release notes from ``changes/`` into CHANGELOG.md.

Each pull request writes its release note as its own file under ``changes/``
instead of editing a shared ``## [Unreleased]`` section. Parallel pull requests
that all appended to the same lines used to conflict and drop out of the merge
queue; separate files never conflict.

As a ReleaseX transformer (stdin is the workspace plan), this moves every note
into CHANGELOG.md directly under its first line and deletes the note files.
ReleaseX then inserts the generated release section under that same first line,
so the notes land inside the release section that ``release_publish.py`` turns
into the GitHub release body.

``--check`` validates the note files and that CHANGELOG.md's first section has
no hand-written entries.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGES = "changes"
CHANGELOG = "CHANGELOG.md"
SECTIONS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
HEADING = re.compile(r"^### (\w+)\s*$")


class ChangesError(ValueError):
    """A note file or CHANGELOG.md does not follow the release-note format."""


def note_files(root: Path) -> list[Path]:
    folder = root / CHANGES
    return sorted(path for path in folder.glob("*.md") if path.name != "README.md")


def parse_note(path: Path) -> dict[str, list[str]]:
    """Read ``### Section`` headings followed by ``- `` entries (continuations indented)."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        heading = HEADING.match(line)
        if heading:
            if heading[1] not in SECTIONS:
                raise ChangesError(
                    f"{path.name}:{number}: unknown section {heading[1]!r}; use one of "
                    + ", ".join(SECTIONS)
                )
            current = sections.setdefault(heading[1], [])
        elif line.startswith("- "):
            if current is None:
                raise ChangesError(f"{path.name}:{number}: entry before any ### section heading")
            current.append(line)
        elif line.startswith("  ") and current:
            current[-1] += "\n" + line
        elif line.strip():
            raise ChangesError(
                f"{path.name}:{number}: expected '### Section', '- entry' or an indented "
                "continuation line"
            )
    if not any(sections.values()):
        raise ChangesError(f"{path.name}: no entries")
    return sections


def render(notes: list[dict[str, list[str]]]) -> str:
    merged: dict[str, list[str]] = {section: [] for section in SECTIONS}
    for note in notes:
        for section, entries in note.items():
            merged[section].extend(entries)
    blocks = [
        "\n".join([f"#### {section}", *entries]) for section, entries in merged.items() if entries
    ]
    return "\n\n".join(["### Release notes", *blocks])


def split_changelog(text: str) -> tuple[str, str, str]:
    """Return the first line, the hand-written body of the first section, and the rest."""
    first, _, remainder = text.partition("\n")
    following = re.search(r"^## ", remainder, re.MULTILINE)
    body_end = following.start() if following else len(remainder)
    return first, remainder[:body_end], remainder[body_end:]


def check(root: Path) -> list[str]:
    problems = []
    for path in note_files(root):
        try:
            parse_note(path)
        except ChangesError as error:
            problems.append(str(error))
    first, body, _ = split_changelog((root / CHANGELOG).read_text(encoding="utf-8"))
    if first != "## [Unreleased]":
        problems.append(
            f"{CHANGELOG} must start with '## [Unreleased]' (ReleaseX inserts below it)"
        )
    if body.strip():
        problems.append(
            f"{CHANGELOG} has entries under '## [Unreleased]'. Move them to a new file under "
            f"{CHANGES}/ (see {CHANGES}/README.md) so parallel pull requests do not conflict"
        )
    return problems


def fold(root: Path) -> list[str]:
    """Move every note into CHANGELOG.md and delete the note files."""
    paths = note_files(root)
    if not paths:
        return []
    notes = [parse_note(path) for path in paths]
    changelog = root / CHANGELOG
    first, body, rest = split_changelog(changelog.read_text(encoding="utf-8"))
    if body.strip():
        raise ChangesError(f"{CHANGELOG} has hand-written entries under its first section")
    changelog.write_text(f"{first}\n\n{render(notes)}\n\n{rest}", encoding="utf-8")
    for path in paths:
        path.unlink()
    return [CHANGELOG, *(path.relative_to(root).as_posix() for path in paths)]


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate notes and CHANGELOG.md")
    args = parser.parse_args(argv)
    if args.check:
        problems = check(root)
        if problems:
            print("Release note problems:", file=sys.stderr)
            print("\n".join(problems), file=sys.stderr)
            return 1
        print(f"{len(note_files(root))} release note file(s) are valid.")
        return 0
    plan = json.load(sys.stdin)
    if not isinstance(plan, dict) or plan.get("schema_version") != 1:
        raise ValueError("unsupported ReleaseX workspace plan")
    print(json.dumps({"schema_version": 1, "changed_files": sorted(fold(root))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
