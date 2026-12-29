"""Install plugin packages into the running phlo project without moving phlo.

A generated project is a uv project, so a plugin belongs in its
``pyproject.toml`` and lock, where ``uv sync`` keeps it. The installed phlo
version is held fixed: a plugin whose published release needs another phlo
version is refused rather than silently changing the phlo the project runs.

A first-party package is installed at the version released with this phlo. One
that is not part of the release is refused, because the resolver would
otherwise settle on an old release written for a different phlo. The project
then asks for that version or a later one and its lock holds the exact one, so
that an update moves the package together with phlo.

A phlo from a git repository is newer than the published packages, so first-party
packages then come from that repository, at the commit that the project runs.
``allow_unreleased=True`` is the user's explicit opt-out: the requested
specifier is installed as given, phlo itself is no longer held fixed, and
the risk is logged as a warning.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from phlo.logging import get_logger

logger = get_logger(__name__)


class PluginInstallError(RuntimeError):
    """A plugin could not be installed without changing the installed phlo."""


def installed_phlo_version() -> str:
    return importlib.metadata.version("phlo")


def release_versions() -> tuple[set[str], dict[str, str]]:
    """Return first-party package names and the versions released with this phlo."""
    from phlo.capabilities.support_status import load_support_manifest

    manifest = load_support_manifest()
    first_party: set[str] = {canonicalize_name(entry["name"]) for entry in manifest["packages"]}
    released: dict[str, str] = {
        canonicalize_name(entry["name"]): entry["version"]
        for entry in manifest["release_set"]["packages"]
    }
    return first_party, released


def pin_to_release(packages: list[str], version: str) -> list[str]:
    """Pin first-party packages to this release; refuse ones or versions it does not ship.

    Third-party requirements pass through unchanged.
    """
    first_party, released = release_versions()
    pinned: list[str] = []
    for spec in packages:
        try:
            requirement = Requirement(spec)
        except InvalidRequirement:
            pinned.append(spec)
            continue
        name = canonicalize_name(requirement.name)
        if name not in first_party:
            pinned.append(spec)
            continue
        if name not in released:
            raise PluginInstallError(
                f"{requirement.name} is not published with phlo {version}, so it cannot be "
                "installed into this project. Nothing was changed."
            )
        if not requirement.specifier.contains(released[name], prereleases=True):
            raise PluginInstallError(
                f"phlo {version} was released with {requirement.name} {released[name]}, not "
                f"{requirement.specifier}. Leave the version out to install {released[name]}, or "
                "add --allow-unreleased to install the one you asked for. Nothing was changed."
            )
        extras = f"[{','.join(sorted(requirement.extras))}]" if requirement.extras else ""
        pinned.append(f"{requirement.name}{extras}=={released[name]}")
    return pinned


def with_phlo(packages: list[str], *, exact: bool = False) -> list[str]:
    """Take pinned first-party packages from where the installed phlo came from.

    That changes nothing for a phlo from the package index. For one from a git repository
    they name the branch or tag that phlo was asked for by, and the project's lock keeps the
    commit. ``exact`` names the commit itself, for where there is no lock.
    """
    from phlo.plugins.compose.git_source import git_install

    source = git_install()
    if source is None:
        return packages
    first_party, _ = release_versions()
    revision = source.commit if exact else source.requested
    address = f"git+{source.url}{f'@{revision}' if revision else ''}"
    found = []
    for spec in packages:
        try:
            requirement = Requirement(spec)
        except InvalidRequirement:
            found.append(spec)
            continue
        name = canonicalize_name(requirement.name)
        if name not in first_party:
            found.append(spec)
            continue
        extras = f"[{','.join(sorted(requirement.extras))}]" if requirement.extras else ""
        folder = "" if name == "phlo" else f"#subdirectory=packages/{name}"
        found.append(f"{name}{extras} @ {address}{folder}")
    return found


def _or_later(spec: str) -> str:
    """A pinned first-party requirement that also allows later versions; others unchanged."""
    try:
        requirement = Requirement(spec)
    except InvalidRequirement:
        return spec
    first_party, _ = release_versions()
    if canonicalize_name(requirement.name) not in first_party:
        return spec
    return spec.replace("==", ">=", 1)


def _locked_version(lock: Path, name: str) -> str | None:
    try:
        document = tomllib.loads(lock.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    for package in document.get("package", []):
        if package.get("name") == name:
            return package.get("version")
    return None


def _project_root(start: Path) -> Path | None:
    for directory in (start, *start.parents):
        if (directory / "pyproject.toml").is_file() and (directory / "phlo.yaml").is_file():
            return directory
    return None


def _runs_in(root: Path) -> bool:
    """Return whether this interpreter is the project's own environment."""
    try:
        return Path(sys.prefix).resolve() == (root / ".venv").resolve()
    except OSError:
        return False


def _refusal(packages: list[str], version: str) -> PluginInstallError:
    return PluginInstallError(
        f"{', '.join(packages)} has no published release for phlo {version}; "
        "installing it would change the installed phlo. Nothing was changed."
    )


def _end_of(output: str, limit: int = 1000) -> str:
    """The last whole lines of what a tool printed: it says there what is wrong."""
    text = output.strip()
    if len(text) <= limit:
        return text
    tail = text[-limit:]
    # The cut can fall inside a line, whose rest would start in the middle of a word.
    return tail.partition("\n")[2] or tail


def _add_to_project(
    root: Path, packages: list[str], version: str, uv: str, *, hold_phlo: bool = True
) -> None:
    pyproject, lock = root / "pyproject.toml", root / "uv.lock"
    saved = {path: path.read_bytes() for path in (pyproject, lock) if path.is_file()}
    # Resolve and lock first; only sync once the lock keeps this phlo.
    add = [uv, "add", "--no-sync"]
    result = subprocess.run([*add, *packages], cwd=root, capture_output=True, text=True)
    later = [_or_later(spec) for spec in packages] if hold_phlo else packages
    if result.returncode == 0 and later != packages:
        # uv keeps the versions that the lock has now.
        result = subprocess.run([*add, *later], cwd=root, capture_output=True, text=True)
    locked = _locked_version(lock, "phlo") if result.returncode == 0 else None
    if result.returncode != 0 or (hold_phlo and locked != version):
        for path, content in saved.items():
            path.write_bytes(content)
        if lock not in saved:
            lock.unlink(missing_ok=True)
        if result.returncode != 0:
            raise PluginInstallError(
                f"uv could not add {', '.join(packages)}: {_end_of(result.stderr)}"
            )
        raise _refusal(packages, version)
    subprocess.run([uv, "sync", "--inexact"], cwd=root, check=True)


def drop_from_project(root: Path, package: str) -> None:
    """Take a package that the project asks for out of its pyproject and lock.

    The environment still has it afterwards. The caller puts the files back on an error.
    """
    uv = shutil.which("uv")
    if uv is None:
        raise PluginInstallError(f"uv is needed to take {package} out of the project.")
    result = subprocess.run(
        [uv, "remove", "--no-sync", package], cwd=root, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise PluginInstallError(f"uv could not remove {package}: {_end_of(result.stderr)}")
    if _locked_version(root / "uv.lock", canonicalize_name(package)) is not None:
        raise PluginInstallError(f"Another package of this project needs {package}, so it stays.")


def _install_into_interpreter(
    packages: list[str], version: str, uv: str | None, *, hold_phlo: bool = True
) -> None:
    # Requiring the installed version keeps it; an editable install satisfies it.
    pins = [f"phlo=={version}"] if hold_phlo else []
    command = (
        [uv, "pip", "install", "--python", sys.executable, *packages, *pins]
        if uv
        else [sys.executable, "-m", "pip", "install", *packages, *pins]
    )
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        if "No solution found" in result.stderr or "ResolutionImpossible" in result.stderr:
            raise _refusal(packages, version)
        raise PluginInstallError(_end_of(result.stderr) or "package install failed")


def _refresh_discovery() -> None:
    """Forget cached entry points and manifests so the new packages are found."""
    from phlo.plugins.discovery._plugin_loading import refresh as refresh_plugins
    from phlo.plugins.discovery._service_definition import refresh as refresh_services

    refresh_plugins()
    refresh_services()


def install_packages(
    packages: list[str], *, cwd: Path | None = None, allow_unreleased: bool = False
) -> str:
    """Install ``packages`` for this project and return where they went.

    Returns ``"project"`` when they were added to the project's pyproject and
    lock and this process runs in that environment, ``"project-env"`` when they
    were added to a project whose environment is not this interpreter, and
    ``"interpreter"`` outside a uv project.

    With ``allow_unreleased`` first-party packages are installed at the
    requested version instead of the one released with this phlo, and the
    installed phlo may change to satisfy them.
    """
    version = installed_phlo_version()
    if allow_unreleased:
        logger.warning(
            "plugin_install_unreleased_allowed",
            packages=packages,
            phlo_version=version,
            note=(
                "Packages are installed at the requested version, not the one released "
                f"with phlo {version}; they may need a different phlo."
            ),
        )
    else:
        packages = with_phlo(pin_to_release(packages, version))
    uv = shutil.which("uv")
    root = _project_root((cwd or Path.cwd()).resolve())
    if root is not None and uv is not None:
        _add_to_project(root, packages, version, uv, hold_phlo=not allow_unreleased)
        where = "project" if _runs_in(root) else "project-env"
    else:
        _install_into_interpreter(packages, version, uv, hold_phlo=not allow_unreleased)
        where = "interpreter"
    importlib.invalidate_caches()
    _refresh_discovery()
    logger.info("plugin_packages_installed", packages=packages, target=where)
    return where
