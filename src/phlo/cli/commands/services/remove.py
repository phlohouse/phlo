"""Remove a service from the project, with what needs it and what only it needed.

The change is worked out first, which is all ``--check`` does. Removal is
mutation-gated, stops the containers unless --keep-running is given, regenerates
compose, and rewrites phlo.yaml service config.
"""

from collections.abc import Mapping
from pathlib import Path

import click
import yaml

from phlo.cli.authorization_wrappers import require_mutation_authorization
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
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    _regenerate_compose,
    get_phlo_dir,
    normalize_services_enabled_disabled_config,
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
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.config.yaml_blocks import render_changes
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.runs.recorder import Asked
from phlo.yaml_reader import load_yaml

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
    """Remove a service, and the services that depend on it, from the project.

    Says which services go and asks first. Their data volumes are kept, so
    `phlo services add` brings them back.

    Examples:
        phlo services remove prometheus
        phlo services remove notebooks --check
        phlo services remove grafana --keep-running
        phlo services remove prometheus --yes
    """
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

        if check_only:
            _say(containerless.check_remove(service_name), output_json)
            return
        with progress_on_stderr(output_json):
            removed = containerless.remove(service_name, keep_running=keep_running, yes=yes)
        report(f"Removed {', '.join(removed)}.", output_json=output_json, removed=removed)
        return
    phlo_dir = get_phlo_dir()
    logger.info("services_remove_requested", service_name=service_name, keep_running=keep_running)
    if not phlo_dir.exists():
        logger.error("services_remove_missing_phlo_dir", phlo_dir=str(phlo_dir))
        raise missing_phlo_project_error()
    config_file = Path.cwd() / PHLO_CONFIG_FILE
    config = _load_config(config_file)

    discovery = ServiceDiscovery()
    all_services = discovery.discover()
    names = _named(service_name, all_services)
    if not names:
        if not check_only and _forget_uninstalled_service(
            config, config_file, service_name, discovery, phlo_dir, yes=yes
        ):
            if output_json:
                report(
                    f"Service '{service_name}' removed.",
                    output_json=True,
                    removed=[service_name],
                    uninstalled=True,
                )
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

    # What needs the service cannot run without it, and its helpers have nothing left to do.
    project_name = get_project_name()
    running = running_services(phlo_dir, project_name)
    staying = {*chosen(all_services, config), *running} - set(names)
    rendered = rendered_services(phlo_dir)
    dependents, helpers = going_with(all_services, rendered, names, staying)
    leaving = [*names, *dependents]
    changed = with_removed(config, leaving)
    change, stack = plan_change(
        discovery,
        config,
        changed,
        phlo_dir,
        stopping=[*leaving, *helpers],
        running=running,
    )
    if check_only:
        _say(change, output_json)
        return
    stops = [part.name for part in change.stops]
    stopping = "" if keep_running or not stops else f" and stops {', '.join(stops)}"
    click.echo(
        f"This removes {', '.join(leaving)} from phlo.yaml{stopping}. Data volumes are kept.",
        err=True,
    )
    confirm_action(
        "Remove these services?" if len(leaving) > 1 else f"Remove {service_name}?",
        yes=yes,
        abort=True,
    )

    stopped = False
    with progress_on_stderr(output_json):
        if not keep_running:
            # While the Compose file still knows them. Also those that have stopped already,
            # such as a setup job that is done.
            stopped = _stop(phlo_dir, project_name, stops, [*leaving, *helpers])
        if change.settings:
            # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
            config_file.write_text(change.settings["after"], encoding="utf-8")
        clear_config_cache()
        write_stack(stack, changed, phlo_dir)
        if not keep_running:
            restart_services(phlo_dir, project_name, [part.name for part in change.restarts])
    logger.info("services_remove_completed", service_name=service_name)
    report(
        f"Removed {', '.join(leaving)} from phlo.yaml.",
        output_json=output_json,
        removed=leaving,
        stopped=stopped,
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
    if services:
        click.echo(f"Stopping {', '.join(services)}...", err=True)
    try:
        with Asked("stop", services):
            stopped = remove_containers(phlo_dir, project_name, leaving)
    except click.ClickException:
        logger.warning("services_remove_stop_exception", services=services, exc_info=True)
        stopped = False
    if not stopped:
        click.echo(f"Warning: Could not stop {', '.join(services or leaving)}.", err=True)
    return stopped


def _load_config(config_file: Path) -> dict:
    if not config_file.exists():
        logger.error("services_remove_missing_config", config_file=str(config_file))
        raise user_error("project configuration not found", missing="phlo.yaml")
    try:
        config = load_yaml(config_file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise user_error(
            "invalid phlo.yaml",
            details={"File": config_file, "Error": exc},
        ) from exc
    if not isinstance(config, dict):
        raise user_error(
            "invalid phlo.yaml",
            details={"File": config_file, "Error": "top-level value must be a mapping"},
        )
    return config


def _forget_uninstalled_service(
    config: dict,
    config_file: Path,
    service_name: str,
    discovery: ServiceDiscovery,
    phlo_dir: Path,
    *,
    yes: bool,
) -> bool:
    """Drop a service phlo.yaml enables but no installed package provides any more.

    A package can stop shipping a service, or be uninstalled, while the project
    still lists it under ``services.enabled``. There is nothing left to stop or
    to depend on it, so the name only leaves the configuration. Returns False
    when phlo.yaml does not name the service, so the caller reports it as unknown.
    """
    enabled, disabled = normalize_services_enabled_disabled_config(config)
    if service_name not in enabled:
        return False
    click.echo(
        f"This removes {service_name} from phlo.yaml; no installed package provides it any more.",
        err=True,
    )
    confirm_action(f"Remove {service_name}?", yes=yes, abort=True)
    config["services"]["enabled"] = [name for name in enabled if name != service_name]
    config["services"]["disabled"] = [name for name in disabled if name != service_name]
    normalize_services_enabled_disabled_config(config)
    config_file.write_text(
        render_changes(config_file.read_text(encoding="utf-8"), config), encoding="utf-8"
    )
    logger.info("services_remove_uninstalled_service", service_name=service_name)
    click.echo(
        f"Removed '{service_name}' from phlo.yaml (no installed package provides it any more)"
    )
    _regenerate_compose(discovery, config, phlo_dir)
    return True
