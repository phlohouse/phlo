"""Remove a service from the project, with what needs it and what only it needed.

The change is worked out first, which is all ``--check`` does. Removal is
mutation-gated, stops the containers unless --keep-running is given, regenerates
compose, and rewrites phlo.yaml service config.
"""

import contextlib
import copy
from collections.abc import Mapping
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services import package_tools, processes
from phlo.cli.commands.services.change_plan import (
    ServiceChange,
    chosen,
    going_with,
    plan_change,
    with_removed,
)
from phlo.cli.commands.services.change_words import describe
from phlo.cli.commands.services.running import (
    remove_containers,
    rendered_services,
    restart_services,
    running_services,
)
from phlo.cli.commands.services.tool_use import titles_of
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    _regenerate_compose,
    get_phlo_dir,
    normalize_services_enabled_disabled_config,
    project_settings,
    write_stack,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import (
    confirm_action,
    echo_json,
    json_option,
    missing_phlo_project_error,
    progress_on_stderr,
    report,
    user_error,
)
from phlo.cli.settings_files import stop_if_edited, write_settings
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.config.project_file import read_project_files, write_project_document
from phlo.hostjobs import steps
from phlo.logging import get_logger
from phlo.plugins.compose.native import forget_stopped
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.runs.recorder import Asked

logger = get_logger(__name__)


@click.command("remove")
@click.argument("service_name")
@click.option("--keep-running", is_flag=True, help="Don't stop the service")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@click.option(
    "--check", "check_only", is_flag=True, help="Say what would change, and change nothing"
)
@json_option
@require_mutation_authorization("services.remove", when=lambda given: not given["check_only"])
def remove_cmd(
    service_name: str, keep_running: bool, yes: bool, check_only: bool, output_json: bool
) -> None:
    """Remove a service from the project, with what depends on it and what only it needed.

    Says which services go and asks first. Their data volumes are kept, so
    `phlo services add` brings them back.

    Examples:
        phlo services remove prometheus
        phlo services remove notebooks --check
        phlo services remove grafana --keep-running
        phlo services remove prometheus --yes
        phlo services remove fivetran
    """
    if tools := package_tools.named([service_name]):
        if not get_phlo_dir().exists():
            raise missing_phlo_project_error()
        if check_only:
            _say(package_tools.check_remove(tools[0]), output_json)
            return
        with progress_on_stderr(output_json), _removing(service_name):
            removed = package_tools.remove(tools[0], yes=yes, restart=not keep_running)
        _report_removed(service_name, removed, output_json=output_json, removed=removed)
        return
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

        if check_only:
            _say(containerless.check_remove(service_name), output_json)
            return
        with progress_on_stderr(output_json), _removing(service_name):
            removed = containerless.remove(service_name, keep_running=keep_running, yes=yes)
        _report_removed(service_name, removed, output_json=output_json, removed=removed)
        return
    phlo_dir = get_phlo_dir()
    logger.info("services_remove_requested", service_name=service_name, keep_running=keep_running)
    if not phlo_dir.exists():
        logger.error("services_remove_missing_phlo_dir", phlo_dir=str(phlo_dir))
        raise missing_phlo_project_error()
    if not (Path.cwd() / PHLO_CONFIG_FILE).exists():
        logger.error("services_remove_missing_config", project=str(Path.cwd()))
        raise user_error("project configuration not found", missing="phlo.yaml")
    config = project_settings(Path.cwd())

    discovery = ServiceDiscovery()
    all_services = discovery.discover()
    names = _named(service_name, all_services)
    if not names:
        if (kept := _without_uninstalled(config, service_name)) is not None:
            # No installed package provides it: nothing to stop, and nothing depends on it.
            if check_only:
                changes = read_project_files(Path.cwd()).changed(kept)
                _say(ServiceChange(settings=changes), output_json)
                return
            _forget(kept, service_name, discovery, phlo_dir, yes=yes, output_json=output_json)
            return
        logger.warning(
            "services_remove_unknown_service",
            service_name=service_name,
            available_count=len(all_services),
        )
        raise user_error(
            "service not found",
            details={"Service": service_name},
            run="phlo services list",
        )

    # What needs the service cannot run without it, and what only it needed has no use left.
    project_name = get_project_name()
    running = running_services(phlo_dir, project_name)
    dependents, left_alone = going_with(
        all_services,
        rendered_services(phlo_dir),
        names,
        chosen=chosen(all_services, config),
        running=running,
    )
    leaving = [*names, *dependents]
    changed = with_removed(config, leaving)
    change, stack = plan_change(
        discovery,
        config,
        changed,
        phlo_dir,
        stopping=[*leaving, *left_alone],
        running=running,
    )
    if check_only:
        _say(change, output_json)
        return
    stops = [part.name for part in change.stops]
    stopping = "" if keep_running or not stops else f" and stops {', '.join(stops)}"
    if not yes:
        show.line(
            f"This removes {show.names(leaving)} from phlo.yaml{stopping}. Data volumes are kept.",
            err=True,
        )
    confirm_action(
        "Remove these services?" if len(leaving) > 1 else f"Remove {service_name}?",
        yes=yes,
        abort=True,
    )

    stop_if_edited(Path.cwd(), change.settings)
    stopped = False
    with progress_on_stderr(output_json), _removing(service_name):
        if not keep_running:
            steps.step("Stop the services")
            # While the Compose file still knows them. Also those that have stopped already,
            # such as a setup job that is done.
            stopped = _stop(phlo_dir, project_name, stops, [*leaving, *left_alone])
            _stop_processes({*leaving, *left_alone})
        # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
        steps.step("Take it out of the project")
        write_settings(Path.cwd(), change.settings)
        clear_config_cache()
        write_stack(stack, changed, phlo_dir)
        if not keep_running and change.restarts:
            steps.step("Give the others their new settings")
            restart_services(phlo_dir, project_name, [part.name for part in change.restarts])
    logger.info("services_remove_completed", service_name=service_name)
    _report_removed(
        service_name, leaving, output_json=output_json, removed=leaving, stopped=stopped
    )


def _removing(name: str) -> contextlib.AbstractContextManager[show.Work]:
    return show.working(f"Removing {show.names(titles_of([name]))}")


def _report_removed(asked: str, names: list[str], *, output_json: bool, **data: object) -> None:
    tool = package_tools.named(names)
    asked_first = sorted(names, key=lambda name: name != asked)
    report(
        f"Removed {show.names(titles_of(asked_first))}",
        output_json=output_json,
        facts={"Data": None if tool else "kept"},
        next=[(f"phlo services add {asked}", "put it back")],
        **data,
    )


def _say(change: ServiceChange, output_json: bool) -> None:
    if output_json:
        echo_json(change.to_dict())
    else:
        describe(change)


def _named(name: str, services: Mapping[str, ServiceDefinition]) -> list[str]:
    """The services someone means: one by its name, or those of a profile, as for ``add``."""
    if name in services:
        return [name]
    return sorted(service.name for service in services.values() if service.profile == name)


def _stop(phlo_dir: Path, project_name: str, services: list[str], leaving: list[str]) -> bool:
    """Stop the running ``services`` and take the containers of all that leave away."""
    try:
        with Asked("stop", services):
            stopped = remove_containers(phlo_dir, project_name, leaving)
    except click.ClickException:
        logger.warning("services_remove_stop_exception", services=services, exc_info=True)
        stopped = False
    if not stopped:
        show.warning(f"Could not stop {', '.join(services or leaving)}.")
    return stopped


def _stop_processes(leaving: set[str]) -> None:
    """Stop those of them that run beside the containers."""
    root = Path.cwd()
    if up := sorted(leaving.intersection(processes.running(root))):
        processes.stop(up)
    forget_stopped(root, leaving)


def _without_uninstalled(config: dict, service_name: str) -> dict | None:
    """The settings without a service that no installed package provides any more.

    A package can stop shipping a service, or be uninstalled, while the project
    still lists it under ``services.enabled``. None when phlo.yaml does not name it.
    """
    changed = copy.deepcopy(config)
    enabled, disabled = normalize_services_enabled_disabled_config(changed)
    if service_name not in enabled:
        return None
    changed["services"]["enabled"] = [name for name in enabled if name != service_name]
    changed["services"]["disabled"] = [name for name in disabled if name != service_name]
    normalize_services_enabled_disabled_config(changed)
    return changed


def _forget(
    changed: dict,
    service_name: str,
    discovery: ServiceDiscovery,
    phlo_dir: Path,
    *,
    yes: bool,
    output_json: bool,
) -> None:
    """Take a service that no package provides out of the project, after asking."""
    if not yes:
        show.line(
            f"This removes {service_name} from phlo.yaml; no installed package provides it "
            "any more.",
            err=True,
        )
    confirm_action(f"Remove {service_name}?", yes=yes, abort=True)
    with progress_on_stderr(output_json):
        write_project_document(Path.cwd(), changed)
        _regenerate_compose(discovery, changed, phlo_dir)
    logger.info("services_remove_uninstalled_service", service_name=service_name)
    report(
        f"Removed {service_name} from phlo.yaml",
        output_json=output_json,
        removed=[service_name],
        uninstalled=True,
    )
