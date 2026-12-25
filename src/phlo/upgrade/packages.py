"""Upgrade a lakehouse whose services are processes: new packages, and a restart.

Nothing is pulled or built here, so it needs no plan of images and files. It backs
the lakehouse up, installs the newest packages and starts the services with them.
When a step fails, the packages of before come back.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from phlo.logging import get_logger
from phlo.operations.stack_move import StackMoveError, require_uv_project
from phlo.upgrade.engine import UpgradeError

logger = get_logger(__name__)

Report = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class PackageUpgrade:
    """What an upgrade of the packages did."""

    before: str
    after: str
    changed: int
    backup_id: str | None


def upgrade_packages(root: Path, report: Report) -> PackageUpgrade:
    """Install the newest packages the project accepts, and start its services with them."""
    try:
        uv = require_uv_project(root)
    except StackMoveError as exc:
        raise UpgradeError(str(exc), hint=" ".join(exc.suggestions) or None) from exc
    lock = root / "uv.lock"
    kept = lock.read_bytes()
    before = _locked(kept)
    report("Looking for newer packages")
    try:
        _run([uv, "lock", "--upgrade"], root, "uv could not look for newer packages")
    except UpgradeError:
        lock.write_bytes(kept)
        raise
    after = _locked(lock.read_bytes())
    changed = sum(before.get(name) != after.get(name) for name in before.keys() | after.keys())
    if not changed:
        lock.write_bytes(kept)
        return PackageUpgrade(before.get("phlo", ""), after.get("phlo", ""), 0, None)
    try:
        running = _running(root)
        report("Backing up")
        backup = _phlo(root, "backup", "create", "--reason", "upgrade", "--json")
    except UpgradeError:
        lock.write_bytes(kept)
        raise
    backup_id = str(backup["backup_id"])
    try:
        if running:
            report("Stopping the services")
            _phlo(root, "services", "stop")
        report(f"Installing {changed} newer packages")
        _run([uv, "sync"], root, "uv could not install the newer packages")
        if running:
            report("Starting the services")
            _phlo(root, "services", "start", *_named(running))
    except UpgradeError as exc:
        _go_back(root, uv, kept, running, report)
        raise UpgradeError(
            f"{exc} The packages of before are back.",
            hint=f"If the data does not look right, go back with "
            f"`phlo restore {backup_id} --confirm {backup_id}`.",
        ) from exc
    return PackageUpgrade(before.get("phlo", ""), after.get("phlo", ""), changed, backup_id)


def _go_back(root: Path, uv: str, kept: bytes, running: list[str], report: Report) -> None:
    report("That did not work. Putting the packages of before back")
    (root / "uv.lock").write_bytes(kept)
    try:
        _run([uv, "sync", "--frozen"], root, "uv could not put them back")
        if running:
            # Some can run already, with the newer packages.
            _phlo(root, "services", "stop")
            _phlo(root, "services", "start", *_named(running))
    except UpgradeError as exc:
        raise UpgradeError(
            f"The upgrade did not work, and going back stopped too: {exc}",
            hint="Run `uv sync` in the project's folder, then `phlo services start`.",
        ) from exc


def _named(services: list[str]) -> list[str]:
    return [word for name in services for word in ("--service", name)]


def _running(root: Path) -> list[str]:
    found = _phlo(root, "services", "status", "--json")
    return [item["service"] for item in found if item["state"] == "running"]


def _phlo(root: Path, *arguments: str) -> Any:
    """Run a phlo command of the packages that are installed now; its result with ``--json``."""
    said = _run(
        [sys.executable, "-m", "phlo", *arguments], root, f"`phlo {' '.join(arguments)}` failed"
    )
    return json.loads(said)["data"] if "--json" in arguments else None


def _run(command: list[str], root: Path, problem: str) -> str:
    done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        logger.warning("package_upgrade_step_failed", command=command[1:], code=done.returncode)
        lines = [line for line in (done.stderr or done.stdout).splitlines() if line.strip()]
        raise UpgradeError(f"{problem}: {' '.join(lines[-3:])}")
    return done.stdout


def _locked(content: bytes) -> dict[str, str]:
    """Each package's version, with the commit of one that comes from Git."""
    found = {}
    for package in tomllib.loads(content.decode()).get("package", []):
        commit = package.get("source", {}).get("git", "").rpartition("#")[2][:7]
        version = str(package.get("version", ""))
        found[package["name"]] = f"{version} ({commit})" if commit else version
    return found
