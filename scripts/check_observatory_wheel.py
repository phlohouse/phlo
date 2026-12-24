"""Fail when a phlo-observatory wheel lacks the built web server.

A project without containers runs Observatory from its wheel, and one that lacks the server
installs but cannot serve. A release builds the server first, and a build from plain sources,
as an install from GitHub is, builds it on the way (``packages/phlo-observatory/setup.py``).
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

REQUIRED = (
    "phlo_observatory/.output/server/index.mjs",
    "phlo_observatory/.output/THIRD_PARTY_LICENSES.txt",
)
ASSETS = "phlo_observatory/.output/public/"


def missing_files(wheel: Path) -> list[str]:
    """What the web server needs that the wheel does not carry."""
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    missing = [name for name in REQUIRED if name not in names]
    if not any(name.startswith(ASSETS) and name.endswith(".js") for name in names):
        missing.append(f"{ASSETS}**/*.js")
    return missing


def main(argv: list[str] | None = None) -> int:
    """Check the one phlo-observatory wheel in a directory of distributions."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("distributions", type=Path, help="Directory holding the built wheels.")
    args = parser.parse_args(argv)
    wheels = sorted(args.distributions.glob("phlo_observatory-*.whl"))
    if len(wheels) != 1:
        print(f"expected one phlo-observatory wheel in {args.distributions}, found {len(wheels)}")
        return 1
    missing = missing_files(wheels[0])
    if missing:
        print(f"{wheels[0].name} cannot serve Observatory; it lacks: {', '.join(missing)}")
        return 1
    print(f"{wheels[0].name} carries the built web server")
    return 0


if __name__ == "__main__":
    sys.exit(main())
