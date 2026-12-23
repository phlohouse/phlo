"""Remove command for removing services from the project.

Computes the transitive dependent closure of the target service and refuses
to remove a service others still depend on. Removal is mutation-gated,
stops the containers unless --keep-running is given, regenerates compose,
and rewrites phlo.yaml service config.
"""

from collections.abc import Mapping
from pathlib import Path
from subprocess import TimeoutExpired

import click
import yaml

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    _regenerate_compose,
    get_phlo_dir,
    normalize_services_enabled_disabled_config,
)
from phlo.cli.infrastructure.command import run_command
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import (
    confirm_action,
    json_option,
    missing_phlo_project_error,
    report,
    user_error,
)
from phlo.config.project import runs_without_containers
from phlo.config.yaml_blocks import render_changes
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)


def _dependent_closure(
    all_services: Mapping[str, object],
    service_name: str,
) -> list[str]:
    """Return services that directly or transitively depend on a service."""
    dependents: list[str] = []
    queue = [service_name]
    seen = {service_name}
    while queue:
        current = queue.pop(0)
        for candidate_name, candidate in all_services.items():
            depends_on = getattr(candidate, "depends_on", [])
            if current not in depends_on or candidate_name in seen:
                continue
            seen.add(candidate_name)
            dependents.append(candidate_name)
            queue.append(candidate_name)
    return dependents


@click.command("remove")
@click.argument("service_name")
@click.option("--keep-running", is_flag=True, help="Don't stop the service")
@click.option("--yes", "-y", is_flag=True, help="Do not ask for confirmation.")
@json_option
@require_mutation_authorization("services.remove")
def remove_cmd(service_name: str, keep_running: bool, yes: bool, output_json: bool):
    """Remove a service, and the services that depend on it, from the project.

    Says which services go and asks first. Their data volumes are kept, so
    `phlo services add` brings them back.

    Examples:
        phlo services remove prometheus
        phlo services remove grafana --keep-running
        phlo services remove prometheus --yes
    """
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

        removed = containerless.remove(service_name, keep_running=keep_running, yes=yes)
        report(f"Removed {', '.join(removed)}.", output_json=output_json, removed=removed)
        return
    phlo_dir = get_phlo_dir()
    config_file = Path.cwd() / PHLO_CONFIG_FILE
    logger.info(
        "services_remove_requested",
        service_name=service_name,
        keep_running=keep_running,
    )

    if not phlo_dir.exists():
        logger.error("services_remove_missing_phlo_dir", phlo_dir=str(phlo_dir))
        raise missing_phlo_project_error()

    # Load project config
    if config_file.exists():
        try:
            with config_file.open() as f:
                config = load_yaml(f) or {}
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
    else:
        logger.error("services_remove_missing_config", config_file=str(config_file))
        raise user_error("project configuration not found", missing="phlo.yaml")

    # Discover available services
    discovery = ServiceDiscovery()
    all_services = discovery.discover()

    if service_name not in all_services and _forget_uninstalled_service(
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

    if service_name not in all_services:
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

    service = all_services[service_name]

    # Removing a service also removes anything that depends on it, directly
    # or transitively; those services cannot run once their dependency is gone.
    dependent_names = _dependent_closure(all_services, service.name)
    going = ", ".join([service_name, *dependent_names])
    stopping = "" if keep_running else f" and stops {service_name}"
    click.echo(
        f"This removes {going} from phlo.yaml{stopping}. Data volumes are kept.",
        err=True,
    )
    confirm_action(
        "Remove these services?" if dependent_names else f"Remove {service_name}?",
        yes=yes,
        abort=True,
    )

    # Stop the service first if running
    stopped = False
    if not keep_running:
        project_name = get_project_name()

        if not output_json:
            click.echo(f"Stopping {service_name}...")
        logger.info(
            "services_remove_stop_started",
            project_name=project_name,
            service_name=service_name,
        )

        try:
            cmd = compose_base_cmd(
                phlo_dir=phlo_dir,
                project_name=project_name,
                profiles=() if not service.profile else (service.profile,),
            )
            cmd.extend(["stop", service_name])
            result = run_command(cmd, check=False, capture_output=False)
            stopped = result.returncode == 0
            if result.returncode != 0:
                click.echo(f"Warning: Could not stop {service_name}.", err=True)
                logger.warning(
                    "services_remove_stop_failed",
                    project_name=project_name,
                    service_name=service_name,
                    returncode=result.returncode,
                )
            else:
                logger.info(
                    "services_remove_stop_completed",
                    project_name=project_name,
                    service_name=service_name,
                )
        except (FileNotFoundError, TimeoutExpired, OSError) as exc:
            logger.warning(
                "services_remove_stop_exception",
                project_name=project_name,
                service_name=service_name,
                error_type=type(exc).__name__,
                exc_info=True,
            )
            click.echo(f"Warning: Could not stop {service_name}.", err=True)

    # Update config
    enabled, disabled = normalize_services_enabled_disabled_config(config)
    canonical_service_name = service.name

    names_to_disable = [canonical_service_name, *dependent_names]

    # Remove from enabled if present; add to disabled.
    enabled = [name for name in enabled if name not in names_to_disable]
    disabled.extend(names_to_disable)
    config["services"]["enabled"] = enabled
    config["services"]["disabled"] = disabled
    normalize_services_enabled_disabled_config(config)

    # Write updated config
    # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
    config_file.write_text(
        render_changes(config_file.read_text(encoding="utf-8"), config), encoding="utf-8"
    )
    logger.info("services_remove_config_updated", service_name=service_name)

    if not output_json:
        if dependent_names:
            click.echo(
                f"Removed '{service_name}' and dependent services from phlo.yaml: "
                + ", ".join(dependent_names)
            )
        else:
            click.echo(f"Removed '{service_name}' from phlo.yaml")

    # Regenerate docker-compose.yml
    _regenerate_compose(discovery, config, phlo_dir)
    logger.info("services_remove_completed", service_name=service_name)

    report(
        f"Service '{service_name}' removed.",
        output_json=output_json,
        removed=names_to_disable,
        stopped=stopped,
    )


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
