"""Building phlo-monitor from source, as an install from GitHub does."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from phlo_monitor.screen import source_digest

PACKAGE = Path(__file__).resolve().parents[1]


def _build(tmp_path: Path, **environ: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    out = tmp_path / "lib"
    out.mkdir()
    go = tmp_path / "tools" / "go"
    go.parent.mkdir()
    go.write_text("#!/bin/sh\necho 'go: cannot find GOROOT directory' >&2\nexit 2\n")
    go.chmod(0o755)
    path = f"{go.parent}{os.pathsep}{os.environ['PATH']}"
    result = subprocess.run(
        [
            *(sys.executable, "setup.py", "-q"),
            *("egg_info", "--egg-base", str(tmp_path)),
            *("build", "--build-base", str(tmp_path / "build"), "--build-lib", str(out)),
        ],
        cwd=PACKAGE,
        env={**os.environ, "PATH": path, **environ},
        capture_output=True,
        text=True,
        check=False,
    )
    return result, out / "phlo_monitor"


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the fake go is a shell script")
def test_a_broken_go_does_not_stop_an_install(tmp_path: Path) -> None:
    result, package = _build(tmp_path, PHLO_MONITOR_COMPILE_SCREENS="")
    assert result.returncode == 0, result.stderr
    assert (package / "screen-source").read_text().strip() == source_digest(PACKAGE / "go")
    assert not (package / "bin").exists()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the fake go is a shell script")
def test_a_release_build_fails_when_go_does(tmp_path: Path) -> None:
    result, _ = _build(tmp_path, PHLO_MONITOR_COMPILE_SCREENS="1")
    assert result.returncode != 0
    assert "cannot find GOROOT" in result.stderr
