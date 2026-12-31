"""Tools that run in containers while the project's own services are processes.

A project that runs without containers (``container_backend: none``) can still add a tool
that only runs in one, such as notebooks. Then ``.phlo/docker-compose.yml`` holds that tool,
its helpers and nothing else, and it is gone again with the last such tool. So a project
without one never looks for Docker or Podman.

Both sides reach each other over this computer. A process gets a tool's address as its
published port here (``tool_containers``). A tool finds a process under its usual service
name: the process's manifest declares a small container (``dev.for_containers``) that passes
connections on.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Collection, Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.cli.commands.services import utils
from phlo.cli.commands.services.change_plan import needed_by
from phlo.cli.commands.services.common import run_compose
from phlo.cli.commands.services.first_start import finish_setup, start_new
from phlo.cli.commands.services.ports import _load_environment
from phlo.cli.commands.services.running import remove_containers
from phlo.cli.commands.services.tool_containers import (
    containers_in,
    handed_to,
    is_process,
    lasting,
    names,
    rendered,
    running,
    with_addresses_here,
)
from phlo.cli.commands.services.utils import PlannedStack
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import user_error
from phlo.config.process import get_process_settings
from phlo.config.project_secrets import parse_dotenv, read_project_secrets
from phlo.hostjobs import steps
from phlo.plugins.compose.artifacts import HOST_OVERRIDES, write_compose_layers
from phlo.plugins.compose.env import generate_env, generate_env_local
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.native import forget_stopped, note_stopped
from phlo.plugins.compose.service_files import ServiceFilePlan, prepare_service_files
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.plugins.discovery.tool_card import ToolCard

_OBSERVER_PORT = 10010


def _engine_name() -> str:
    """What runs a tool here. Named, since phlo.yaml says that nothing runs containers."""
    return get_process_settings().phlo_container_backend or "auto"


def engine() -> str:
    """The program that runs tools here, docker or podman."""
    return select_project_container_backend(cli_backend=_engine_name()).name


def why_no_containers() -> str | None:
    """Why nothing can run in a container on this computer now, or None when it can."""
    if _engine_name() == "auto" and not (shutil.which("docker") or shutil.which("podman")):
        return "Neither is installed here."
    try:
        backend = select_project_container_backend(cli_backend=_engine_name())
        available, fix = backend.check_available()
        if not available:
            return fix or f"{backend.name} does not answer."
        # Raises when the engine is installed and does not answer.
        backend.list_project_containers(get_project_name())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return str(exc)
    return None


def no_containers_error(cards: Iterable[ToolCard], why: str) -> click.ClickException:
    """Say that a tool needs Docker, and that nothing else here does."""
    titles = [card.title for card in cards]
    several = len(titles) > 1
    return user_error(
        f"{', '.join(titles)} {'run' if several else 'runs'} in a container, which needs "
        "Docker or Podman on this computer",
        details=[why, "The rest of this lakehouse runs without them."],
        run="phlo doctor",
        reason_code="container_backend_unavailable",
    )


def settings_of(services: list[ServiceDefinition], config: dict) -> dict[str, Any]:
    """The settings phlo.yaml gives the services of a project without containers."""
    settings = utils._get_env_overrides(config)
    settings = utils.apply_notebook_defaults(services, settings, config)
    settings = utils.apply_action_defaults(services, settings)
    if any(service.name == "phlo-observer" for service in services):
        port = settings.get("PHLO_OBSERVER_PORT") or _OBSERVER_PORT
        settings.setdefault("OBSERVE_HTTP_ENDPOINT", f"http://localhost:{port}/v1/events")
    return settings


def _for_containers(process: ServiceDefinition, wanted_by: str) -> ServiceDefinition:
    """The container that passes connections on to a process, under the process's name."""
    way = process.dev.get("for_containers")
    if not isinstance(way, dict):
        raise user_error(
            f"{wanted_by} needs {process.name}, which runs here without a container and "
            "says no way for one to reach it",
            reason_code="containers_required",
        )
    return replace(
        process,
        image=way["image"],
        compose=way["compose"],
        files=way.get("files") or [],
        build=None,
        depends_on=[],
        profile=None,
        secrets={},
        configs={},
        secret_env={},
        networks={},
        tls={},
        backup={},
        requires=[],
        uses=[],
        client_of=[],
        phlo_dev=False,
    )


def plan(root: Path, services: list[ServiceDefinition], config: dict) -> PlannedStack:
    """Work out the settings of all ``services``, and the Compose file of those in containers.

    Nothing in the project changes. Without a tool in a container there is no Compose file.
    """
    phlo_dir = root / ".phlo"
    settings = settings_of(services, config)
    secrets = read_project_secrets(phlo_dir, as_written=True) if phlo_dir.is_dir() else {}
    env_local = generate_env_local(services, env_overrides=settings, existing_values=secrets)
    compose, files = "", ServiceFilePlan(phlo_dir)
    if containers := containers_in(services):
        wanted = {need: tool.name for tool in containers for need in tool.depends_on}
        ways = [
            _for_containers(service, wanted[service.name])
            for service in services
            if service.name in wanted and is_process(service)
        ]
        overrides = utils._get_service_overrides(config)
        for way in ways:
            overrides.pop(way.name, None)  # Those are for the process.
        try:
            files = prepare_service_files(
                [*ways, *containers], phlo_dir, user_overrides=overrides, project_root=root
            )
        except (ValueError, OSError) as exc:
            raise user_error("cannot prepare service files", details={"Error": str(exc)}) from exc
        compose = utils.generate_compose_or_fail(
            ComposeGenerator(ServiceDiscovery()),
            [*ways, *containers],
            phlo_dir,
            user_overrides=overrides,
            env_values={**os.environ, **settings, **parse_dotenv(env_local)},
            container_limits=utils.container_limits(config, backend_name=_engine_name()),
        )
    return PlannedStack(
        services=services,
        compose=compose,
        env=generate_env(services, env_overrides=settings),
        env_local=env_local,
        env_overrides=settings,
        files=files,
    )


def write(root: Path, stack: PlannedStack) -> None:
    """Write the Compose file of the tools, or take it away when there is none any more."""
    phlo_dir = root / ".phlo"
    rest = stack.rendered().keys() if stack.compose else set()
    if gone := rendered(root).keys() - rest:
        try:
            _take_away(root, gone)
        except click.ClickException as exc:
            show.warning(exc.format_message())
    if stack.compose:
        write_compose_layers(phlo_dir, stack.compose)
        stack.files.write()
    elif rendered(root):
        for name in ("docker-compose.yml", HOST_OVERRIDES):
            (phlo_dir / name).unlink(missing_ok=True)


def _take_away(root: Path, gone: Collection[str]) -> None:
    """Remove these containers; their data stays."""
    phlo_dir, project_name, found = root / ".phlo", get_project_name(), rendered(root)
    if found.keys() - set(gone):
        done = remove_containers(phlo_dir, project_name, sorted(gone))
    else:
        # The last ones, so their network goes too.
        every = sorted({p for item in found.values() for p in item.get("profiles") or ()})
        base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name, profiles=every)
        done = run_compose([*base, "down"], capture_output=False).returncode == 0
    if not done:
        raise click.ClickException(f"Could not stop {', '.join(sorted(gone))}.")


def clear(root: Path, already: Collection[str]) -> None:
    """Remove the containers that came since only ``already`` ran."""
    found = rendered(root)
    stay = needed_by(found, set(already) & set(names(root)))
    if gone := found.keys() - stay:
        _take_away(root, gone)


def _build(root: Path, services: Iterable[str]) -> None:
    """Build the images that these services make here, from the files under ``.phlo``."""
    found = rendered(root)
    made = [name for name in services if found[name].get("build")]
    if not made:
        return
    steps.step("Build the images")
    show.detail(f"Building {', '.join(made)}")
    every = sorted({profile for name in made for profile in found[name].get("profiles") or ()})
    base = compose_base_cmd(
        phlo_dir=root / ".phlo", project_name=get_project_name(), profiles=every
    )
    if run_compose([*base, "build", *made], capture_output=False).returncode:
        raise click.ClickException(f"Could not build {', '.join(made)}.")


def start(
    root: Path,
    wanted: Iterable[str] = (),
    *,
    build: bool = False,
    restart_processes: Callable[[], None] = lambda: None,
) -> None:
    """Start these tools, or all, with their helpers. Raises NotStarted, or says what lacks.

    ``restart_processes`` runs once they answer, before the last steps of their setup.
    """
    known, found = ServiceDiscovery().discover(), rendered(root)
    wanted = [name for name in wanted if name in found] or names(root)
    if not wanted:
        return
    if why := why_no_containers():
        raise no_containers_error([card for name in wanted if (card := known[name].tool)], why)
    services = sorted(needed_by(found, wanted))
    profiles = tuple(
        sorted({profile for name in services for profile in found[name].get("profiles") or ()})
    )
    if build:
        _build(root, services)
    steps.step("Start the services")
    if work := show.current():
        work.expect(wanted)
    phlo_dir, project_name = root / ".phlo", get_project_name()
    start_new(
        phlo_dir=phlo_dir, project_name=project_name, profile_names=profiles, service_names=services
    )
    finish_setup(
        phlo_dir=phlo_dir,
        project_name=project_name,
        started=services,
        restart_processes=restart_processes,
    )
    forget_stopped(root, services)


def stop(root: Path, wanted: Collection[str] = (), *, asked: bool = False) -> list[str]:
    """Stop these tools, or all; their data stays. Returns those that ran.

    ``asked`` is for someone who wants them down, and not for a command that starts them again.
    """
    was = [name for name in running(root) if not wanted or name in wanted]
    if not was:
        return []
    steps.step("Stop the services")
    others = set(lasting(root)) & set(running(root)) - set(was)
    # With the last one, the ways to processes go too.
    _take_away(root, was if others else rendered(root).keys())
    if asked:
        note_stopped(root, set(was) & set(lasting(root)))
    return was


def restarts(
    root: Path,
    before: PlannedStack,
    after: PlannedStack,
    running: Iterable[str],
    *,
    packages: bool = False,
) -> list[str]:
    """The running processes that a change concerns: only those, for a restart stops a run.

    One that runs the project's code also needs a restart to see new ``packages``.
    """
    known = ServiceDiscovery().discover()
    # As processes get them: where a tool is differs once it runs, though its setting does not.
    was, will = (
        with_addresses_here(
            parse_dotenv(stack.env),
            containers_in(stack.services),
            stack.rendered() if stack.compose else {},
        )
        for stack in (before, after)
    )
    secrets_was, secrets_will = (parse_dotenv(stack.env_local) for stack in (before, after))
    changed = {name for name in was.keys() | will.keys() if was.get(name) != will.get(name)}
    changed |= secrets_was.keys() ^ secrets_will.keys()
    env = _load_environment(root / ".phlo", {})

    def concerned(service: ServiceDefinition) -> bool:
        reads = re.findall(
            r"\w+",
            repr((service.dev, service.compose.get("environment"), service.secret_env))
            + " ".join(service.env_vars),
        )
        given = [
            handed_to(
                service,
                containers_in(stack.services),
                stack.rendered() if stack.compose else {},
                {**env, **parse_dotenv(stack.env)},
            )
            for stack in (before, after)
        ]
        return bool(
            changed.intersection(reads) or given[0] != given[1] or (packages and service.phlo_dev)
        )

    return sorted(
        name
        for name in running
        if name in known and is_process(known[name]) and concerned(known[name])
    )
