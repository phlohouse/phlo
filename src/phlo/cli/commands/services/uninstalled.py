"""What adding a service changes when its package is not in the project yet.

Its manifest is in the package, so the same check runs once more in a throwaway
environment that has the package too. The project's own packages do not change.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import TYPE_CHECKING

import click
from pydantic import TypeAdapter

from phlo.cli.commands.services.change_plan import Part, ServiceChange
from phlo.cli.commands.services.running import rendered_services, running_services
from phlo.cli.infrastructure.utils import get_project_name
from phlo.installed_packages import installed_packages
from phlo.logging import get_logger
from phlo.plugins.compose.artifacts import host_identity_home
from phlo.plugins.compose.image_build import extension_point
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.registry_client import get_plugin

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

_SECONDS = 180


def packages_of(names: list[str]) -> list[str]:
    """The published packages these services come in, or an error for a name nobody knows."""
    found = {name: get_plugin(name) for name in names}
    if unknown := [name for name, entry in found.items() if entry is None]:
        raise click.ClickException(f"Unknown service name(s): {', '.join(unknown)}")
    return sorted({entry.package for entry in found.values() if entry is not None})


def check_uninstalled(unknown: list[str], asked: list[str], phlo_dir: Path) -> ServiceChange:
    """What adding ``asked`` would change, of which ``unknown`` are not installed."""
    from phlo.plugins.project_install import (
        PluginInstallError,
        installed_phlo_version,
        pin_to_release,
        with_phlo,
    )

    packages = packages_of(unknown)
    try:
        pinned = with_phlo(pin_to_release(packages, installed_phlo_version()), exact=True)
    except PluginInstallError as exc:
        raise click.ClickException(str(exc)) from exc
    change = _check_with(pinned, asked, phlo_dir.parent)
    if change is None:
        return ServiceChange(starts=_starting(asked, phlo_dir), packages=packages, complete=False)
    change.packages = packages
    known = {part.name for part in [*change.starts, *change.restarts]}
    change.restarts += [part for part in package_readers(phlo_dir) if part.name not in known]
    return change


def _starting(asked: list[str], phlo_dir: Path) -> list[Part]:
    """Those asked for that do not run yet, as far as the registry and this project know them."""
    running = running_services(phlo_dir, get_project_name())
    known = ServiceDiscovery().discover()
    return [
        Part(name, entry.description)
        for name in asked
        if name not in running and (entry := known.get(name) or get_plugin(name))
    ]


def package_readers(phlo_dir: Path) -> list[Part]:
    """The running services that start again to load a new package."""
    running = running_services(phlo_dir, get_project_name())
    known = ServiceDiscovery().discover()
    return [
        Part(name, known[name].description if name in known else "")
        for name, spec in rendered_services(phlo_dir).items()
        if name in running
        and (
            host_identity_home(spec) is not None
            # Its image has something of the project's packages in it.
            or (name in known and extension_point(known[name].build) is not None)
        )
    ]


def _check_with(packages: list[str], asked: list[str], root: Path) -> ServiceChange | None:
    """Run the check with these packages at hand; None when they cannot be had now."""
    uv = shutil.which("uv")
    if uv is None or not (root / "uv.lock").is_file():
        return None
    # With the versions the project has: left open, a newer phlo would do the check.
    from phlo.plugins.project_install import with_phlo

    present = [
        f"{name}=={version}"
        for name, version in sorted(installed_packages().items())
        if name == "phlo" or name.startswith("phlo-")
    ]
    present = with_phlo(present, exact=True)
    extra = [word for package in [*packages, *present] for word in ("--with", package)]
    named = [word for name in asked for word in ("--service", name)]
    command = [uv, "run", "--frozen", "--no-sync", *extra, "phlo", "services", "add", *named]
    said = ""
    try:
        done = subprocess.run(
            [*command, "--check", "--json"],
            cwd=root,
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=_SECONDS,
            check=False,
        )
        said = done.stderr
        data = json.loads(done.stdout)["data"] if done.returncode == 0 else None
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        data = None
    if not isinstance(data, dict):
        logger.warning("service_check_without_package", packages=packages, said=said[-2000:])
        return None
    return TypeAdapter(ServiceChange).validate_python(data)
