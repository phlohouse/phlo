"""Tools that are only a package: adding one gives the project its package, and nothing runs for it.

Fivetran is one: phlo's pipelines do its work. The registry has the ``tool`` block of such
a package, with ``only_package``. It has no service whose manifest could.
"""

from __future__ import annotations

import subprocess
import tomllib
from collections.abc import Iterable
from pathlib import Path

import click
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from phlo.cli.commands.services.change_plan import Part, ServiceChange
from phlo.cli.commands.services.project_before import ProjectBefore, uninstall
from phlo.cli.commands.services.running import restart_services
from phlo.cli.commands.services.tool_use import refuse_no_use, with_brought
from phlo.cli.commands.services.utils import project_settings
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import confirm_action, user_error
from phlo.config.project import runs_without_containers
from phlo.hostjobs import steps
from phlo.installed_packages import installed_packages
from phlo.logging import get_logger
from phlo.plugins import project_install
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.registry_client import RegistryPlugin, list_registry_plugins

logger = get_logger(__name__)


def package_tools() -> dict[str, RegistryPlugin]:
    """The published tools that are only a package, by name."""
    return {
        plugin.name: plugin
        for plugin in list_registry_plugins()
        if plugin.tool and plugin.tool.only_package
    }


def named(names: Iterable[str]) -> list[RegistryPlugin]:
    """The package tools among ``names``, or an error when services are among them too."""
    names = list(dict.fromkeys(names))
    known = package_tools()
    found = [known[name] for name in names if name in known]
    if found and len(found) != len(names):
        raise user_error(
            f"{', '.join(tool.name for tool in found)} runs no service, so it is added by itself",
            run=f"phlo services add {found[0].name}",
            reason_code="not_a_service",
        )
    return found


def is_installed(tool: RegistryPlugin) -> bool:
    """Whether its package is in this environment."""
    return canonicalize_name(tool.package) in {
        canonicalize_name(name) for name in installed_packages()
    }


def _asked_for(root: Path) -> set[str]:
    """The packages that the project itself asks for in pyproject.toml."""
    try:
        document = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return set()
    found = set()
    for text in document.get("project", {}).get("dependencies") or []:
        try:
            found.add(canonicalize_name(Requirement(text).name))
        except InvalidRequirement:
            continue
    return found


def comes_along(root: Path, tool: RegistryPlugin) -> bool:
    """Whether another package brought it, so that the project cannot take it out by itself."""
    return is_installed(tool) and canonicalize_name(tool.package) not in _asked_for(root)


def check_add(tools: list[RegistryPlugin]) -> ServiceChange:
    """What adding these would change. Nothing is changed or installed."""
    _refuse_no_use(tools)
    known = package_tools()
    wanted = [known[name] for name in with_brought(tool.name for tool in tools)]
    new = [tool.package for tool in wanted if not is_installed(tool)]
    _released(new)
    return ServiceChange(packages=new, restarts=_readers(Path.cwd()) if new else [])


def add(tools: list[RegistryPlugin], *, restart: bool = True) -> dict[str, object]:
    """Install the packages, and restart what reads the project's packages."""
    change = check_add(tools)
    names = [tool.name for tool in tools]
    if change.packages:
        _bring_in(change.packages, change, restart=restart)
    click.echo(f"{', '.join(tool.tool.title for tool in tools if tool.tool)} is in the project.")
    return {
        "profiles": [],
        "services": [],
        "enabled": [],
        "tools": names,
        "installed_packages": bool(change.packages),
        "started": False,
    }


def check_install(packages: list[str]) -> ServiceChange:
    """What installing any packages would change, tools or not. Nothing is installed."""
    try:
        found = project_install.check_packages(packages)
    except project_install.PluginInstallError as exc:
        raise click.ClickException(str(exc)) from exc
    return ServiceChange(
        packages=found.new,
        moves_packages=found.moved,
        restarts=_readers(Path.cwd()),
        complete=found.complete,
    )


def install(packages: list[str]) -> ServiceChange:
    """Install any packages, and restart what reads the project's packages."""
    change = ServiceChange(packages=packages, restarts=_readers(Path.cwd()))
    _bring_in(packages, change, restart=True)
    return change


def _bring_in(packages: list[str], change: ServiceChange, *, restart: bool) -> None:
    root = Path.cwd()
    before = ProjectBefore.of(root)
    click.echo(f"Installing {', '.join(packages)}...")
    try:
        steps.coming(["Install its package", *_restarting(restart, change)])
        steps.step("Install its package")
        project_install.install_packages(packages)
    except (project_install.PluginInstallError, subprocess.CalledProcessError) as exc:
        before.put_back()
        raise click.ClickException(str(exc)) from exc
    _set_up_again(root, before)
    if restart:
        _restart(root, change.restarts)


def check_remove(tool: RegistryPlugin) -> ServiceChange:
    """What removing the package would change. Nothing is changed."""
    root = Path.cwd()
    if not is_installed(tool):
        raise user_error(
            f"{tool.name} is not in this project",
            run="phlo services tools",
            reason_code="not_in_project",
        )
    if comes_along(root, tool):
        raise user_error(
            f"{tool.package} came with another package of this project, so it stays",
            details=["pyproject.toml does not ask for it by name."],
            reason_code="comes_along",
        )
    return ServiceChange(removes_packages=[tool.package], restarts=_readers(root))


def remove(tool: RegistryPlugin, *, yes: bool, restart: bool = True) -> list[str]:
    """Take the package out of the project, and restart what reads the project's packages."""
    root = Path.cwd()
    change = check_remove(tool)
    click.echo(
        f"This removes the package {tool.package}. Pipelines that use it stop working.", err=True
    )
    confirm_action(f"Remove {tool.name}?", yes=yes, abort=True)
    before = ProjectBefore.of(root)
    try:
        steps.coming(["Take its package out", *_restarting(restart, change)])
        steps.step("Take its package out")
        project_install.drop_from_project(root, tool.package)
    except project_install.PluginInstallError as exc:
        before.put_back()
        raise click.ClickException(str(exc)) from exc
    uninstall([tool.package])
    _set_up_again(root, before)
    if restart:
        _restart(root, change.restarts)
    logger.info("package_tool_removed", tool=tool.name, package=tool.package)
    return [tool.name]


def _restarting(restart: bool, change: ServiceChange) -> list[str]:
    """The steps that start the services again which read the project's packages."""
    if not restart or not change.restarts:
        return []
    stops = ["Stop the services"] if runs_without_containers(Path.cwd()) else []
    return [*stops, "Start the services"]


def _refuse_no_use(tools: list[RegistryPlugin]) -> None:
    containers = not runs_without_containers(Path.cwd())
    for tool in tools:
        if tool.tool:
            refuse_no_use(tool.tool, containers=containers)


def _released(packages: list[str]) -> None:
    """Refuse a package that has no release for this phlo, before anything is changed."""
    try:
        project_install.pin_to_release(packages, project_install.installed_phlo_version())
    except project_install.PluginInstallError as exc:
        raise click.ClickException(str(exc)) from exc


def _readers(root: Path) -> list[Part]:
    """The running services that only see a change of packages once they start again."""
    if runs_without_containers(root):
        from phlo.cli.commands.services import containerless

        return containerless.package_readers(root)
    from phlo.cli.commands.services.uninstalled import package_readers

    return package_readers(root / ".phlo")


def _set_up_again(root: Path, before: ProjectBefore) -> None:
    """Write the stack's files again: a package can add to the images and to what the API installs."""
    phlo_dir = root / ".phlo"
    if runs_without_containers(root) or not (phlo_dir / "docker-compose.yml").is_file():
        return
    from phlo.cli.commands.services.utils import plan_stack, write_stack

    config = project_settings(root)
    try:
        stack = plan_stack(ServiceDiscovery(), config, phlo_dir)
        before.keep_generated(phlo_dir, stack)
        write_stack(stack, config, phlo_dir)
    except (click.ClickException, ValueError) as exc:
        before.put_back()
        if isinstance(exc, click.ClickException):
            raise
        raise click.ClickException(str(exc)) from exc


def _restart(root: Path, parts: list[Part]) -> None:
    names = [part.name for part in parts]
    if not names:
        return
    if runs_without_containers(root):
        from phlo.cli.commands.services import processes

        click.echo(f"Restarting {', '.join(names)} to load the change...")
        processes.restart(names)
        return
    steps.step("Start the services")
    click.echo(f"Starting {', '.join(names)} again to load the change...")
    # Made again even when their settings are the same, since they read the packages at the start.
    restart_services(root / ".phlo", get_project_name(), names, always=True)
