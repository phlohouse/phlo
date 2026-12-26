"""Build phlo-monitor, with or without its compiled screen.

The screen is a Go program (``go/``). Installing phlo never needs Go: a wheel
built from source records which source it came from, and ``phlo monitor``
downloads that source's published screen on first use (see
``phlo_monitor/screen.py``).

Release builds set ``PHLO_MONITOR_COMPILE_SCREENS=1``. The wheel then carries
the screen for every platform phlo supports, and the build fails when one
cannot be compiled.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

HERE = Path(__file__).parent
SOURCE = HERE / "go"
TARGETS = (
    ("linux", "amd64"),
    ("linux", "arm64"),
    ("darwin", "amd64"),
    ("darwin", "arm64"),
    ("windows", "amd64"),
    ("windows", "arm64"),
)

# Loaded by path: importing the package would need phlo, which is not here yet.
_SPEC = importlib.util.spec_from_file_location(
    "_phlo_monitor_screen", HERE / "src" / "phlo_monitor" / "screen.py"
)
assert _SPEC is not None and _SPEC.loader is not None
screen = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(screen)


def build_screens(out: Path, version: str) -> None:
    """Compile the screen for every target into ``out/<os>-<arch>/``."""
    go = shutil.which("go")
    if go is None:
        raise SystemExit("PHLO_MONITOR_COMPILE_SCREENS is set, and Go is not installed.")
    for goos, goarch in TARGETS:
        name = "phlo-monitor.exe" if goos == "windows" else "phlo-monitor"
        target = (out / f"{goos}-{goarch}" / name).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        command, env = screen.go_command(
            go, target, f"-s -w -X main.version={version}", GOOS=goos, GOARCH=goarch
        )
        subprocess.run(command, cwd=SOURCE, env=env, check=True)


class BuildWithScreens(build_py):
    """Add the compiled screens, or the name of their source, to the package."""

    def run(self) -> None:
        super().run()
        if self.editable_mode:
            # An editable install reads the source beside it instead.
            return
        package = Path(self.build_lib) / "phlo_monitor"
        # An earlier build in this folder may have left screens of other source.
        shutil.rmtree(package / "bin", ignore_errors=True)
        (package / screen.SOURCE_DIGEST_FILE).write_text(
            screen.source_digest(SOURCE) + "\n", encoding="utf-8"
        )
        if os.environ.get("PHLO_MONITOR_COMPILE_SCREENS") == "1":
            build_screens(package / "bin", self.distribution.get_version())


setup(cmdclass={"build_py": BuildWithScreens})
