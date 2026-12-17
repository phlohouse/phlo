#!/usr/bin/env python3
"""Fail when a workspace package's licence drifts from phlo's.

phlo is AGPL-3.0-or-later. Every package under ``packages/`` ships under the
same licence, declares it as an SPDX expression, and carries a byte-for-byte
copy of the root ``LICENSE`` in its wheel. A package that bundles third-party
code under another licence adds that licence to its expression with ``AND``
and lists the third party's notice in ``license-files``.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LICENCE = "AGPL-3.0-or-later"


def problems(root: Path = ROOT) -> list[str]:
    """Return one message per package whose licence does not match the root's."""
    found: list[str] = []
    with (root / "pyproject.toml").open("rb") as handle:
        root_licence = tomllib.load(handle)["project"].get("license")
    if root_licence != LICENCE:
        found.append(f"pyproject.toml: license is {root_licence!r}, expected {LICENCE!r}")
    licence_text = (root / "LICENSE").read_bytes()
    for pyproject in sorted((root / "packages").glob("*/pyproject.toml")):
        package = pyproject.parent
        name = package.name
        with pyproject.open("rb") as handle:
            project = tomllib.load(handle)["project"]
        licence = project.get("license")
        if not isinstance(licence, str):
            found.append(f"{name}: license must be an SPDX string, found {licence!r}")
            continue
        terms = [term.strip() for term in licence.split(" AND ")]
        if terms[0] != LICENCE:
            found.append(f"{name}: license is {licence!r}, expected {LICENCE!r} first")
        files = project.get("license-files", [])
        if "LICENSE" not in files:
            found.append(f"{name}: license-files must list LICENSE")
        if len(terms) > 1 and len(files) < 2:
            found.append(
                f"{name}: {licence!r} bundles other code; list its notice in license-files"
            )
        for listed in files:
            if not (package / listed).is_file():
                found.append(f"{name}: license-files entry {listed!r} does not exist")
        copy = package / "LICENSE"
        if copy.is_file() and copy.read_bytes() != licence_text:
            found.append(f"{name}: LICENSE differs from the root LICENSE")
    return found


def main() -> int:
    found = problems()
    for problem in found:
        print(problem, file=sys.stderr)
    if found:
        print(
            f"{len(found)} licence problem(s). Packages ship under {LICENCE} with a copy "
            "of the root LICENSE.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
