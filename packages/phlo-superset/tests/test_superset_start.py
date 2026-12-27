"""The script that starts Superset, with stand-ins for the programs that it calls."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

import phlo_superset

SCRIPT = Path(phlo_superset.__file__).parent / "container" / "start.sh"


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a shell")
def test_the_driver_for_trino_goes_when_the_project_leaves_trino(tmp_path: Path) -> None:
    drivers, programs = tmp_path / "home" / "drivers", tmp_path / "bin"
    programs.mkdir()
    script = tmp_path / "start.sh"
    script.write_text(SCRIPT.read_text().replace("/app/superset_home", str(tmp_path / "home")))
    # Like the real one, it fails without a package to install.
    (programs / "uv").write_text(f'#!/bin/sh\ntest $# -gt 8 && mkdir -p "{drivers}"\n')
    (programs / "superset").write_text(f'#!/bin/sh\necho "$1" >>"{tmp_path}/called"\n')
    for program in programs.iterdir():
        program.chmod(0o755)

    def start(packages: str) -> list[str]:
        (tmp_path / "called").unlink(missing_ok=True)
        environment = {
            "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
            "SUPERSET_PYTHON_DRIVER": packages,
        }
        subprocess.run(["sh", str(script)], env=environment, check=True)
        return (tmp_path / "called").read_text().split()

    assert start("")[-1] == "run" and not drivers.exists()
    assert start("trino==1 sqlalchemy-trino==2")[-1] == "run"
    assert (drivers / ".phlo-pins").read_text() == "trino==1 sqlalchemy-trino==2\n"
    assert start("")[-1] == "run" and not drivers.exists()
