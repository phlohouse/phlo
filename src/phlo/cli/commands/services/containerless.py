"""Run a project's services as processes instead of containers, for ``phlo services``.

``infrastructure: {container_backend: none}`` in phlo.yaml asks for this, and ``phlo init``
writes it for a stack whose data and orchestrator are on this machine. Each service runs the
command under ``dev`` in its manifest, with the packages it names there. Only the services
phlo.yaml enables run, and what they need. A tool that only runs in a container does so
beside them (``container_tools``); without one, no container runtime is needed.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep
from typing import TYPE_CHECKING
from uuid import uuid4

import click

from phlo.cli import show
from phlo.cli.commands.services import container_tools, processes, tool_containers
from phlo.cli.commands.services.change_plan import (
    Part,
    ServiceChange,
    add_what_is_missing,
    with_added,
    with_removed,
)
from phlo.cli.commands.services.first_start import NotStarted
from phlo.cli.commands.services.init import set_up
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
)
from phlo.cli.commands.services.project_before import ProjectBefore
from phlo.cli.commands.services.required_env import _preflight_required_env_vars
from phlo.cli.commands.services.running import project_volumes, remove_new_volumes
from phlo.cli.commands.services.tool_containers import containers_in, is_process
from phlo.cli.commands.services.tool_use import refuse_no_use
from phlo.cli.commands.services.utils import (
    PlannedStack,
    _load_native_state,
    project_settings,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import confirm_action, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.layout import ACCESS, OLD_ACCESS, access_files_to_move, env_defaults_path
from phlo.config.project_file import (
    FileChange,
    changed_names,
    read_project_files,
)
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import steps
from phlo.installed_packages import installed_packages
from phlo.logging import get_logger
from phlo.plugins.compose.beside_processes import is_job
from phlo.plugins.compose.native import NativeProcessManager, forget_stopped, stopped_processes
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.plugins.discovery.tool_card import ToolCard
from phlo.plugins.registry_client import list_registry_plugins
from phlo.project_layout import DOMAINS, refuse_old_layout
from phlo.upgrade.engine import CommandResult

if TYPE_CHECKING:
    from phlo.backup.stack import ComposeStack
    from phlo.secret_rotation import RotationStack

logger = get_logger(__name__)

_STARTUP_SECONDS = 120
_NAME_WITHIN = 15
_COMMAND_SECONDS = 600
# How long a service that answers nowhere has to stay up before it counts as started.
_WATCH_SECONDS = 5
_LAST_LINES = 10


def running(root: Path) -> list[str]:
    """The project's services that run now: its processes, and its tools in containers."""
    return sorted({*processes.running(root), *tool_containers.running(root)})


def process_services(root: Path) -> list[str]:
    """The enabled services, and those they need, that are processes here."""
    return [service.name for service in _selected(_enabled(root)) if is_process(service)]


def stopped(names: Iterable[str] = ()) -> list[str]:
    """The enabled services, and those they need, that are not running."""
    names, root = list(names), Path.cwd()
    up, lasting = running(root), tool_containers.lasting(root)
    return [
        service.name
        for service in _selected(_enabled(root))
        if service.name not in up
        and (not names or service.name in names)
        and (is_process(service) or service.tool is not None or service.name in lasting)
    ]


def stop(names: Iterable[str] = (), *, asked: bool = False) -> list[str]:
    """Stop the named services, or all; what others need stops last. Returns the stopped ones."""
    names = list(names)
    return [
        *container_tools.stop(Path.cwd(), names, asked=asked),
        *processes.stop(names, asked=asked),
    ]


def _named(names: Iterable[str]) -> list[str]:
    """The services that these names stand for: a tool can have a name of its own."""
    known = ServiceDiscovery().discover()
    found: list[str] = []
    for name in names:
        tools = [item.name for item in known.values() if item.tool and item.tool.add_as == name]
        found += [name] if name in known or not tools else tools
    return list(dict.fromkeys(found))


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


def _change(
    changed: dict, *, starting: Collection[str] = (), stopping: Collection[str] = ()
) -> tuple[ServiceChange, PlannedStack]:
    """What going to the settings ``changed`` does here, worked out without changing anything."""
    root = Path.cwd()
    known = ServiceDiscovery().discover()
    config = project_settings(root)
    enabled = _enabled(root)
    after_names = (set(enabled) | set(starting)) - set(stopping)
    before = container_tools.plan(root, _selected(enabled), config)
    after = container_tools.plan(root, _selected(sorted(after_names)), changed)
    up = running(root)
    new = [item for item in _selected(starting) if item.name not in up]
    rendered = after.rendered() if after.compose else {}
    jobs = {name for name, spec in rendered.items() if is_job(spec)}
    packages = _missing_packages(_selected(starting))
    again = set(container_tools.restarts(root, before, after, up, packages=bool(packages)))
    change = ServiceChange(
        starts=_parts(item for item in new if item.name not in jobs),
        prepares=_parts(item for item in new if item.name in jobs),
        stops=_parts(known[name] for name in sorted(stopping) if name in up),
        restarts=_parts(known[name] for name in sorted(again - set(stopping))),
        packages=packages,
        settings=_settings(changed),
    )
    if new:
        add_what_is_missing(change, after, changed, root / ".phlo", {item.name for item in new})
    tools = containers_in(new)
    if tools and (why := container_tools.why_no_containers()):
        change.no_containers = why
    return change, after


def package_readers(root: Path) -> list[Part]:
    """The running processes that see a change of the project's packages once they start again."""
    stack = container_tools.plan(root, _selected(_enabled(root)), project_settings(root))
    names = container_tools.restarts(root, stack, stack, processes.running(root), packages=True)
    known = ServiceDiscovery().discover()
    return _parts(known[name] for name in names)


def check_add(names: list[str]) -> ServiceChange:
    """What adding these would change. Nothing is changed or installed."""
    from phlo.cli.commands.services.uninstalled import packages_of

    if not names:
        raise click.ClickException("Specify a service name.")
    names = _named(names)
    known = ServiceDiscovery().discover()
    changed = with_added(project_settings(Path.cwd()), names, known)
    if missing := [name for name in names if name not in known]:
        return ServiceChange(
            packages=packages_of(missing),
            settings=_settings(changed),
            complete=False,
            no_containers=container_tools.why_no_containers() if _cards_to_come(missing) else None,
        )
    return _change(changed, starting=names)[0]


def _cards_of(services: Iterable[ServiceDefinition]) -> list[ToolCard]:
    return [service.tool for service in containers_in(services) if service.tool]


def _cards_to_come(names: Iterable[str]) -> list[ToolCard]:
    """The tools among ``names`` whose package is not installed; they run in containers.

    A service that can run as a process comes with the packages of this kind of project.
    """
    known = ServiceDiscovery().discover()
    cards = [
        plugin.tool
        for plugin in list_registry_plugins()
        if plugin.name in names and plugin.name not in known and plugin.tool
    ]
    for card in cards:
        refuse_no_use(card, containers=False)
    return cards


def _require_engine(tools: list[ToolCard]) -> None:
    """Refuse a tool that runs in a container on a computer that cannot run one now."""
    if tools and (why := container_tools.why_no_containers()):
        raise container_tools.no_containers_error(tools, why)


def _refuse_impossible(change: ServiceChange) -> None:
    """Say what is in the way of a change before anything is changed."""
    if change.no_containers:
        known = ServiceDiscovery().discover()
        _require_engine(_cards_of(known[part.name] for part in change.starts))
    if change.taken_ports:
        raise change.port_taken()


def add(names: list[str], *, start_now: bool = True) -> dict[str, object]:
    """Install services, enable them in phlo.yaml and start them.

    When a new service does not start, the project is put back as it was.
    """
    from phlo.config.project import clear_config_cache

    if not names:
        raise click.ClickException("Specify a service name.")
    root = Path.cwd()
    before = ProjectBefore.of(root)
    already = set(running(root))
    installed = set(before.packages)
    known = ServiceDiscovery().discover()
    # Before anything is installed; what a new package brings with it is looked at after.
    cards = _cards_to_come(names)
    if start_now and all(name in known for name in _named(names)):
        cards = _cards_of(_selected(_named(names)))
    if start_now:
        _require_engine(cards)
    _install(_named(names))
    try:
        names = _named(names)
        added = set(installed_packages()) - installed
        config = project_settings(root)
        change, stack = _change(
            with_added(config, names, ServiceDiscovery().discover()), starting=names
        )
        if added:
            again = container_tools.restarts(
                root, stack, stack, set(processes.running(root)), packages=True
            )
            change.restarts = _parts(
                service
                for name, service in ServiceDiscovery().discover().items()
                if name in {*again, *(part.name for part in change.restarts)}
            )
        if start_now:
            _refuse_impossible(change)
    except click.ClickException:
        # The project keeps no package it cannot use.
        before.put_back()
        raise
    result: dict[str, object] = {
        "profiles": [],
        "services": names,
        "enabled": names,
        "installed_packages": bool(added),
        "started": False,
    }
    before.keep_generated(root / ".phlo", stack)
    steps.step("Put it in the project")
    # Asked by name, since the project says it has no containers until its first tool is there.
    engine = container_tools.engine() if stack.compose and start_now else None
    volumes = project_volumes(get_project_name(), engine=engine) if engine else None
    write_settings(root, change.settings)
    clear_config_cache()
    show.detail(f"Updated: {changed_names(change.settings)}")
    restarts = [part.name for part in change.restarts]
    given_new: list[str] = []

    def give_new_settings() -> None:
        given_new.extend(restarts)
        processes.restart(restarts)

    try:
        set_up()
        if start_now:
            # Those that run get their new settings once the new ones answer, so that nothing
            # else has noticed a service that did not start.
            start(names, restart_others=give_new_settings)
            result["started"] = True
    except (click.ClickException, NotStarted) as exc:
        steps.went_wrong()
        steps.step("Put the project back as it was")
        if new := set(processes.running(root)) - already:
            processes.stop(sorted(new))
        if engine:
            try:
                container_tools.clear(root, already)
            except click.ClickException as left:
                show.warning(left.format_message())
            remove_new_volumes(get_project_name(), volumes, engine=engine)
        before.put_back()
        clear_config_cache()
        # Those that have their new settings already get the old ones back.
        down = set(restarts) - set(processes.running(root))
        if again := already & (down | set(given_new)):
            processes.restart(again)
        steps.worked()
        why, details, run = show.parts_of(exc)
        raise user_error(
            why,
            details=[*details, "", "Nothing in the project was changed."],
            run=run,
            reason_code="service_not_started",
        ) from exc
    return result


def refuse_options(names: Collection[str], options: Mapping[str, object]) -> None:
    """Refuse the options for containers. ``--build`` is for the tools, when there are any."""
    given = dict(options)
    if given.get("--build") and containers_in(_selected(names or _enabled(Path.cwd()))):
        del given["--build"]
    processes.refuse_container_options(given)


def has_services(root: Path) -> bool:
    """Whether the project enabled any service."""
    return bool(_selected(_enabled(root)))


def start(
    names: Iterable[str] = (),
    *,
    detach: bool = True,
    timeout: float | None = None,
    build: bool = False,
    restart_others: Callable[[], None] = lambda: None,
) -> None:
    """Start the named services, or all that are enabled, with what they need.

    ``restart_others`` gives services that run already what they need to know the new ones. It
    runs once those answer, before the last steps of a tool's setup, which may ask the others.
    """
    root = Path.cwd()
    names = list(names)
    # Access files first: the move into domain folders renames the permissions in them.
    with _access_files_moved(root), _in_domain_folders(root):
        started = _start(root, names, timeout, build, restart_others)
    if started and not detach:
        services, tools = started
        show.afterwards(
            lambda: _watch_native_services(
                services,
                root,
                stop_others=lambda: container_tools.stop(root, tools) if tools else None,
            )
        )


@contextmanager
def _in_domain_folders(root: Path) -> Generator[None]:
    """Move a project of an older phlo into its domain folders, after an update of the packages.

    An upgrade runs the code of the older phlo, which cannot know of it. When nothing starts,
    the files go back, since the packages of before read the old folders.
    """
    from phlo.codemods import domains
    from phlo.config.project import clear_config_cache

    try:
        refuse_old_layout(root)
    except PhloConfigError:
        said = "Moving the project's code into a folder for each domain"
    else:
        yield
        return
    show.detail(said)
    steps.part(said)
    try:
        with domains.moved(root) as planned:
            clear_config_cache()
            yield
    finally:
        clear_config_cache()
    for note in planned.notes:
        show.warning(note)
        # An upgrade does not show what this command prints.
        logger.warning("domain_folders_note", note=note)
    show.fact(
        "Moved",
        f"the project's code is in {DOMAINS}/ now, where phlo reads it\n"
        "look at the changes with git status, and commit them",
    )


def _start(
    root: Path,
    names: list[str],
    timeout: float | None,
    build: bool,
    restart_others: Callable[[], None],
) -> tuple[list[ServiceDefinition], set[str]] | None:
    """Start the services and wait for them.

    Returns the processes and the tools' names, or None when the project has no service.
    """
    services = _selected(names or _enabled(root))
    tools = {service.name for service in containers_in(services)}
    if not services:
        return None
    if _is_set_up(root, services):
        # What phlo.yaml says now, such as another port, without a separate step.
        write_defaults(root)
    else:
        set_up()
    _preflight_required_env_vars(phlo_dir=root / ".phlo", project_root=root, services=services)
    if not names:
        gone = set(stopped_processes(root)) - {service.name for service in services}
        if gone:  # No names would mean all of them.
            forget_stopped(root, gone)
    if names:
        # What the named services need keeps running when it already does.
        running = set(_running(_load_native_state(root)))
        services = [item for item in services if item.name in names or item.name not in running]
    services = [item for item in services if item.name not in tools]
    show = any(service.name == "observatory" for service in services)
    # Wait for the dashboard before following: following only ends with Ctrl-C.
    from phlo.cli.commands.helper import start_with_services
    from phlo.hostjobs.usage import someone_looks

    try:
        if services:
            _start_native_processes(
                services,
                get_project_name(),
                uuid4().hex,
                True,
                True,
                lambda _names: None,
                ready_timeout=timeout,
            )
    finally:
        # Observatory asks it for what only this machine can do, also when a service fails.
        start_with_services(root, {service.name for service in services})
    if tools:
        # After the processes, which they may need, and which run without any engine.
        container_tools.start(root, tools, build=build, restart_processes=restart_others)
    else:
        restart_others()
    # So that the helper knows at once where each of them is now.
    someone_looks(root)
    if show:
        _show_observatory(root, timeout or _STARTUP_SECONDS)
    return services, tools


def write_defaults(root: Path) -> None:
    """Make the generated settings again from what phlo.yaml says now."""
    stack = container_tools.plan(root, _selected(_enabled(root)), project_settings(root))
    env_defaults_path(root / ".phlo").write_text(stack.env, encoding="utf-8")
    container_tools.write(root, stack)


@contextmanager
def _access_files_moved(root: Path) -> Generator[None]:
    """Put roles and their rules where this phlo reads them, after an update of the packages.

    When nothing starts, they go back with their old text, since the packages of before read them.
    With containers `phlo services upgrade` does it, with the files that it generates.
    """
    moves = access_files_to_move(root)
    kept = {old: old.read_bytes() for old in moves}
    for old, new in moves.items():
        new.parent.mkdir(exist_ok=True)
        old.rename(new)
    try:
        yield
    except BaseException:
        for old, new in moves.items():
            new.rename(old)
            old.write_bytes(kept[old])
        raise
    if moves:
        show.fact(
            "Moved",
            f"who may do what went from {OLD_ACCESS}/ to {ACCESS}/, where phlo now reads it\n"
            f"commit {ACCESS}/ with the project",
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
    from phlo.config.sharing import shared
    from phlo.infrastructure.sign_in import api_port, observatory_port

    if (sharing := shared(root)) is not None:
        show.fact("Open", sharing.url, first=True)
        show.fact("Access", "the people you share it with")
        return
    api = f"http://127.0.0.1:{api_port(root)}"
    web = f"http://127.0.0.1:{observatory_port(root)}"
    if get_authentication_config(root).get("provider") != "static":
        show.fact("Open", web, first=True)
    else:
        wait_for_dashboard(root / ".phlo", get_default_environment(root), api, web, timeout=timeout)
    _show_name(root)
    if not any((root / DOMAINS).glob("*/*/*.py")):
        show.then("phlo pipeline create", "load your first table")


def _show_name(root: Path) -> None:
    """Say by which name Observatory opens too, once the helper serves it."""
    from phlo.config.project import load_project_model
    from phlo.hostjobs import names

    if not (names.are_on(root) and load_project_model(root).helper):
        return
    until = monotonic() + _NAME_WITHIN
    while monotonic() < until:
        if address := names.addresses(root).get("observatory"):
            show.fact("By name", address)
            return
        sleep(0.25)
    show.detail("It has no name now: `phlo services ports` shows the names once they answer.")


def _going(name: str) -> list[ServiceDefinition]:
    """The service and what only it needed, or an error when it cannot go."""
    enabled = _enabled(Path.cwd())
    asked = name
    name = next((found for found in _named([name]) if found in enabled), asked)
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
            if not services[item]:
                services.pop(item)
    for key in ("enabled", "disabled"):
        if not services[key]:
            services.pop(key)
    if not services:
        config.pop("services")
    return config


def check_remove(name: str) -> ServiceChange:
    """What removing the service would change. Nothing is changed."""
    going = [service.name for service in _going(name)]
    return _change(_without(going), stopping=going)[0]


def remove(name: str, *, keep_running: bool, yes: bool) -> list[str]:
    """Take a service out of phlo.yaml and stop it, with what only it needed."""
    from phlo.config.project import clear_config_cache

    root = Path.cwd()
    going = [service.name for service in _going(name)]
    tools = [item for item in tool_containers.names(root) if item in going]
    if tools and keep_running:
        raise click.UsageError(f"--keep-running is for processes, and {name} is in a container.")
    if tools and (why := container_tools.why_no_containers()):
        # Its container would come back with the engine, and nothing here would know of it.
        raise user_error(
            f"{name} runs in a container, so removing it needs Docker or Podman",
            details=[why],
            run="phlo doctor",
            reason_code="container_backend_unavailable",
        )
    change, stack = _change(_without(going), stopping=going)
    if not yes:
        show.line(f"This removes {show.names(going)}. Its data is kept.", err=True)
    confirm_action(f"Remove {name}?", yes=yes, abort=True)
    if not keep_running:
        processes.stop(going)
    forget_stopped(root, going)
    steps.step("Take it out of the project")
    write_settings(root, change.settings)
    clear_config_cache()
    if stack.compose or tools:
        container_tools.write(root, stack)
    if change.restarts:
        env_defaults_path(root / ".phlo").write_text(stack.env, encoding="utf-8")
        processes.restart(part.name for part in change.restarts)
    return going


def logs(names: list[str], *, follow: bool, tail: int) -> None:
    """Print what services wrote, newest last, and with ``follow`` what they write next."""
    from phlo.cli.infrastructure.compose import compose_base_cmd

    root, names = Path.cwd(), _named(names)
    folder = Path.cwd() / ".phlo" / "native-logs"
    files = {path.stem: path for path in sorted(folder.glob("*.log"))}
    tools = tool_containers.names(root)
    if unknown := [name for name in names if name not in files and name not in tools]:
        raise user_error(
            f"no log for {', '.join(unknown)}",
            details=[f"Services with logs: {', '.join([*files, *tools]) or 'none'}"],
            run="phlo services status",
        )
    chosen = [files[name] for name in names if name in files] if names else list(files.values())
    commands = []
    if chosen:
        commands.append(["tail", "-n", str(tail), *(["-F"] if follow else []), *map(str, chosen)])
    if wanted := [name for name in tools if not names or name in names]:
        rendered = tool_containers.rendered(root)
        profiles = sorted({p for name in wanted for p in rendered[name].get("profiles") or ()})
        base = compose_base_cmd(
            phlo_dir=root / ".phlo", project_name=get_project_name(), profiles=profiles
        )
        said = ["logs", "--tail", str(tail), *(["--follow"] if follow else [])]
        commands.append([*base, *said, *wanted])
    if not commands:
        show.line("No service has run here yet.")
        return
    try:
        if follow:
            # Side by side, since neither ends by itself.
            for reading in [subprocess.Popen(command) for command in commands]:
                reading.wait()
        else:
            for command in commands:
                subprocess.run(command, check=False)
    except KeyboardInterrupt:
        logger.debug("services_logs_interrupted")


def _said(failure: Exception) -> str:
    return failure.format_message() if isinstance(failure, click.ClickException) else str(failure)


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
    """The project's processes and its tools in containers, as one stack.

    For what works on running services, such as ``phlo secrets rotate`` and ``phlo backup``.
    """

    def __init__(self, root: Path) -> None:
        """Address the services of the project at ``root``."""
        self.root = root

    def _tool(self, service: str) -> RotationStack | None:
        """The stack of containers that runs ``service``, or None for a process."""
        found = tool_containers.names(self.root)
        return tool_containers.stack(self.root) if service in found else None

    def containers(self) -> ComposeStack | None:
        """The tools in containers, for a backup of what they keep in volumes."""
        from phlo.backup.stack import ComposeStack

        if not tool_containers.names(self.root):
            return None
        return ComposeStack(self.root, beside_processes=True)

    def running_services(self) -> list[str]:
        """The services that run now."""
        return running(self.root)

    def recreate(self, services: Sequence[str]) -> None:
        """Restart ``services`` with the project's present settings."""
        from phlo.secret_rotation import RotationError

        if not services:
            return  # To stop and start, no name at all means every service.

        try:
            # Progress goes to standard error: standard output may be a JSON result.
            with show.aside(), redirect_stdout(sys.stderr):
                stop(services)
                start(services)
        except (click.ClickException, NotStarted) as exc:
            raise RotationError(_said(exc)) from exc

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
            with show.aside(), redirect_stdout(sys.stderr):
                change(services)
        except (click.ClickException, NotStarted) as exc:
            raise StackError(_said(exc)) from exc

    def wait_healthy(self, services: Sequence[str], timeout: float) -> list[str]:
        """The services that are not running.

        A start already waits until each one with an address answers. One without, such as a
        worker, can still stop while it reads its settings, so it is watched for some seconds.
        """
        known = ServiceDiscovery().discover()
        tools = set(tool_containers.lasting(self.root)).intersection(services)
        if tools and (stack := tool_containers.stack(self.root)):
            unhealthy = stack.wait_healthy(sorted(tools), timeout)
            rest = [name for name in services if is_process(known[name])]
            return sorted([*unhealthy, *(self.wait_healthy(rest, timeout) if rest else [])])
        silent = {name for name in services if not known[name].dev.get("health_check")}
        until = monotonic() + min(timeout, _WATCH_SECONDS)
        while True:
            stopped = set(services) - set(self.running_services())
            if not silent - stopped or monotonic() >= until:
                return sorted(stopped)
            sleep(0.25)

    def last_words(self, service: str) -> list[str]:
        """The last lines a service wrote."""
        if tool := self._tool(service):
            return tool.last_words(service)
        path = self.root / ".phlo" / "native-logs" / f"{service}.log"
        if not path.is_file():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-_LAST_LINES:]

    def exec_input(
        self, service: str, argv: Sequence[str], *, input: str | None, user: str | None = None
    ) -> CommandResult:
        """Run a command with the environment of the service: here, or in its container."""
        if tool := self._tool(service):
            return tool.exec_input(service, argv, input=input, user=user)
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
        """Run a command with the environment of the service: here, or in a container like its own."""
        if tool := self._tool(service):
            return tool.run_input(service, argv, input=input)
        return self.exec_input(service, argv, input=input)
