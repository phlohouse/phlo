"""Services that run as processes on this machine: select, start, watch and stop them.

Both ``phlo services start --native`` and a project without containers use this. The tools
that such a project runs in containers are in ``container_tools``.
"""

from __future__ import annotations

import asyncio
import os
import signal
import time
from collections.abc import Callable, Collection, Coroutine, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import click
import yaml

from phlo.cli.commands.services import tool_containers
from phlo.cli.commands.services.common import (
    load_enabled_service_names,
    parse_service_args,
)
from phlo.cli.commands.services.tool_containers import (
    handed_to_processes,
    is_process,
    reached_from_here,
)
from phlo.cli.commands.services.tool_use import refuse_no_use
from phlo.cli.commands.services.utils import (
    _emit_service_lifecycle_events,
    _get_service_overrides,
    _load_native_state,
    _run_service_hooks,
    _save_native_state,
    _stop_native_processes,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import (
    user_error,
)
from phlo.config.layout import env_defaults_path
from phlo.config.project_file import read_project_document
from phlo.config.project_secrets import (
    project_env_layers,
)
from phlo.logging import get_logger
from phlo.plugins.compose.native import forget_stopped, note_stopped, stopped_processes
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

if TYPE_CHECKING:
    from phlo.plugins.compose.native import NativeProcessManager

logger = get_logger(__name__)


PROJECT_FILE = "phlo.yaml"


def refuse_container_options(options: Mapping[str, object]) -> None:
    """Refuse the options that only mean something to a container runtime."""
    if used := [name for name, value in options.items() if value]:
        raise click.UsageError(
            f"{', '.join(used)} needs containers, and this project runs without them "
            f"(infrastructure.container_backend is none in {PROJECT_FILE})."
        )


def _enabled(root: Path) -> list[str]:

    return sorted(load_enabled_service_names(root))


def _needs(service: ServiceDefinition) -> list[str]:
    """The services that must run before ``service`` when it is a process."""
    needs = service.dev.get("depends_on")
    return list(service.depends_on if needs is None else needs)


def _refuse_container(service: ServiceDefinition, wanted_by: ServiceDefinition | None) -> None:
    """Refuse a container that has no place beside processes.

    A tool someone adds may be one, with its helpers. The parts of a lakehouse in containers,
    such as its query engine, are not what this lakehouse is made of.
    """
    card = service.tool
    if card is not None:
        refuse_no_use(card, containers=False)
    if card is None and (wanted_by is None or is_process(wanted_by) or service.default):
        why = f"{service.name} only runs in a container"
        why += f", and {wanted_by.name} needs it" if wanted_by else ""
    elif service.requires:
        roles = ", ".join(role.replace("_", " ") for role in service.requires)
        why = f"{service.name} needs a service of its own kind of lakehouse: {roles}"
    else:
        return
    raise _containers_required(why)


def _containers_required(why: str) -> click.ClickException:
    return user_error(
        why,
        details=[
            "To run this project's services in containers, set "
            f"infrastructure.container_backend to docker or podman in {PROJECT_FILE}, then run "
            "phlo services init."
        ],
        reason_code="containers_required",
    )


def with_needs(
    names: Iterable[str], known: Mapping[str, ServiceDefinition], orchestrator: str
) -> list[ServiceDefinition]:
    """The named services and what they need, each after its own needs.

    For a project whose own services are processes. A service that shows or starts runs also
    needs whatever runs them, and a tool that people use in Observatory needs Observatory.
    """
    ordered: dict[str, ServiceDefinition] = {}

    def add(name: str, wanted_by: str | None) -> None:
        if name in ordered:
            return
        service = known.get(name)
        if service is None:
            raise click.ClickException(
                f"{wanted_by} needs {name}, which no installed package provides."
                if wanted_by
                else f"Unknown service: {name}"
            )
        if is_process(service):
            needs = _needs(service)
        else:
            _refuse_container(service, known.get(wanted_by or ""))
            shown_in = ["observatory"] if service.tool and service.tool.page else []
            needs = [*service.depends_on, *shown_in]
        for needed in needs:
            add(needed, name)
        ordered[name] = service
        if "orchestrator" in service.client_of:
            for other in known.values():
                if other.orchestrator == orchestrator:
                    add(other.name, name)

    for name in names:
        add(name, None)
    return list(ordered.values())


def _selected(names: Iterable[str]) -> list[ServiceDefinition]:
    from phlo.orchestrators.selection import active_orchestrator_name

    return with_needs(names, ServiceDiscovery().discover(), active_orchestrator_name())


def _running(state: Mapping[str, dict]) -> list[str]:
    return [name for name, entry in state.items() if _pid_running(entry.get("pid"))]


def stop(names: Iterable[str] = (), *, asked: bool = False) -> list[str]:
    """Stop the named services, or all; what others need stops last. Returns the stopped ones.

    ``asked`` is for someone who wants them down, and not for a command that starts them again.
    """
    names = list(names)
    # Kept in the order they started, so the reverse is safe.
    state = _load_native_state(Path.cwd())
    started = sorted(state, key=lambda name: state[name].get("started_at") or 0, reverse=True)
    targets = [name for name in started if not names or name in names]
    if targets:
        click.echo(f"Stopping {', '.join(targets)}...")
        _stop_native_services(Path.cwd(), tuple(targets), uuid4().hex)
    if asked:
        note_stopped(Path.cwd(), set(targets) - set(running(Path.cwd())))
    return targets


def running(root: Path) -> list[str]:
    """The services that are processes now, also in a project that can use containers."""
    return sorted(_running(_load_native_state(root)))


def own(root: Path) -> list[str]:
    """The services that are processes here: those that run, and those someone stopped."""
    return sorted({*running(root), *stopped_processes(root)})


def _in_order(names: Collection[str]) -> list[ServiceDefinition]:
    """The named services, each after those that it needs. Any other can be a container."""
    from phlo.orchestrators.selection import active_orchestrator_name

    known = ServiceDiscovery().discover()
    orchestrator = active_orchestrator_name()
    seen: set[str] = set()
    ordered: list[ServiceDefinition] = []

    def add(name: str) -> None:
        if name in seen or name not in known:
            return
        seen.add(name)
        service = known[name]
        for needed in _needs(service):
            add(needed)
        if name in names:
            ordered.append(service)
        if "orchestrator" in service.client_of:
            for other in known.values():
                if other.orchestrator == orchestrator:
                    add(other.name)

    for name in sorted(names):
        add(name)
    return ordered


def restart(names: Iterable[str]) -> None:
    """Stop services that are processes and start them again, with the present settings."""
    names = set(names)
    if not names:
        return  # To stop, no name at all means every service.
    again = _in_order(names)
    stop(names)
    _start_native_processes(again, get_project_name(), uuid4().hex, True, True, lambda _names: None)
    if gone := names - set(running(Path.cwd())):
        raise click.ClickException(f"{', '.join(sorted(gone))} did not start again.")


def runnable() -> dict[str, ServiceDefinition]:
    """The installed services that can run here, and the tools this project has in containers."""
    in_containers = tool_containers.lasting(Path.cwd())
    return {
        name: service
        for name, service in ServiceDiscovery().discover().items()
        if is_process(service) or name in in_containers
    }


def running_ports(root: Path) -> dict[str, dict]:
    """The running services, in the form the commands use for running containers."""
    return {
        name: {"status": "running", "ports": []}
        for name in sorted({*running(root), *tool_containers.running(root)})
    }


def _load_native_env_overrides(project_root: Path) -> dict[str, str]:
    """Load project env values for native service subprocesses.

    A variable exported in the shell wins over the project's files, as it does in Compose.
    """
    env_values: dict[str, str] = {}
    for _, values in project_env_layers(project_root / ".phlo"):
        for key, value in values.items():
            env_values[key.strip()] = os.environ.get(key.strip(), value)
    return env_values


def _native_service_environment(project_root: Path) -> dict[str, dict[str, str]]:
    """Each service's phlo.yaml ``environment``, as Compose gives its container.

    Native processes get the same values, after the project env files.
    """
    from phlo.plugins.compose.env import normalize_env_overrides

    result: dict[str, dict[str, str]] = {}
    for name, override in _get_service_overrides(_load_project_config(project_root)).items():
        environment = override.get("environment")
        if isinstance(environment, dict):
            result[name] = normalize_env_overrides(environment)
    return result


def _load_project_config(project_root: Path) -> dict[str, Any]:
    """Load project config for service startup checks."""
    config_file = project_root / "phlo.yaml"
    if not config_file.exists():
        return {}

    try:
        return read_project_document(project_root)
    except (OSError, yaml.YAMLError):
        logger.warning(
            "services_start_config_read_failed",
            config_file=str(config_file),
            exc_info=True,
        )
        return {}


def _report_native_start(
    project_name: str,
    native_to_start: list[ServiceDefinition],
    started: dict[str, dict],
    failed: list[str],
) -> None:
    logger.info(
        "services_start_native_completed",
        project_name=project_name,
        requested_count=len(native_to_start),
        started_count=len(started),
        failed_count=len(failed),
        service_names=[svc.name for svc in native_to_start],
    )
    click.echo("")
    if started:
        click.echo(f"Native services started: {', '.join(started)}")
    else:
        click.echo("No native services started.")
    if failed:
        click.echo(f"Native services failed: {', '.join(failed)}", err=True)
        raise click.ClickException(f"native services failed to start: {', '.join(failed)}")


def _watch_native_services(
    native_to_start: list[ServiceDefinition],
    project_root: Path,
    *,
    stop_others: Callable[[], object] = lambda: None,
) -> None:
    def _stop_and_exit(_signum=None, _frame=None) -> None:
        """Stop native services for this invocation and exit cleanly."""
        click.echo("\nStopping native services...")
        stop_others()
        if native_to_start:  # No names would mean all of them.
            _stop_native_processes(project_root, [svc.name for svc in native_to_start])
        raise SystemExit(0)

    old_sigterm = signal.signal(signal.SIGTERM, _stop_and_exit)
    try:
        click.echo("Press Ctrl+C to stop native services...")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        _stop_and_exit()
    finally:
        signal.signal(signal.SIGTERM, old_sigterm)


def _run_native_startup(
    _interrupt_native_startup: Callable[..., None],
    start_native_services: Callable[[], Coroutine[Any, Any, tuple[dict[str, dict], list[str]]]],
    _current_invocation_state: Callable[[], dict[str, dict]],
    invocation_started_names: set[str],
    project_root: Path,
    project_name: str,
    dev_manager: NativeProcessManager,
) -> tuple[dict[str, dict], list[str]]:
    """Restore signal handling and clean only this invocation after interrupted startup."""

    old_sigterm = signal.signal(signal.SIGTERM, _interrupt_native_startup)
    try:
        started, failed = asyncio.run(start_native_services())
    except (KeyboardInterrupt, SystemExit):
        current_state = _current_invocation_state()
        tracked_names = invocation_started_names | set(current_state)
        if current_state:
            persisted_state = _load_native_state(project_root)
            persisted_state.update(current_state)
            _save_native_state(project_root, persisted_state)
        logger.warning(
            "services_start_native_interrupted",
            project_name=project_name,
            started_service_names=sorted(tracked_names),
        )
        try:
            asyncio.run(dev_manager.stop_all())
        except BaseException:
            logger.exception(
                "services_start_native_interrupt_cleanup_failed",
                project_name=project_name,
            )
        finally:
            _stop_native_processes(project_root, sorted(tracked_names))
            # Fallback cleanup kills by PID; reap the manager's handles.
            for name in tracked_names:
                native_process = dev_manager.get_process(name)
                if native_process is not None and not native_process.is_running:
                    native_process.process.wait()
        raise click.ClickException(
            "Native startup interrupted; current invocation services were stopped."
        ) from None
    finally:
        signal.signal(signal.SIGTERM, old_sigterm)
    return started, failed


def _start_native_processes(
    native_to_start: list[ServiceDefinition],
    project_name: str,
    lifecycle_request_id: str,
    skip_docker_compose: bool,
    detach: bool,
    _stop_docker_services: Callable[[set[str]], None],
    *,
    ready_timeout: float | None = None,
) -> bool:
    """Start native processes; return whether native-only mode completes the command."""
    from phlo.plugins.compose.native import START_SECONDS, NativeProcessManager

    project_root = Path.cwd()
    dev_manager = NativeProcessManager(
        project_root,
        log_dir=project_root / ".phlo" / "native-logs",
        start_seconds=ready_timeout or START_SECONDS,
    )

    # Avoid port collisions by ensuring any previously-started Docker containers for the
    # target native services are stopped before launching subprocesses.
    if not skip_docker_compose and native_to_start:
        _stop_docker_services({svc.name for svc in native_to_start})

    # Avoid port collisions by stopping previously-started native processes for the
    # target services (do not stop unrelated native services).
    _stop_native_processes(project_root, [svc.name for svc in native_to_start])

    click.echo("")
    if native_to_start:
        click.echo(f"Starting native services: {', '.join(s.name for s in native_to_start)}...")
    else:
        click.echo("No native services to start.")

    async def start_native_services():
        return await _launch_native_services(
            native_to_start,
            project_root,
            project_name,
            lifecycle_request_id,
            dev_manager,
            invocation_started_names,
        )

    started: dict[str, dict] = {}
    invocation_started_names: set[str] = set()

    def _current_invocation_state() -> dict[str, dict]:
        return _snapshot_native_processes(native_to_start, project_root, dev_manager)

    def _interrupt_native_startup(_signum, _frame) -> None:
        """Turn SIGTERM during native startup into recoverable cleanup."""
        raise KeyboardInterrupt

    started, failed = _run_native_startup(
        _interrupt_native_startup,
        start_native_services,
        _current_invocation_state,
        invocation_started_names,
        project_root,
        project_name,
        dev_manager,
    )
    _report_native_start(project_name, native_to_start, started, failed)
    _run_service_hooks(
        "post_start", list(started), project_name=project_name, project_root=project_root
    )

    if skip_docker_compose:
        if detach or not native_to_start:
            return True

        _watch_native_services(native_to_start, project_root)
        return True
    return False


def native_service_values(project_root: Path) -> Callable[[str], dict[str, str]]:
    """What a service's process gets of the project's settings and credentials, by its name."""
    shared = {
        **_load_native_env_overrides(project_root),
        "PHLO_PROJECT_PATH": str(project_root),
        "ENV_FILE_PATH": str(env_defaults_path(project_root / ".phlo")),
    }
    shared = reached_from_here(project_root, shared)
    handed = handed_to_processes(project_root, shared)
    own = _native_service_environment(project_root)
    return lambda name: {**shared, **handed(name), **own.get(name, {})}


async def _launch_native_services(
    native_to_start: list[ServiceDefinition],
    project_root: Path,
    project_name: str,
    lifecycle_request_id: str,
    dev_manager: NativeProcessManager,
    invocation_started_names: set[str],
) -> tuple[dict[str, dict], list[str]]:
    """Start selected native services, returning their successful and failed names."""

    started: dict[str, dict] = {}
    failed: list[str] = []
    state = _load_native_state(project_root)
    values_of = native_service_values(project_root)
    for svc in native_to_start:
        if missing := set(_needs(svc)) & set(failed):
            failed.append(svc.name)
            click.echo(
                f"  Not starting {svc.name}: it needs {', '.join(sorted(missing))}", err=True
            )
            continue
        _emit_service_lifecycle_events(
            "pre_start",
            [svc.name],
            project_name=project_name,
            project_root=project_root,
            request_id=lifecycle_request_id,
            metadata={"native": True},
        )
        click.echo(f"  Starting {svc.name}...")
        log = project_root / ".phlo" / "native-logs" / f"{svc.name}.log"
        written_before = log.stat().st_size if log.is_file() else 0
        process = await dev_manager.start_service(svc, env_overrides=values_of(svc.name))
        if process and process.is_running:
            click.echo(f"    ✓ {svc.name} started (pid {process.pid})")
            started[svc.name] = {
                "pid": process.pid,
                "started_at": time.time(),
                "log": str(log),
            }
            invocation_started_names.add(svc.name)
            state.update({svc.name: started[svc.name]})
            _save_native_state(project_root, state)
            forget_stopped(project_root, [svc.name])
            _emit_service_lifecycle_events(
                "post_start",
                [svc.name],
                project_name=project_name,
                project_root=project_root,
                request_id=lifecycle_request_id,
                status="success",
                metadata={"native": True, "pid": process.pid},
            )
        else:
            failed.append(svc.name)
            click.echo(f"    ✗ {svc.name} failed to start", err=True)
            _echo_log_end(log, written_before)
            _emit_service_lifecycle_events(
                "post_start",
                [svc.name],
                project_name=project_name,
                project_root=project_root,
                request_id=lifecycle_request_id,
                status="failure",
                metadata={"native": True},
            )
    return started, failed


def _echo_log_end(log: Path, written_before: int, lines: int = 10) -> None:
    """Show the last thing a process that did not start wrote, not what earlier ones did."""
    try:
        written = log.read_bytes()[written_before:].decode("utf-8", "replace").splitlines()
    except OSError:
        return
    if not written:
        return
    for line in written[-lines:]:
        click.echo(f"      {line}", err=True)
    click.echo(f"      ({log})", err=True)


def _snapshot_native_processes(
    native_to_start: list[ServiceDefinition],
    project_root: Path,
    dev_manager: NativeProcessManager,
) -> dict[str, dict]:
    """Snapshot only live processes owned by this native start invocation."""

    current: dict[str, dict] = {}
    for service_definition in native_to_start:
        native_process = dev_manager.get_process(service_definition.name)
        if native_process is None or not native_process.is_running:
            continue
        current[service_definition.name] = {
            "pid": native_process.pid,
            "started_at": time.time(),
            "log": str(project_root / ".phlo" / "native-logs" / f"{service_definition.name}.log"),
        }
    return current


def _pid_running(pid: object) -> bool:
    if not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stop_native_services(
    project_root: Path, service: tuple[str, ...], lifecycle_request_id: str
) -> None:
    native_services = parse_service_args(service)
    native_targets = native_services or list(_load_native_state(project_root).keys())
    if not native_targets:
        _stop_native_processes(project_root, native_services or None)
        return
    project_name = get_project_name()
    logger.info(
        "services_stop_native_started",
        project_name=project_name,
        service_count=len(native_targets),
        service_names=native_targets,
    )
    _emit_service_lifecycle_events(
        "pre_stop",
        native_targets,
        project_name=project_name,
        project_root=project_root,
        request_id=lifecycle_request_id,
        metadata={"native": True},
    )
    _stop_native_processes(project_root, native_services or None)
    logger.info(
        "services_stop_native_completed",
        project_name=project_name,
        service_count=len(native_targets),
        service_names=native_targets,
    )
    _emit_service_lifecycle_events(
        "post_stop",
        native_targets,
        project_name=project_name,
        project_root=project_root,
        request_id=lifecycle_request_id,
        status="success",
        metadata={"native": True},
    )


def install_service_packages(names: list[str], packages: list[str] | None = None) -> bool:
    """Install the first-party packages that provide ``names``, as uv add would.

    ``packages`` are the ones to install when the caller knows them.

    Only names the plugin registry lists are installed. A package can ship a
    service under an entry of another type, so discovery afterwards decides;
    any name still missing is reported as unknown by the caller.
    """
    from phlo.plugins.project_install import PluginInstallError, install_packages
    from phlo.plugins.registry_client import get_plugin

    if packages is None:
        found = [get_plugin(name) for name in names]
        packages = [entry.package for entry in found if entry is not None]
    if not packages:
        return False
    packages = list(dict.fromkeys(packages))
    click.echo(f"Installing {', '.join(packages)}...")
    try:
        target = install_packages(packages)
    except PluginInstallError as exc:
        raise click.ClickException(str(exc)) from exc
    if target == "project-env":
        raise user_error(
            f"Added {', '.join(packages)} to the project; run the command again to render it.",
            run=f"uv run phlo services add {' '.join(names)}",
            reason_code="rerun_required",
        )
    return True
