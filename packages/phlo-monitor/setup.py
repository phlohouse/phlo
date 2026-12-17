"""Build phlo-monitor: compile the screen for every platform into the wheel.

The screen is a Go program (``go/``). A wheel holds one binary for each
platform phlo supports, so installing it needs no Go and no network. Building
a wheel needs Go. Without Go the wheel is built with no screen, so phlo
still installs anywhere (container images build phlo from source), and
``phlo monitor`` there says the screen is missing and how to get it. The
release build checks that the published wheel holds every platform's screen.
An editable install compiles the screen on first use.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

HERE = Path(__file__).parent
TARGETS = (
    ("linux", "amd64"),
    ("linux", "arm64"),
    ("darwin", "amd64"),
    ("darwin", "arm64"),
    ("windows", "amd64"),
    ("windows", "arm64"),
)


def build_screens(out: Path, version: str) -> list[Path]:
    """Compile the screen for every target into ``out/<os>-<arch>/``."""
    go = shutil.which("go")
    if go is None:
        print(
            "phlo-monitor: Go is not installed, so this wheel has no screen and "
            "`phlo monitor` will say so. Install Go (https://go.dev/dl/) to include it."
        )
        return []
    built = []
    for goos, goarch in TARGETS:
        name = "phlo-monitor.exe" if goos == "windows" else "phlo-monitor"
        target = (out / f"{goos}-{goarch}" / name).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "GOOS": goos, "GOARCH": goarch, "CGO_ENABLED": "0"}
        subprocess.run(
            [
                go,
                "build",
                "-trimpath",
                "-ldflags",
                f"-s -w -X main.version={version}",
                "-o",
                str(target),
                ".",
            ],
            cwd=HERE / "go",
            env=env,
            check=True,
        )
        built.append(target)
    return built


class BuildWithScreens(build_py):
    """Add the compiled screens to the package."""

    def run(self) -> None:
        super().run()
        if self.editable_mode:
            # An editable install compiles the screen on first use instead.
            return
        build_screens(
            Path(self.build_lib) / "phlo_monitor" / "bin", self.distribution.get_version()
        )


setup(cmdclass={"build_py": BuildWithScreens})
