"""Add command for rendering optional services into the project stack.

Persists the enabled/disabled service state to phlo.yaml, re-renders the
compose stack, and starts newly-added services unless --no-start is given.
The mutation requires authorization before any state changes.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path

import click
import yaml

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.apply import stack as running_stack
from phlo.cli.commands.services.change_plan import (
    ServiceChange,
    plan_change,
    with_added,
)
from phlo.cli.commands.services.change_words import describe
from phlo.cli.commands.services.common import (
    load_compose_service_names,
    parse_service_args,
    run_compose,
    validate_requested_profiles,
)
from phlo.cli.commands.services.processes import install_service_packages
from phlo.cli.commands.services.project_before import ProjectBefore
from phlo.cli.commands.services.required_env import describe_missing_env, missing_required_env_vars
from phlo.cli.commands.services.running import (
    broken_among,
    project_volumes,
    remove_containers,
    remove_new_volumes,
    restart_services,
    running_services,
)
from phlo.cli.commands.services.start import _wait_for_services_ready
from phlo.cli.commands.services.uninstalled import check_uninstalled
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    _run_service_hooks,
    get_phlo_dir,
    get_profile_service_names,
    write_stack,
)
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import echo_json, json_option, progress_on_stderr, user_error
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.runs.recorder import Asked
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)

# A tool's first start can take minutes: Superset, say, sets up its database first.
_READY_SECONDS = 300
_LOOK_SECONDS = 30


def _load_project_config(config_file: Path) -> dict:
    """Load project config, ensuring a mapping root."""
    if config_file.exists():
        try:
            with config_file.open() as handle:
                config = load_yaml(handle) or {}
        except yaml.YAMLError as exc:
            raise user_error(
                "invalid phlo.yaml",
                details={"File": config_file, "Error": exc},
            ) from exc
        if not isinstance(config, dict):
            logger.error("services_add_invalid_config_mapping", config_file=str(config_file))
            raise user_error(
                "invalid phlo.yaml",
                details={"File": config_file, "Error": "top-level value must be a mapping"},
            )
        return config

    logger.error("services_add_missing_config", config_file=str(config_file))
    raise click.ClickException("phlo.yaml not found.")


class NotStarted(Exception):
    """A new service did not start; the text says which one and why."""


def _start_services(
    *,
    phlo_dir: Path,
    project_name: str,
    profile_names: tuple[str, ...],
    service_names: list[str],
) -> None:
    """Start newly-added services, or raise NotStarted."""
    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=profile_names,
    )
    # Only these: what they need runs already or is among them. Compose would otherwise make
    # every service again that reads the project's passwords, once there is a new one.
    cmd.extend(["up", "-d", "--no-deps", *service_names])
    if not sys.stdout.isatty():
        # In a log, each step of a download would be a line.
        cmd.insert(cmd.index("up") + 1, "--quiet-pull")
    said = f"{', '.join(service_names)} did not start. This failed: {' '.join(cmd)}"
    try:
        with Asked("start", service_names):
            result = run_compose(cmd, check=False, capture_output=False)
    except click.ClickException as exc:
        logger.error("services_add_start_exception", project_name=project_name, exc_info=True)
        raise NotStarted(f"{said}\n{exc.format_message()}") from exc
    if result.returncode != 0:
        logger.warning(
            "services_add_start_failed",
            project_name=project_name,
            profile_count=len(profile_names),
            service_count=len(service_names),
            returncode=result.returncode,
        )
        raise NotStarted(said)
    logger.info(
        "services_add_start_succeeded",
        project_name=project_name,
        profile_count=len(profile_names),
        service_count=len(service_names),
    )


def _explain_external_services(names: list[str], all_services: dict) -> None:
    """Say how a service that runs outside the stack is actually put to use.

    It renders no container; phlo.yaml selects it by role (``object_store:``
    with its provider), so adding it alone changes nothing the stack uses.
    """
    for name in names:
        service = all_services.get(name)
        if service is None or not service.external:
            continue
        for role in sorted(service.provides):
            click.echo(
                f"{name} runs outside the stack and renders no container. To use it, set "
                f"'{role}:' with 'provider: {name}' in {PHLO_CONFIG_FILE}."
            )


@click.command("add")
@click.argument("service_name", required=False)
@click.option(
    "--profile",
    "profiles",
    multiple=True,
    help="Render all services from an optional profile (e.g., --profile api)",
)
@click.option(
    "--service",
    "services",
    multiple=True,
    help="Render explicit service(s) (e.g., --service phlo-api --service observatory)",
)
@click.option("--no-start", is_flag=True, help="Don't start newly-added services after rendering")
@click.option(
    "--check", "check_only", is_flag=True, help="Say what would change, and change nothing"
)
@json_option
@require_mutation_authorization("services.add", when=lambda given: not given["check_only"])
def add_cmd(
    service_name: str | None,
    profiles: tuple[str, ...],
    services: tuple[str, ...],
    no_start: bool,
    check_only: bool,
    output_json: bool,
) -> None:
    """Add optional services or profiles to the rendered project stack.

    When a new service does not start, the project is put back as it was.

    Examples:
        phlo services add phlo-api
        phlo services add --profile api
        phlo services add observability
        phlo services add superset --check
        phlo services add --service phlo-api --service observatory --no-start
    """
    if check_only:
        change = check_add(service_name, profiles, services)
        if output_json:
            echo_json(change.to_dict())
        else:
            describe(change)
        return
    with progress_on_stderr(output_json):
        result = _add_services(service_name, profiles, services, no_start)
        _offer_write_audit_publish(result)
    if output_json:
        echo_json(result)


def _offer_write_audit_publish(result: dict[str, object]) -> None:
    """Say that write-audit-publish is possible, when a new service is what makes it so."""
    from phlo.wap_offer import WAP_OFFER, offered_by

    # A catalogue's service has the catalogue's name.
    names = result.get("enabled")
    if isinstance(names, list) and offered_by(Path.cwd()) in names:
        click.echo(f"\n{WAP_OFFER}")


@dataclass(frozen=True, slots=True)
class _Asked:
    """The services and profiles someone named."""

    services: list[str]
    profiles: tuple[str, ...]

    def names(self) -> list[str]:
        return list(dict.fromkeys([*get_profile_service_names(self.profiles), *self.services]))


def _read_request(
    service_name: str | None, profiles: tuple[str, ...], services: tuple[str, ...]
) -> _Asked:
    normalized_profiles = validate_requested_profiles(profiles)
    explicit_services = parse_service_args(services)
    # A bare positional name that matches a profile but no service is treated
    # as a profile request, so `add observability` behaves like `--profile
    # observability`.
    if service_name:
        discovery = ServiceDiscovery()
        available_profiles = discovery.get_available_profiles()
        if service_name in available_profiles and service_name not in discovery.discover():
            normalized_profiles = tuple(dict.fromkeys([*normalized_profiles, service_name]))
        else:
            explicit_services = list(dict.fromkeys([service_name, *explicit_services]))
    if not normalized_profiles and not explicit_services:
        raise click.ClickException("Specify a service name, --service, or --profile.")
    return _Asked(explicit_services, normalized_profiles)


def _require_project() -> tuple[Path, dict]:
    phlo_dir = get_phlo_dir()
    if not phlo_dir.exists():
        logger.error("services_add_missing_phlo_dir", phlo_dir=str(phlo_dir))
        raise user_error(
            ".phlo directory not found.",
            run="phlo services init",
            reason_code="project_not_initialised",
        )
    return phlo_dir, _load_project_config(Path.cwd() / PHLO_CONFIG_FILE)


def _unknown(names: list[str]) -> list[str]:
    known = ServiceDiscovery().discover()
    return [name for name in names if name not in known]


def check_add(
    service_name: str | None, profiles: tuple[str, ...], services: tuple[str, ...]
) -> ServiceChange:
    """What adding these would change. Nothing is changed or installed."""
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless, processes

        processes.refuse_container_options({"--profile": profiles})
        return containerless.check_add(_names_without_profiles(service_name, services))
    phlo_dir, config = _require_project()
    asked = _read_request(service_name, profiles, services)
    if unknown := _unknown(asked.services):
        return check_uninstalled(unknown, asked.names(), phlo_dir)
    names = asked.names()
    if not names:
        raise click.ClickException("Nothing to add.")
    change, _ = plan_change(
        ServiceDiscovery(),
        config,
        with_added(config, names),
        phlo_dir,
        starting=names,
        running=running_services(phlo_dir, get_project_name()),
    )
    return change


def _names_without_profiles(service_name: str | None, services: tuple[str, ...]) -> list[str]:
    names = [*([service_name] if service_name else []), *parse_service_args(services)]
    return list(dict.fromkeys(names))


def _add_services(
    service_name: str | None,
    profiles: tuple[str, ...],
    services: tuple[str, ...],
    no_start: bool,
) -> dict[str, object]:
    """Add the services or profiles; return what changed."""
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless, processes

        processes.refuse_container_options({"--profile": profiles})
        return containerless.add(
            _names_without_profiles(service_name, services), start_now=not no_start
        )
    logger.info(
        "services_add_requested",
        positional_service=service_name,
        profile_count=len(profiles),
        explicit_service_arg_count=len(services),
        no_start=no_start,
    )
    phlo_dir, config = _require_project()
    asked = _read_request(service_name, profiles, services)
    before = ProjectBefore.of(Path.cwd())
    unknown = _unknown(asked.services)
    installed_packages = bool(unknown) and install_service_packages(unknown)
    try:
        if unknown := _unknown(asked.services):
            raise click.ClickException(f"Unknown service name(s): {', '.join(unknown)}")
        names = asked.names()
        if not names:
            raise click.ClickException("Nothing to add.")
        project_name = get_project_name()
        running = running_services(phlo_dir, project_name)
        discovery = ServiceDiscovery()
        changed = with_added(config, names)
        change, stack = plan_change(
            discovery, config, changed, phlo_dir, starting=names, running=running
        )
        if change.taken_ports and not no_start:
            raise _port_taken(change)
    except click.ClickException:
        # The project keeps no package it cannot use.
        before.put_back()
        raise

    result: dict[str, object] = {
        "profiles": list(asked.profiles),
        "services": asked.services,
        "enabled": names,
        "installed_packages": installed_packages,
        "started": False,
    }
    before.keep_generated(phlo_dir, stack)
    # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
    if change.settings:
        (Path.cwd() / PHLO_CONFIG_FILE).write_text(change.settings["after"], encoding="utf-8")
    clear_config_cache()
    logger.info(
        "services_add_config_updated", service_count=len(names), profile_count=len(asked.profiles)
    )
    click.echo(f"Updated: {PHLO_CONFIG_FILE}")
    write_stack(stack, changed, phlo_dir)

    all_services = discovery.discover()
    if asked.profiles:
        click.echo(f"Added profiles: {', '.join(asked.profiles)}")
    if asked.services:
        click.echo(f"Added services: {', '.join(asked.services)}")
    _explain_external_services(asked.services, all_services)
    if no_start:
        return result

    click.echo("")
    services_to_start = _configured_services(phlo_dir, all_services, names)
    if not services_to_start:
        return result

    waiting = set(names) - set(services_to_start)
    new = [part.name for part in (*change.prepares, *change.starts) if part.name not in waiting]
    restarts = [part.name for part in change.restarts]
    volumes = project_volumes(project_name)
    click.echo("Starting newly-added services...")
    try:
        _start_services(
            phlo_dir=phlo_dir,
            project_name=project_name,
            profile_names=asked.profiles,
            # Added again while it runs: Compose gives it the settings of now.
            service_names=new or services_to_start,
        )
        _run_post_start_hooks(
            phlo_dir=phlo_dir, project_name=project_name, started=new or services_to_start
        )
    except NotStarted as exc:
        click.echo("Putting the project back as it was...")
        remove_containers(phlo_dir, project_name, new)
        remove_new_volumes(project_name, volumes)
        before.put_back()
        clear_config_cache()
        raise user_error(
            f"{exc}\nThe project is as it was before.", reason_code="service_not_started"
        ) from exc
    # Last, so that nothing else has noticed a service that did not start.
    restart_services(phlo_dir, project_name, restarts)
    if installed_packages:
        _restart_project_runtimes(phlo_dir=phlo_dir, project_name=project_name)
    result["started"] = True
    click.echo("Services added and started.")
    return result


def _port_taken(change: ServiceChange) -> click.ClickException:
    port = change.taken_ports[0]
    return user_error(
        f"{port.service} needs port {port.port}, which another program on this computer uses. "
        "Nothing was changed.",
        run="phlo services ports",
        reason_code="port_in_use",
    )


def _configured_services(phlo_dir: Path, all_services: dict, service_names: list[str]) -> list[str]:
    """Drop services whose required settings are unset, saying what each needs.

    A service such as oauth2-proxy without an IdP would crash-loop, so it is
    added but held back until it is configured.
    """
    missing = missing_required_env_vars(
        phlo_dir=phlo_dir,
        project_root=Path.cwd(),
        services=[all_services[name] for name in service_names if name in all_services],
    )
    for name, env_names in missing.items():
        details = describe_missing_env(phlo_dir, all_services[name], env_names)
        click.echo(f"{name} was added but not started until it is configured: {details}.")
    if missing:
        click.echo("Then run `phlo services start`.")
    return [name for name in service_names if name not in missing]


def _run_post_start_hooks(*, phlo_dir: Path, project_name: str, started: list[str]) -> None:
    """Finish the setup of the new services, as ``phlo services start`` does.

    A service can need a step once it is ready (PostgREST is pointed at the
    published schemas, Hasura tracks their tables, Superset gets its database).
    """
    compose_file = phlo_dir / "docker-compose.yml"
    rendered = load_compose_service_names(compose_file)
    names = [name for name in started if name in rendered]
    if not names:
        return
    try:
        ready = _wait_until_ready(compose_file, project_name, names)
    except click.ClickException:
        logger.warning("services_add_not_ready", services=names, exc_info=True)
        click.echo(
            f"Warning: {', '.join(names)} did not answer within {_READY_SECONDS // 60} minutes, "
            "and may still be starting. Run `phlo services start` later to finish setting it up.",
            err=True,
        )
        return
    _run_service_hooks(
        "post_start",
        [name for name in names if name in ready],
        project_name=project_name,
        project_root=Path.cwd(),
    )


def _wait_until_ready(compose_file: Path, project_name: str, names: list[str]) -> list[str]:
    """Wait for the new services, but no longer once one keeps failing."""
    deadline = time.monotonic() + _READY_SECONDS
    while True:
        try:
            return _wait_for_services_ready(
                backend=select_project_container_backend(),
                project_name=project_name,
                compose_file=compose_file,
                service_names=names,
                timeout_seconds=_LOOK_SECONDS,
            )
        except click.ClickException as exc:
            if broken := broken_among(project_name, names):
                raise NotStarted(_why_broken(broken)) from exc
            if time.monotonic() >= deadline:
                raise


def _why_broken(services: list[str]) -> str:
    """Name each broken service, with the last lines of its log."""
    parts = []
    for service in services:
        words = running_stack().last_words(service)
        parts.append(
            "\n".join([f"{service} did not start. The last lines of its log:", *words])
            if words
            else f"{service} did not start, and its log is empty."
        )
    return "\n".join(parts)


def _restart_project_runtimes(*, phlo_dir: Path, project_name: str) -> None:
    """Restart the services that load project packages, so they pick up new ones."""
    compose_file = phlo_dir / "docker-compose.yml"
    try:
        rendered = load_yaml(compose_file.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        rendered = {}
    # Services that install the mounted project's dependencies when they start
    # (they declare host_identity) only see a new plugin package after a restart.
    from phlo.plugins.compose.artifacts import host_identity_home

    services = [
        name
        for name, config in (rendered.get("services") or {}).items()
        if host_identity_home(config) is not None
    ]
    if not services:
        return
    click.echo(f"Restarting {', '.join(services)} to load the new packages...")
    cmd = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name)
    cmd.extend(["restart", *services])
    result = run_compose(cmd, check=False, capture_output=False)
    if result.returncode != 0:
        click.echo(
            f"Warning: could not restart {', '.join(services)}; restart them with "
            f"`phlo services restart --service {','.join(services)}`.",
            err=True,
        )
