"""Upgrade a lakehouse whose services are processes: new packages, and a restart.

Nothing is pulled or built here, so its plan is only a list of packages, with what is
new in phlo. The upgrade backs the lakehouse up, installs those packages and starts the
services with them. When a step fails, the packages of before come back.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from phlo.hostjobs import steps
from phlo.logging import get_logger
from phlo.operations.stack_move import StackMoveError, require_uv_project
from phlo.upgrade.engine import NEWEST_COMMIT_FROM_GIT, UPGRADES_DIR, UpgradeError
from phlo.upgrade.whats_new import whats_new

logger = get_logger(__name__)

Report = Callable[[str], None]

_PLANNED = f"{UPGRADES_DIR}/packages"
# Not plan.json, which marks an upgrade with containers.
_PLAN = "newer.json"


@dataclass(frozen=True, slots=True)
class PackageUpgrade:
    """What an upgrade of the packages did."""

    before: str
    after: str
    changed: int
    backup_id: str | None


def plan_packages(root: Path, report: Report) -> dict[str, Any] | None:
    """The newer packages the project accepts and what is new in phlo, or None if there are none.

    It installs nothing. The upgrade can then put in exactly these packages.
    """
    uv = _uv(root)
    folder = root / _PLANNED
    shutil.rmtree(folder, ignore_errors=True)
    kept = (root / "uv.lock").read_bytes()
    try:
        newest = _newest(root, uv, report)
    finally:
        (root / "uv.lock").write_bytes(kept)
    before, after = _locked(kept), _locked(newest)
    moves = [
        {"name": name, "before": before.get(name), "after": after.get(name)}
        for name in sorted(before.keys() | after.keys())
        if before.get(name) != after.get(name)
    ]
    if not moves:
        return None
    steps.step("Read what is new")
    report("Reading what is new")
    inputs = _inputs(root)
    plan = {
        "token": hashlib.sha256(json.dumps(inputs).encode() + newest).hexdigest()[:16],
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "from": before.get("phlo", ""),
        "to": after.get("phlo", ""),
        "packages": moves,
        "whats_new": whats_new(kept, newest),
    }
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    (folder / "uv.lock").write_bytes(newest)
    (folder / _PLAN).write_text(json.dumps({"plan": plan, "inputs": inputs}), encoding="utf-8")
    return plan


def planned_packages(root: Path) -> dict[str, Any] | None:
    """The newest plan, if it still fits the project."""
    try:
        saved = json.loads((root / _PLANNED / _PLAN).read_text(encoding="utf-8"))
        return saved["plan"] if saved["inputs"] == _inputs(root) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def installed_phlo(root: Path) -> str | None:
    """The phlo that the project's lock file installs, with its commit if it has one."""
    try:
        return _locked((root / "uv.lock").read_bytes()).get("phlo")
    except (OSError, ValueError):
        return None


def _inputs(root: Path) -> dict[str, str]:
    """What the plan was made from. Someone who changes these needs a new one."""
    return {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ("pyproject.toml", "uv.lock")
    }


def _uv(root: Path) -> str:
    try:
        return require_uv_project(root)
    except StackMoveError as exc:
        raise UpgradeError(str(exc), hint=" ".join(exc.suggestions) or None) from exc


def _newest(root: Path, uv: str, report: Report) -> bytes:
    """The lock file with the newest packages. It is in the project afterwards."""
    steps.step("Look for newer packages")
    report("Looking for newer packages")
    _run([uv, "lock", "--upgrade"], root, "Looking for newer packages did not work")
    return (root / "uv.lock").read_bytes()


def _as_planned(root: Path, token: str) -> bytes:
    plan = planned_packages(root)
    if plan is None or plan["token"] != token:
        raise UpgradeError(
            "The project's packages changed, or someone looked again, after this was shown.",
            hint="Run `phlo upgrade plan` to see what an upgrade changes now.",
        )
    return (root / _PLANNED / "uv.lock").read_bytes()


def upgrade_packages(root: Path, report: Report, token: str | None = None) -> PackageUpgrade:
    """Install the planned packages, or the newest, and start the project's services with them."""
    uv = _uv(root)
    lock = root / "uv.lock"
    kept = lock.read_bytes()
    before = _locked(kept)
    try:
        if token:
            lock.write_bytes(_as_planned(root, token))
        else:
            _newest(root, uv, report)
    except (UpgradeError, KeyboardInterrupt):
        lock.write_bytes(kept)
        raise
    after = _locked(lock.read_bytes())
    changed = sum(before.get(name) != after.get(name) for name in before.keys() | after.keys())
    if not changed:
        lock.write_bytes(kept)
        return PackageUpgrade(before.get("phlo", ""), after.get("phlo", ""), 0, None)
    running: list[str] = []
    try:
        running = _running(root)
        steps.coming(
            [
                "Back up the lakehouse",
                "Install the new packages",
                *(["Start the services"] if running else []),
            ]
        )
        steps.step("Back up the lakehouse")
        report("Backing up")
        # It leaves the services stopped. Started in between, a schedule could load what
        # the backup does not hold.
        backup = _phlo(root, "backup", "create", "--reason", "upgrade", "--leave-stopped", "--json")
        steps.no_way_back()
    except (UpgradeError, KeyboardInterrupt):
        lock.write_bytes(kept)
        _start_stopped(root, running, report)
        raise
    backup_id = str(backup["backup_id"])
    try:
        steps.step("Install the new packages")
        report(f"Installing {changed} newer packages")
        _run([uv, "sync"], root, "uv could not install the newer packages")
        if running:
            steps.step("Start the services")
            report("Starting the services")
            _phlo(root, "services", "start", *_named(running))
    except UpgradeError as exc:
        steps.went_wrong()
        _go_back(root, uv, kept, running, report)
        raise UpgradeError(
            f"{exc}\nThe packages of before are back.",
            hint=f"If the data does not look right, go back with "
            f"`phlo restore {backup_id} --confirm {backup_id}`.",
        ) from exc
    return PackageUpgrade(before.get("phlo", ""), after.get("phlo", ""), changed, backup_id)


def _start_stopped(root: Path, wanted: list[str], report: Report) -> None:
    """Start what ran before a backup that was made and then failed its check or its upload."""
    if not wanted:
        return
    now = _running(root)
    if stopped := [name for name in wanted if name not in now]:
        report("Starting the services again")
        _phlo(root, "services", "start", *_named(stopped))


def _go_back(root: Path, uv: str, kept: bytes, running: list[str], report: Report) -> None:
    steps.step("Put the packages of before back")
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
    steps.worked()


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
    code, out, error = _finished(command, root)
    if code != 0:
        logger.warning("package_upgrade_step_failed", command=command[1:], code=code)
        raise UpgradeError(f"{problem}: {_said(error or out)}")
    return out


def _said(output: str) -> str:
    """What a command says went wrong: all of phlo's own message, or the last lines of another."""
    lines = [line for line in output.splitlines() if line.strip()]
    starts = [number for number, line in enumerate(lines) if line.startswith("Error: ")]
    if starts:
        return "\n".join(lines[starts[-1] :]).removeprefix("Error: ")
    return " ".join(lines[-3:])


def _finished(command: list[str], root: Path) -> tuple[int, str, str]:
    """Run a command to its end, also when someone presses Ctrl-C.

    It hears that too, and a backup that stops has services to start again first.
    """
    stopped = False
    with subprocess.Popen(
        command,
        cwd=root,
        env=os.environ | NEWEST_COMMIT_FROM_GIT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        while True:
            try:
                out, error = process.communicate()
                break
            except KeyboardInterrupt:
                stopped = True
    if stopped:
        raise KeyboardInterrupt
    return process.returncode, out, error


def _locked(content: bytes) -> dict[str, str]:
    """Each package's version, with the commit of one that comes from Git."""
    found = {}
    for package in tomllib.loads(content.decode()).get("package", []):
        commit = package.get("source", {}).get("git", "").rpartition("#")[2][:7]
        version = str(package.get("version", ""))
        found[package["name"]] = f"{version} ({commit})" if commit else version
    return found
