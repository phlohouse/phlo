"""Fail when a phlo-monitor wheel lacks the screen for any platform.

A phlo-monitor wheel built from source downloads its screen on first use.
Released wheels carry it instead (``PHLO_MONITOR_COMPILE_SCREENS=1``), so a
wheel missing a platform's screen there is a broken build, not a choice.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

PLATFORMS = (
    "linux-amd64",
    "linux-arm64",
    "darwin-amd64",
    "darwin-arm64",
    "windows-amd64",
    "windows-arm64",
)


def missing_screens(wheel: Path) -> list[str]:
    """The platforms whose screen the wheel does not carry as an executable file."""
    with zipfile.ZipFile(wheel) as archive:
        modes = {info.filename: info.external_attr >> 16 for info in archive.infolist()}
    missing = []
    for platform in PLATFORMS:
        name = "phlo-monitor.exe" if platform.startswith("windows") else "phlo-monitor"
        mode = modes.get(f"phlo_monitor/bin/{platform}/{name}")
        if mode is None or not mode & 0o111:
            missing.append(platform)
    return missing


def main(argv: list[str] | None = None) -> int:
    """Check the one phlo-monitor wheel in a directory of distributions."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("distributions", type=Path, help="Directory holding the built wheels.")
    args = parser.parse_args(argv)
    wheels = sorted(args.distributions.glob("phlo_monitor-*.whl"))
    if len(wheels) != 1:
        print(f"expected one phlo-monitor wheel in {args.distributions}, found {len(wheels)}")
        return 1
    missing = missing_screens(wheels[0])
    if missing:
        print(f"{wheels[0].name} has no screen for: {', '.join(missing)}")
        return 1
    print(f"{wheels[0].name} carries the screen for {len(PLATFORMS)} platforms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
