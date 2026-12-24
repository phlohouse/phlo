"""Run a project's services as processes instead of containers, for ``phlo services``.

``infrastructure: {container_backend: none}`` in phlo.yaml asks for this, and ``phlo init``
writes it for a stack whose data and orchestrator are on this machine. Nothing is rendered
for a container runtime: each service runs the command under ``dev`` in its manifest, with
the packages it names there. Only the services phlo.yaml enables run, and what they need.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import click

from phlo.cli.commands.services.change_plan import Part, ServiceChange, with_added, with_removed
from phlo.cli.commands.services.init import _write_settings, set_up
from phlo.cli.commands.services.preflight import wait_for_dashboard
from phlo.cli.commands.services.processes import (
    PROJECT_FILE,
    _enabled,
    _running,
    _selected,
    _start_native_processes,
    _watch_native_services,
    install_service_packages,
    native_service_values,
    stop,
)
from phlo.cli.commands.services.project_before import ProjectBefore
from phlo.cli.commands.services.required_env import _preflight_required_env_vars
from phlo.cli.commands.services.utils import (
    _load_native_state,
    project_settings,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import confirm_action, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.layout import ACCESS, OLD_ACCESS, access_files_to_move
from phlo.config.project_file import (
    FileChange,
    changed_names,
    read_project_files,
)
from phlo.logging import get_logger
from phlo.plugins.compose.native import NativeProcessManager
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.upgrade.engine import CommandResult

logger = get_logger(__name__)

_STARTUP_SECONDS = 120
_COMMAND_SECONDS = 600
# How long a service that answers nowhere has to stay up before it counts as started.
_WATCH_SECONDS = 5
_LAST_LINES = 10


def _install(names: Iterable[str]) -> list[str]:
    """Install the packages that provide ``names`` and run them without containers."""
    names = list(names)
    known = ServiceDiscovery().discover()
    if missing := [name for name in names if name not in known]:
        before = ProjectBefore.of(Path.cwd())
        install_service_packages(missing)
        known = ServiceDiscovery().discover()
        try:
            if unknown := [name for name in missing if name not in known]:
                raise click.ClickException(f"Unknown service name(s): {', '.join(unknown)}")
            _selected(names)
        except click.ClickException:
            # The project keeps no package it cannot use.
            before.put_back()
            raise
    packages = _missing_packages(_selected(names))
    if packages:
        install_service_packages(names, packages=packages)
    return packages


def _installed(requirement: str) -> bool:
    """Whether a requirement and everything its extras add are in this environment."""
    from importlib.metadata import PackageNotFoundError, distribution

    from packaging.requirements import Requirement

    wanted = Requirement(requirement)
    try:
        requires = distribution(wanted.name).requires or []
        for item in map(Requirement, requires):
            applies = item.marker is not None and any(
                item.marker.evaluate({"extra": extra}) for extra in wanted.extras
            )
            if applies and not item.marker.evaluate({"extra": ""}):
                distribution(item.name)
    except PackageNotFoundError:
        return False
    return True


def _missing_packages(services: Iterable[ServiceDefinition]) -> list[str]:
    return [
        package
        for service in services
        for package in service.dev.get("packages") or ()
        if not _installed(package)
    ]


def _parts(services: Iterable[ServiceDefinition]) -> list[Part]:
    return [Part(service.name, service.description) for service in services]


def _settings(changed: dict) -> list[FileChange]:
    return read_project_files(Path.cwd()).changed(changed)


def check_add(names: list[str]) -> ServiceChange:
    """What adding these would change. Nothing is changed or installed."""
    from phlo.cli.commands.services.uninstalled import packages_of

    if not names:
        raise click.ClickException("Specify a service name.")
    known = ServiceDiscovery().discover()
    changed = with_added(project_settings(Path.cwd()), names)
    if missing := [name for name in names if name not in known]:
        return ServiceChange(
            packages=packages_of(missing), settings=_settings(changed), complete=False
        )
    running = set(_running(_load_native_state(Path.cwd())))
    wanted = _selected(names)
    return ServiceChange(
        starts=_parts(service for service in wanted if service.name not in running),
        packages=_missing_packages(wanted),
        settings=_settings(changed),
    )


def add(names: list[str], *, start_now: bool = True) -> dict[str, object]:
    """Install services, enable them in phlo.yaml and start them."""
    from phlo.config.project import clear_config_cache

    if not names:
        raise click.ClickException("Specify a service name.")
    before = ProjectBefore.of(Path.cwd())
    already = set(_running(_load_native_state(Path.cwd())))
    result: dict[str, object] = {
        "profiles": [],
        "services": names,
        "enabled": names,
        "installed_packages": bool(_install(names)),
        "started": False,
    }
    settings = _settings(with_added(project_settings(Path.cwd()), names))
    write_settings(Path.cwd(), settings)
    clear_config_cache()
    click.echo(f"Updated: {changed_names(settings)}")
    try:
        set_up()
        if start_now:
            start(names)
            result["started"] = True
    except click.ClickException as exc:
        click.echo("Putting the project back as it was...")
        if new := set(_running(_load_native_state(Path.cwd()))) - already:
            stop(sorted(new))
        before.put_back()
        clear_config_cache()
        raise user_error(
            f"{exc.format_message()}\nThe project is as it was before.",
            reason_code="service_not_started",
        ) from exc
    return result


def start(names: Iterable[str] = (), *, detach: bool = True, timeout: float | None = None) -> None:
    """Start the named services, or all that are enabled, with what they need."""
    root = Path.cwd()
    names = list(names)
    services = _selected(names or _enabled(root))
    if not services:
        click.echo("No services are enabled. Add one with: phlo services add observatory")
        return
    _move_access_files(root)
    if _is_set_up(root, services):
        # What phlo.yaml says now, such as another port, without a separate step.
        config = project_settings(root)
        _write_settings(root / ".phlo", _selected(_enabled(root)), config)
    else:
        set_up()
    _preflight_required_env_vars(phlo_dir=root / ".phlo", project_root=root, services=services)
    if names:
        # What the named services need keeps running when it already does.
        running = set(_running(_load_native_state(root)))
        services = [item for item in services if item.name in names or item.name not in running]
    show = any(service.name == "observatory" for service in services)
    # Wait for the dashboard before following: following only ends with Ctrl-C.
    _start_native_processes(
        services, get_project_name(), uuid4().hex, True, True, lambda _names: None
    )
    from phlo.cli.commands.helper import start_with_services

    # Observatory asks it for what only this machine can do.
    start_with_services(root, {service.name for service in services})
    if show:
        _show_observatory(root, timeout or _STARTUP_SECONDS)
    if not detach:
        _watch_native_services(services, root)


def _move_access_files(root: Path) -> None:
    """Put roles and their rules where this Phlo reads them, after an update of the packages.

    With containers `phlo services upgrade` does it, with the files that it generates.
    """
    moves = access_files_to_move(root)
    for old, new in moves.items():
        new.parent.mkdir(exist_ok=True)
        old.rename(new)
    if moves:
        click.echo(
            f"Moved who may do what from {OLD_ACCESS}/ to {ACCESS}/, where Phlo now reads it. "
            f"Commit {ACCESS}/ with the project."
        )


def _is_set_up(root: Path, services: list[ServiceDefinition]) -> bool:
    """Whether this copy of the project has its settings and generated credentials.

    A clone has the encrypted secrets, which are committed, and not the settings.
    """
    from phlo.config.layout import env_defaults_path
    from phlo.config.project_secrets import read_project_secrets
    from phlo.plugins.compose.env import missing_generated_secrets

    phlo_dir = root / ".phlo"
    if not env_defaults_path(phlo_dir).exists():
        return False
    return not missing_generated_secrets(services, read_project_secrets(phlo_dir))


def _show_observatory(root: Path, timeout: float) -> None:
    """Wait until the dashboard loads, and say where it is."""
    from phlo.config.project import get_authentication_config, get_default_environment
    from phlo.infrastructure.sign_in import project_env_values

    values = project_env_values(root)
    api = f"http://127.0.0.1:{values.get('PHLO_API_PORT') or 4000}"
    web = f"http://127.0.0.1:{values.get('OBSERVATORY_PORT') or 3001}"
    if get_authentication_config(root).get("provider") != "static":
        click.echo(f"Observatory: {web}")
        return
    wait_for_dashboard(root / ".phlo", get_default_environment(root), api, web, timeout=timeout)


def _going(name: str) -> list[ServiceDefinition]:
    """The service and what only it needed, or an error when it cannot go."""
    enabled = _enabled(Path.cwd())
    if name not in enabled:
        raise user_error(
            f"{name} is not enabled in {PROJECT_FILE}",
            details=[f"Enabled: {', '.join(enabled) or 'none'}"],
            run="phlo services status",
        )
    after = {service.name for service in _selected([item for item in enabled if item != name])}
    if name in after:
        raise click.ClickException(f"Another enabled service needs {name}; remove that one first.")
    return [service for service in _selected(enabled) if service.name not in after]


def _without(names: list[str]) -> dict:
    """phlo.yaml's content without these services. Only the enabled ones run, so none is disabled."""
    config = with_removed(project_settings(Path.cwd()), names)
    services = config["services"]
    services["disabled"] = [item for item in services["disabled"] if item not in names]
    for item in names:
        if isinstance(services.get(item), dict):
            services[item].pop("enabled", None)
    for key in ("enabled", "disabled"):
        if not services[key]:
            services.pop(key)
    if not services:
        config.pop("services")
    return config


def check_remove(name: str) -> ServiceChange:
    """What removing the service would change. Nothing is changed."""
    going = _going(name)
    running = _running(_load_native_state(Path.cwd()))
    return ServiceChange(
        stops=_parts(service for service in going if service.name in running),
        settings=_settings(_without([service.name for service in going])),
    )


def remove(name: str, *, keep_running: bool, yes: bool) -> list[str]:
    """Take a service out of phlo.yaml and stop it, with what only it needed."""
    from phlo.config.project import clear_config_cache

    going = [service.name for service in _going(name)]
    click.echo(f"This removes {', '.join(going)}. The data in .phlo is kept.", err=True)
    confirm_action(f"Remove {name}?", yes=yes, abort=True)
    if not keep_running:
        stop(going)
    write_settings(Path.cwd(), _settings(_without(going)))
    clear_config_cache()
    return going


def logs(names: list[str], *, follow: bool, tail: int) -> None:
    """Print what services wrote, newest last, and with ``follow`` what they write next."""
    folder = Path.cwd() / ".phlo" / "native-logs"
    files = {path.stem: path for path in sorted(folder.glob("*.log"))}
    if unknown := [name for name in names if name not in files]:
        raise user_error(
            f"no log for {', '.join(unknown)}",
            details=[f"Services with logs: {', '.join(files) or 'none'}"],
            run="phlo services status",
        )
    chosen = [files[name] for name in names] if names else list(files.values())
    if not chosen:
        click.echo("No service has run here yet.")
        return
    command = ["tail", "-n", str(tail), *(["-F"] if follow else []), *map(str, chosen)]
    try:
        subprocess.run(command, check=False)
    except KeyboardInterrupt:
        logger.debug("services_logs_interrupted")


def rotated_services(root: Path) -> list[ServiceDefinition]:
    """The enabled services, each saying how it takes a new credential without containers.

    A credential that a service writes to its own data on every start (``dev.sets_at_start``)
    only needs a restart here, whatever its container needs.
    """
    services = []
    for service in _selected(_enabled(root)):
        variables = dict(service.env_vars or {})
        for name in service.dev.get("sets_at_start") or ():
            variables[name] = {**variables[name], "rotate": "restart"}
        services.append(replace(service, env_vars=variables))
    return services


class ProcessStack:
    """The project's running processes, for ``phlo secrets rotate`` and ``phlo backup``."""

    def __init__(self, root: Path) -> None:
        """Address the processes of the project at ``root``."""
        self.root = root

    def running_services(self) -> list[str]:
        """The services whose process is alive."""
        return sorted(_running(_load_native_state(self.root)))

    def recreate(self, services: Sequence[str]) -> None:
        """Restart ``services`` with the project's present settings."""
        from phlo.secret_rotation import RotationError

        if not services:
            return  # To stop and start, no name at all means every service.

        try:
            # Progress goes to standard error: standard output may be a JSON result.
            with redirect_stdout(sys.stderr):
                stop(services)
                start(services)
        except click.ClickException as exc:
            raise RotationError(exc.format_message()) from exc

    def stop(self, services: Sequence[str]) -> None:
        """Stop ``services`` and wait until they are gone."""
        self._change(stop, services)

    def start(self, services: Sequence[str]) -> None:
        """Start ``services``, with what they need, and wait until they answer."""
        self._change(start, services)

    @staticmethod
    def _change(change: Callable[[Sequence[str]], object], services: Sequence[str]) -> None:
        from phlo.backup.stack import StackError

        if not services:
            return
        try:
            with redirect_stdout(sys.stderr):
                change(services)
        except click.ClickException as exc:
            raise StackError(exc.format_message()) from exc

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        """The services that are not running.

        A start already waits until each one with an address answers. One without, such as a
        worker, can still stop while it reads its settings, so it is watched for some seconds.
        """
        known = ServiceDiscovery().discover()
        silent = {name for name in services if not known[name].dev.get("health_check")}
        until = monotonic() + min(timeout, _WATCH_SECONDS)
        while True:
            stopped = set(services) - set(self.running_services())
            if not silent - stopped or monotonic() >= until:
                return sorted(stopped)
            sleep(0.25)

    def last_words(self, service: str) -> list[str]:
        """The last lines a service wrote."""
        path = self.root / ".phlo" / "native-logs" / f"{service}.log"
        if not path.is_file():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-_LAST_LINES:]

    def exec_input(
        self, service: str, argv: Sequence[str], *, input: str | None, user: str | None = None
    ) -> CommandResult:
        """Run a command here with the environment the service's process gets."""
        environment = NativeProcessManager(self.root).environment_of(
            ServiceDiscovery().discover()[service], native_service_values(self.root)(service)
        )
        completed = subprocess.run(
            list(argv),
            cwd=self.root,
            env=environment,
            input=input,
            capture_output=True,
            text=True,
            timeout=_COMMAND_SECONDS,
            check=False,
        )
        return CommandResult(completed.returncode, completed.stdout, completed.stderr)

    def run_input(self, service: str, argv: Sequence[str], *, input: str | None) -> CommandResult:
        """Run a command here with the environment the service's process gets."""
        return self.exec_input(service, argv, input=input)
