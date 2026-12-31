"""Add command for rendering optional services into the project stack.

Persists the enabled/disabled service state to phlo.yaml, re-renders the
compose stack, and starts newly-added services unless --no-start is given.
The mutation requires authorization before any state changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services import package_tools, processes
from phlo.cli.commands.services.change_plan import (
    ServiceChange,
    plan_change,
    with_added,
)
from phlo.cli.commands.services.change_words import describe
from phlo.cli.commands.services.common import (
    parse_service_args,
    validate_requested_profiles,
)
from phlo.cli.commands.services.first_start import NotStarted, finish_setup, start_new
from phlo.cli.commands.services.processes import install_service_packages
from phlo.cli.commands.services.project_before import ProjectBefore
from phlo.cli.commands.services.required_env import describe_missing_env, missing_required_env_vars
from phlo.cli.commands.services.running import (
    project_volumes,
    remove_containers,
    remove_new_volumes,
    restart_project_runtimes,
    restart_services,
    running_services,
)
from phlo.cli.commands.services.tool_use import (
    cards_of,
    describe_tools,
    refuse_no_use,
    say_use,
    titles_of,
    with_brought,
)
from phlo.cli.commands.services.uninstalled import check_uninstalled
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    get_phlo_dir,
    get_profile_service_names,
    project_settings,
    write_stack,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import echo_json, json_option, progress_on_stderr, user_error
from phlo.cli.settings_files import write_settings
from phlo.config.project import (
    clear_config_cache,
    get_enabled_disabled_service_names,
    runs_without_containers,
)
from phlo.config.project_file import changed_names
from phlo.hostjobs import steps
from phlo.logging import get_logger
from phlo.plugins.compose.beside_processes import never_in_container
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.registry_client import RegistryPlugin

logger = get_logger(__name__)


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
            show.fact(
                "To use it",
                f"it runs outside this lakehouse: set '{role}:' with 'provider: {name}' "
                f"in {PHLO_CONFIG_FILE}",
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
        phlo services add fivetran
        phlo services add --service phlo-api --service observatory --no-start
    """
    if check_only:
        change = check_add(service_name, profiles, services)
        if output_json:
            echo_json(change.to_dict())
        else:
            describe_tools(_read_request(service_name, profiles, services).names())
            describe(change)
        return
    asked = [*([service_name] if service_name else []), *parse_service_args(services), *profiles]
    with (
        progress_on_stderr(output_json),
        show.working(f"Adding {show.names(titles_of(asked)) or 'services'}"),
    ):
        result = _add_services(service_name, profiles, services, no_start)
        if not output_json:
            _say_added(result, _read_request(service_name, profiles, services).names())
    if output_json:
        echo_json(result)


def _say_added(result: dict[str, object], names: list[str]) -> None:
    """The result: what runs or is in the project now, and what someone does with it."""
    what = show.names(titles_of(names)) or "The service"
    are = "are" if len(names) > 1 else "is"
    if result["started"]:
        title = f"{what} {are} running"
    elif "tools" in result:
        title = f"{what} {are} in the project"
    else:
        title = f"{what} {are} in the project, and not started"
        show.then("phlo services start", "start it")
    say_use(names)
    _offer_write_audit_publish(result)
    if result["started"]:
        show.then("phlo services stop", "stop the services again")
    show.done(title)


def _offer_write_audit_publish(result: dict[str, object]) -> None:
    """Say that write-audit-publish is possible, when a new service is what makes it so."""
    from phlo.wap_offer import WAP_COMMAND, offered_by

    # A catalogue's service has the catalogue's name.
    names = result.get("enabled")
    if isinstance(names, list) and offered_by(Path.cwd()) in names:
        show.fact("Checks", "write-audit-publish can hold back new data until it is checked")
        show.then(WAP_COMMAND, "turn that on")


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
    if not (Path.cwd() / PHLO_CONFIG_FILE).exists():
        logger.error("services_add_missing_config", project=str(Path.cwd()))
        raise click.ClickException("phlo.yaml not found.")
    return phlo_dir, project_settings(Path.cwd())


def _refuse_tools_of_no_use(names: list[str], config: dict) -> None:
    """Refuse, before anything is installed, a tool that cannot do its work here."""
    added = {*names, *get_enabled_disabled_service_names(config)[0]}
    for card in cards_of(names).values():
        refuse_no_use(card, containers=True, added=added)


def _unknown(names: list[str]) -> list[str]:
    known = ServiceDiscovery().discover()
    return [name for name in names if name not in known]


def _to_install(asked: _Asked) -> list[str]:
    """The services whose packages the project lacks, with those that the asked ones bring."""
    names = asked.names()
    brought = [name for name in with_brought(names) if name not in names]
    return _unknown([*asked.services, *brought])


def check_add(
    service_name: str | None, profiles: tuple[str, ...], services: tuple[str, ...]
) -> ServiceChange:
    """What adding these would change. Nothing is changed or installed."""
    if tools := _package_tools(service_name, profiles, services):
        return package_tools.check_add(tools)
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

        processes.refuse_container_options({"--profile": profiles})
        return containerless.check_add(_names_without_profiles(service_name, services))
    phlo_dir, config = _require_project()
    asked = _read_request(service_name, profiles, services)
    _refuse_tools_of_no_use(asked.names(), config)
    if unknown := _to_install(asked):
        return check_uninstalled(unknown, asked.names(), phlo_dir)
    names = asked.names()
    if not names:
        raise click.ClickException("Nothing to add.")
    change, _ = plan_change(
        ServiceDiscovery(),
        config,
        with_added(config, names, ServiceDiscovery().discover()),
        phlo_dir,
        starting=names,
        running=running_services(phlo_dir, get_project_name()),
    )
    return change


def _package_tools(
    service_name: str | None, profiles: tuple[str, ...], services: tuple[str, ...]
) -> list[RegistryPlugin]:
    """The tools asked for, when they are packages that run no service."""
    tools = package_tools.named(_names_without_profiles(service_name, services))
    if tools and profiles:
        raise click.UsageError(f"{tools[0].name} runs no service, so add it without --profile.")
    if tools:
        _require_project()
    return tools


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
    if tools := _package_tools(service_name, profiles, services):
        return package_tools.add(tools, restart=not no_start)
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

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
    _refuse_tools_of_no_use(asked.names(), config)
    before = ProjectBefore.of(Path.cwd())
    unknown = _to_install(asked)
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
        changed = with_added(config, names, discovery.discover())
        change, stack = plan_change(
            discovery, config, changed, phlo_dir, starting=names, running=running
        )
        if change.taken_ports and not no_start:
            raise change.port_taken()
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
    steps.step("Put it in the project")
    # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
    try:
        write_settings(Path.cwd(), change.settings)
    except click.ClickException:
        before.put_back(settings=False)
        raise
    clear_config_cache()
    logger.info(
        "services_add_config_updated", service_count=len(names), profile_count=len(asked.profiles)
    )
    show.detail(f"Updated: {changed_names(change.settings)}")
    write_stack(stack, changed, phlo_dir)

    all_services = discovery.discover()
    again = set(get_enabled_disabled_service_names(config)[1]) - set(names)
    if again := sorted(again - set(get_enabled_disabled_service_names(changed)[1])):
        show.fact("On again", f"{', '.join(again)}, which it needs")
    _explain_external_services(asked.services, all_services)
    if no_start:
        return result

    in_the_stack = [name for name in names if not all_services[name].external]
    services_to_start = _configured_services(phlo_dir, all_services, in_the_stack)
    if not services_to_start:
        return result

    waiting = set(names) - set(services_to_start)
    new = [part.name for part in (*change.prepares, *change.starts) if part.name not in waiting]
    restarts = [part.name for part in change.restarts]
    volumes = project_volumes(project_name)
    steps.step("Start the services")
    as_processes = [name for name in services_to_start if never_in_container(all_services[name])]
    # Added again while it runs: Compose gives it the settings of now.
    starting = [name for name in new or services_to_start if name not in as_processes]
    try:
        _start_containers(phlo_dir, asked.profiles, starting, restarts)
        _start_processes(as_processes)
    except NotStarted as exc:
        steps.went_wrong()
        steps.step("Put the project back as it was")
        _stop_processes(as_processes)
        remove_containers(phlo_dir, project_name, new)
        remove_new_volumes(project_name, volumes)
        before.put_back()
        clear_config_cache()
        # Those that have their new settings already get the old ones back.
        restart_services(phlo_dir, project_name, restarts)
        steps.worked()
        why, details, run = show.parts_of(exc)
        raise user_error(
            why,
            details=[*details, "", "Nothing in the project was changed."],
            run=run,
            reason_code="service_not_started",
        ) from exc
    if installed_packages:
        steps.step("Give the others the new packages")
        restart_project_runtimes(phlo_dir=phlo_dir, project_name=project_name)
    result["started"] = True
    return result


def _start_containers(
    phlo_dir: Path, profiles: tuple[str, ...], names: list[str], restarts: list[str]
) -> None:
    """Start them, give ``restarts`` their new settings and finish the setup, or raise NotStarted."""
    project = get_project_name()
    if not names:
        restart_services(phlo_dir, project, restarts)
        return
    start_new(phlo_dir=phlo_dir, project_name=project, profile_names=profiles, service_names=names)
    finish_setup(phlo_dir=phlo_dir, project_name=project, started=names, restarts=restarts)


def _start_processes(names: list[str]) -> None:
    """Start those that run beside the containers, or raise NotStarted."""
    try:
        processes.restart(names)
    except click.ClickException as exc:
        raise NotStarted(exc.format_message()) from exc


def _stop_processes(names: list[str]) -> None:
    if up := set(processes.running(Path.cwd())).intersection(names):
        processes.stop(sorted(up))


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
        show.fact("Waits", f"{name} does not start until it is configured: {details}")
    return [name for name in service_names if name not in missing]
