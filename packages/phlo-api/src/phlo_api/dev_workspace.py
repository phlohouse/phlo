"""Map phlo-api extras to the workspace packages a development container installs.

The dev-mode entrypoint runs this file straight from the mounted workspace (the
image's own phlo-api may be an older release), so it uses the standard library
only. It reads phlo-api's ``optional-dependencies`` from the workspace, so a new
provider extra needs no change here or in the entrypoint.

Usage: ``python dev_workspace.py WORKSPACE_ROOT EXTRAS``. It prints two lines:
the workspace packages to install editable (each extra's workspace packages and
the workspace packages they depend on, dependencies first), then the extras of
phlo-api itself to install (those that need anything not in the workspace). An
extra phlo-api does not publish fails, naming it.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(requirement: str) -> str:
    match = _NAME.match(requirement)
    if match is None:
        raise ValueError(f"unreadable requirement: {requirement!r}")
    return _normalise(match.group(1))


def _project(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle).get("project", {})


def plan(root: Path, extras: list[str]) -> tuple[list[str], list[str]]:
    """Return the workspace packages to install and phlo-api's own extras."""
    packages_dir = root / "packages"
    workspace = {
        _normalise(_project(path / "pyproject.toml").get("name", path.name)): path.name
        for path in sorted(packages_dir.iterdir())
        if (path / "pyproject.toml").is_file()
    }
    published = {
        _normalise(name): requirements
        for name, requirements in _project(packages_dir / "phlo-api" / "pyproject.toml")
        .get("optional-dependencies", {})
        .items()
    }
    packages: list[str] = []
    api_extras: list[str] = []

    def add(name: str, seen: frozenset[str] = frozenset()) -> None:
        directory = workspace[name]
        if directory in packages or name in seen:
            return
        dependencies = _project(packages_dir / directory / "pyproject.toml").get("dependencies", [])
        for requirement in dependencies:
            dependency = _requirement_name(requirement)
            if dependency in workspace:
                add(dependency, seen | {name})
        packages.append(directory)

    for extra in extras:
        key = _normalise(extra)
        if key not in published:
            raise ValueError(f"phlo-api has no extra {extra!r}")
        names = [_requirement_name(requirement) for requirement in published[key]]
        for name in names:
            if name in workspace:
                add(name)
        if any(name not in workspace for name in names) and key not in api_extras:
            api_extras.append(key)
    return packages, api_extras


def main(argv: list[str]) -> int:
    """Print the install plan for the requested extras."""
    if len(argv) != 3:
        print("usage: dev_workspace.py WORKSPACE_ROOT EXTRAS", file=sys.stderr)
        return 2
    extras = [extra.strip() for extra in argv[2].split(",") if extra.strip()]
    try:
        packages, api_extras = plan(Path(argv[1]), extras)
    except ValueError as exc:
        print(f"Unsupported API provider extra: {exc}", file=sys.stderr)
        return 1
    print(" ".join(packages))
    print(",".join(api_extras))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
