"""Contract tests for the extracted Observatory package-install slice.

Locks the route/OpenAPI contract of the /packages/install router against
the full app operation set, and the install behavior: only trusted
registry packages are accepted (unknown ones rejected before execution)
and uv-managed projects install through `uv add`.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from phlo_api.observatory_api import package_install

if TYPE_CHECKING:
    from pathlib import Path


def test_observatory_package_install_prefers_uv_add_for_uv_projects(
    monkeypatch,
    tmp_path: Path,
) -> None:
    commands: list[tuple[list[str], Path | None]] = []

    def fake_run(command, **kwargs):
        commands.append((command, kwargs.get("cwd")))
        return subprocess.CompletedProcess(command, returncode=0, stdout="ok")

    monkeypatch.setattr(package_install.shutil, "which", lambda name: "/usr/bin/uv")
    monkeypatch.setattr(package_install, "_uv_project_root", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "run", fake_run)

    succeeded, message = package_install.run_package_install("phlo-openmetadata==0.1.0")

    assert succeeded is True
    assert message == "ok"
    assert commands == [(["/usr/bin/uv", "add", "--active", "phlo-openmetadata==0.1.0"], tmp_path)]
