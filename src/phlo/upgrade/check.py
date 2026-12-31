"""Whether there is a newer phlo for this project, found without working out an upgrade.

uv resolves a copy of the project's packages, so its limits, its indexes and its branch of
phlo count as they do in an upgrade. Nothing in the project changes.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from phlo.config.project import runs_without_containers
from phlo.upgrade.engine import PROJECT_FILES, UpgradeError, subprocess_runner

_SECONDS = 300


def look_for_newer(root: Path) -> dict[str, Any]:
    """The phlo of the project, the newest one it accepts, and whether that is another."""
    uv = shutil.which("uv")
    if uv is None or not all((root / name).is_file() for name in PROJECT_FILES):
        raise UpgradeError(
            "phlo can only look for updates in a project whose packages uv installs",
            hint="Install uv and run `uv sync` in the project.",
        )
    before = _phlo_packages(root)
    if "phlo" not in before:
        raise UpgradeError("uv.lock does not install phlo", hint="Run `uv sync` in the project.")
    with tempfile.TemporaryDirectory() as name:
        copy = Path(name) / root.name
        copy.mkdir()
        for file in PROJECT_FILES:
            shutil.copy2(root / file, copy / file)
        chosen = [part for package in before for part in ("--upgrade-package", package)]
        try:
            done = subprocess_runner([uv, "lock", *chosen], cwd=copy, timeout=_SECONDS)
        except subprocess.TimeoutExpired as exc:
            raise UpgradeError("nobody answered when phlo looked for an update") from exc
        if done.returncode != 0:
            raise UpgradeError(f"looking for an update did not work:\n{done.tail()}")
        after = _phlo_packages(copy)
    # With containers an upgrade goes from release to release, so a commit is no news there.
    commits = runs_without_containers(root)
    newer = {
        package
        for package, (version, commit) in after.items()
        if package in before
        and (version != before[package][0] or (commits and commit != before[package][1]))
    }
    return {
        "now": _named(before["phlo"], commits),
        "newest": _named(after.get("phlo", before["phlo"]), commits),
        "newer": bool(newer),
        "packages": sorted(newer),
    }


def _phlo_packages(root: Path) -> dict[str, tuple[str, str]]:
    """The version and the commit of every phlo package in the lock file."""
    found = {}
    for package in tomllib.loads((root / "uv.lock").read_text("utf-8")).get("package", []):
        name, source = package["name"], package.get("source", {})
        # A package of the project itself is no release, whatever its name.
        if {"editable", "virtual", "directory"} & source.keys():
            continue
        if name == "phlo" or name.startswith("phlo-"):
            commit = source.get("git", "").rpartition("#")[2][:7]
            found[name] = (str(package.get("version", "")), commit)
    return found


def _named(found: tuple[str, str], commits: bool) -> str:
    version, commit = found
    return f"{version} ({commit})" if commit and commits else version


__all__ = ["look_for_newer"]
