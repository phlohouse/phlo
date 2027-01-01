"""Move a project from a phlo on GitHub to the released ones.

A project that was made from GitHub, or from a build before a release, names a repository
for each phlo package. uv then never looks at the released packages, however new they are.
"""

from __future__ import annotations

import re
import tomllib

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from phlo.plugins.project_install import release_versions
from phlo.upgrade.engine import UpgradeError

_HEADER = re.compile(r"\s*\[+([^\[\]]+)\]+\s*(?:#.*)?$")
_KEY = re.compile(r'\s*"?([A-Za-z0-9._-]+)"?\s*=')


def git_phlo(lock: bytes) -> tuple[str, str] | None:
    """The version and the commit of a phlo that the lock file takes from Git."""
    for package in tomllib.loads(lock.decode()).get("package", []):
        if package["name"] == "phlo" and (git := package.get("source", {}).get("git")):
            return str(package.get("version", "")), git.rpartition("#")[2]
    return None


def follow_releases(pyproject: str) -> str:
    """``pyproject.toml`` with its phlo packages taken from the package index."""
    first_party, _ = release_versions()
    settings = tomllib.loads(pyproject)
    project = settings.get("project", {})
    asked = [*project.get("dependencies", [])]
    for more in (project.get("optional-dependencies", {}), settings.get("dependency-groups", {})):
        asked += [need for needs in more.values() for need in needs if isinstance(need, str)]
    for need in asked:
        try:
            found = Requirement(need)
        except InvalidRequirement:
            continue
        if canonicalize_name(found.name) in first_party and (found.url or "").startswith("git+"):
            extras = f"[{','.join(sorted(found.extras, key=need.find))}]" if found.extras else ""
            marker = f" ; {found.marker}" if found.marker else ""
            pyproject = pyproject.replace(need, f"{found.name}{extras}{marker}")
    sources = settings.get("tool", {}).get("uv", {}).get("sources", {})
    from_git = {
        name
        for name, source in sources.items()
        if canonicalize_name(name) in first_party and isinstance(source, dict) and "git" in source
    }
    lines, table = [], ""
    for line in pyproject.splitlines(keepends=True):
        if header := _HEADER.match(line):
            table = re.sub(r"[\s\"']", "", header[1])
        key = _KEY.match(line) if table == "tool.uv.sources" else None
        if (key and key[1] in from_git) or table.removeprefix("tool.uv.sources.") in from_git:
            continue
        lines.append(line)
    return "".join(lines)


def check_released(before: bytes, after: bytes) -> None:
    """Refuse a release that is older than the code that the project runs now."""
    first_party, _ = release_versions()
    ran = git_phlo(before)
    if any(
        package["name"] in first_party and "git" in package.get("source", {})
        for package in tomllib.loads(after.decode()).get("package", [])
    ):
        raise UpgradeError(
            "pyproject.toml still takes phlo from Git",
            hint="Take the git addresses of phlo's packages out of it, and run `uv sync`.",
        )
    if ran is None:
        return
    released = next(
        package["version"]
        for package in tomllib.loads(after.decode())["package"]
        if package["name"] == "phlo"
    )
    try:
        newer = Version(released) > Version(ran[0])
    except InvalidVersion:
        newer = False
    if not newer:
        raise UpgradeError(
            f"this project runs phlo {ran[0]} or later code, and the newest release is {released}",
            hint="Try again after the next release.",
        )
