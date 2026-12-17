"""Find the program that draws ``phlo monitor``'s screen.

A wheel carries the screen compiled for each platform under ``bin/``. A
checkout of the phlo repository (an editable install) has the Go source
beside this package instead, and the screen is compiled from it on first use
when Go is installed.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

_PACKAGE = Path(__file__).parent
_SOURCE = _PACKAGE.parent.parent / "go"

_ARCH = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class ScreenMissing(RuntimeError):
    """There is no screen for this machine, with what to do about it."""


def target() -> str:
    """This machine's platform, as the wheel names it: ``linux-amd64`` etc."""
    system = sys.platform
    goos = "windows" if system.startswith("win") else "darwin" if system == "darwin" else system
    arch = _ARCH.get(platform.machine().lower())
    if arch is None:
        raise ScreenMissing(f"phlo monitor has no screen for {platform.machine()} machines.")
    return f"{goos}-{arch}"


def _name() -> str:
    return "phlo-monitor.exe" if sys.platform.startswith("win") else "phlo-monitor"


def binary_path() -> Path:
    """The screen for this machine, compiling it from a checkout when needed."""
    shipped = _PACKAGE / "bin" / target() / _name()
    if shipped.is_file():
        return shipped
    if (_SOURCE / "go.mod").is_file():
        return _compile_from_source()
    raise ScreenMissing(
        f"This phlo-monitor was built without its screen for {target()}. "
        "Reinstall phlo from PyPI, or build phlo-monitor with Go installed."
    )


def _compile_from_source() -> Path:
    go = shutil.which("go")
    if go is None:
        raise ScreenMissing(
            "This is a phlo checkout, where the monitor's screen is compiled from source, "
            "and Go is not installed. Install Go (https://go.dev/dl/) and run it again."
        )
    digest = hashlib.sha256()
    for path in sorted(_SOURCE.glob("*")):
        if path.suffix in {".go", ".mod", ".sum"} and not path.name.endswith("_test.go"):
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "phlo-monitor"
    built = cache / digest.hexdigest()[:16] / _name()
    if built.is_file():
        return built
    built.parent.mkdir(parents=True, exist_ok=True)
    print("Compiling the monitor's screen (once per change to its source)…", file=sys.stderr)
    result = subprocess.run(
        [go, "build", "-trimpath", "-o", str(built), "."],
        cwd=_SOURCE,
        env={**os.environ, "CGO_ENABLED": "0"},
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
        raise ScreenMissing("Compiling the monitor's screen failed: " + " ".join(tail))
    return built


__all__ = ["ScreenMissing", "binary_path", "target"]
