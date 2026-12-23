"""Add command for rendering optional services into the project stack.

Persists the enabled/disabled service state to phlo.yaml, re-renders the
compose stack, and starts newly-added services unless --no-start is given.
The mutation requires authorization before any state changes.
"""

from __future__ import annotations

from pathlib import Path

import click
import yaml

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.common import (
    load_compose_service_names,
    parse_service_args,
    run_compose,
    validate_requested_profiles,
)
from phlo.cli.commands.services.start import (
    _wait_for_services_ready,
    describe_missing_env,
    missing_required_env_vars,
)
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    _regenerate_compose,
    _run_service_hooks,
    get_phlo_dir,
    get_profile_service_names,
    normalize_services_enabled_disabled_config,
)
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import echo_json, json_option, user_error
from phlo.config.yaml_blocks import render_changes
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.runs.recorder import Asked
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)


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


def _update_config_enabled_services(
    config: dict,
    *,
    services_to_enable: list[str],
) -> tuple[list[str], list[str]]:
    """Persist enabled/disabled service state into phlo.yaml."""
    enabled_names, disabled_names = normalize_services_enabled_disabled_config(config)
    enabled_set = set(enabled_names)
    disabled_set = set(disabled_names)

    for service_name in services_to_enable:
        enabled_set.add(service_name)
        disabled_set.discard(service_name)

    services_config = config.setdefault("services", {})
    if not isinstance(services_config, dict):
        services_config = {}
        config["services"] = services_config

    services_config["enabled"] = sorted(enabled_set)
    services_config["disabled"] = sorted(disabled_set)
    return services_config["enabled"], services_config["disabled"]


def _start_services(
    *,
    phlo_dir: Path,
    project_name: str,
    profile_names: tuple[str, ...],
    service_names: list[str],
) -> bool:
    """Start newly-added services; return whether they started."""
    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=profile_names,
    )
    cmd.extend(["up", "-d", *service_names])
    try:
        with Asked("start", service_names):
            result = run_compose(cmd, check=False, capture_output=False)
    except click.ClickException:
        logger.error(
            "services_add_start_exception",
            project_name=project_name,
            profile_count=len(profile_names),
            service_count=len(service_names),
            exc_info=True,
        )
        click.echo("Warning: Could not start services.", err=True)
        click.echo(f"Command: {' '.join(cmd)}", err=True)
        return False

    if result.returncode != 0:
        logger.warning(
            "services_add_start_failed",
            project_name=project_name,
            profile_count=len(profile_names),
            service_count=len(service_names),
            returncode=result.returncode,
        )
        click.echo("Warning: Could not start requested services.", err=True)
        click.echo(f"Command: {' '.join(cmd)}", err=True)
        return False

    logger.info(
        "services_add_start_succeeded",
        project_name=project_name,
        profile_count=len(profile_names),
        service_count=len(service_names),
    )
    return True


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
@json_option
@require_mutation_authorization("services.add")
def add_cmd(
    service_name: str | None,
    profiles: tuple[str, ...],
    services: tuple[str, ...],
    no_start: bool,
    output_json: bool,
) -> None:
    """Add optional services or profiles to the rendered project stack.

    Examples:
        phlo services add phlo-api
        phlo services add --profile api
        phlo services add observability
        phlo services add --service phlo-api --service observatory --no-start
    """
    result = _add_services(service_name, profiles, services, no_start)
    if output_json:
        echo_json(result)


def _add_services(
    service_name: str | None,
    profiles: tuple[str, ...],
    services: tuple[str, ...],
    no_start: bool,
) -> dict[str, object]:
    """Add the services or profiles; return what changed."""
    phlo_dir = get_phlo_dir()
    config_file = Path.cwd() / PHLO_CONFIG_FILE
    logger.info(
        "services_add_requested",
        positional_service=service_name,
        profile_count=len(profiles),
        explicit_service_arg_count=len(services),
        no_start=no_start,
    )

    if not phlo_dir.exists():
        logger.error("services_add_missing_phlo_dir", phlo_dir=str(phlo_dir))
        raise user_error(
            ".phlo directory not found.",
            run="phlo services init",
            reason_code="project_not_initialised",
        )

    config = _load_project_config(config_file)
    discovery = ServiceDiscovery()
    all_services = discovery.discover()

    normalized_profiles = validate_requested_profiles(profiles)
    explicit_services = parse_service_args(services)
    # A bare positional name that matches a profile but no service is treated
    # as a profile request, so `add observability` behaves like `--profile
    # observability`.
    if service_name:
        available_profiles = discovery.get_available_profiles()
        if service_name in available_profiles and service_name not in all_services:
            normalized_profiles = tuple(dict.fromkeys([*normalized_profiles, service_name]))
        else:
            explicit_services = [service_name, *explicit_services]
            explicit_services = list(dict.fromkeys(explicit_services))

    if not normalized_profiles and not explicit_services:
        raise click.ClickException("Specify a service name, --service, or --profile.")

    unknown_services = [name for name in explicit_services if name not in all_services]
    installed_packages = False
    if unknown_services:
        installed_packages = _install_service_packages(unknown_services)
        discovery = ServiceDiscovery()
        all_services = discovery.discover()
        unknown_services = [name for name in explicit_services if name not in all_services]
    if unknown_services:
        raise click.ClickException(f"Unknown service name(s): {', '.join(unknown_services)}")

    profile_services = get_profile_service_names(normalized_profiles)
    services_to_enable = list(dict.fromkeys([*profile_services, *explicit_services]))

    if not services_to_enable:
        raise click.ClickException("Nothing to add.")

    result: dict[str, object] = {
        "profiles": list(normalized_profiles),
        "services": explicit_services,
        "enabled": services_to_enable,
        "installed_packages": installed_packages,
        "started": False,
    }
    _update_config_enabled_services(config, services_to_enable=services_to_enable)

    # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
    config_file.write_text(
        render_changes(config_file.read_text(encoding="utf-8"), config), encoding="utf-8"
    )

    logger.info(
        "services_add_config_updated",
        service_count=len(services_to_enable),
        profile_count=len(normalized_profiles),
    )
    click.echo(f"Updated: {PHLO_CONFIG_FILE}")

    _regenerate_compose(discovery, config, phlo_dir)

    if normalized_profiles:
        click.echo(f"Added profiles: {', '.join(normalized_profiles)}")
    if explicit_services:
        click.echo(f"Added services: {', '.join(explicit_services)}")
    _explain_external_services(explicit_services, all_services)

    if no_start:
        return result

    click.echo("")
    services_to_start = _configured_services(phlo_dir, all_services, services_to_enable)
    if not services_to_start:
        return result

    click.echo("Starting newly-added services...")
    if _start_services(
        phlo_dir=phlo_dir,
        project_name=get_project_name(),
        profile_names=normalized_profiles,
        service_names=services_to_start,
    ):
        result["started"] = True
        click.echo("Services added and started.")
        _refresh_running_services(
            phlo_dir=phlo_dir, project_name=get_project_name(), started=services_to_start
        )
        if installed_packages:
            _restart_project_runtimes(phlo_dir=phlo_dir, project_name=get_project_name())
        _run_post_start_hooks(
            phlo_dir=phlo_dir, project_name=get_project_name(), started=services_to_start
        )
    else:
        click.echo(
            "Services added but not started; run phlo services start once the error is fixed."
        )
    return result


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


def _refresh_running_services(*, phlo_dir: Path, project_name: str, started: list[str]) -> None:
    """Recreate running services whose configuration the new services changed.

    Adding a service can change other services' settings (adding the observer
    points Dagster's events at it; adding the catalogue points Dagster and
    phlo-api at it). Compose recreates only the services whose configuration
    changed; stopped services stay stopped.
    """
    base = compose_base_cmd(phlo_dir=phlo_dir, project_name=project_name)
    try:
        listed = run_compose(
            [*base, "ps", "--services", "--status", "running"], capture_output=True
        )
    except click.ClickException:
        return
    running = (
        [name for name in (listed.stdout or "").split() if name not in started]
        if listed.returncode == 0
        else []
    )
    if not running:
        return
    try:
        with Asked("restart", running):
            result = run_compose([*base, "up", "-d", "--no-deps", *running], capture_output=False)
        applied = result.returncode == 0
    except click.ClickException:
        applied = False
    if not applied:
        click.echo(
            "Warning: could not apply the new settings to running services; "
            "run `phlo services start` to apply them.",
            err=True,
        )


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
        ready = _wait_for_services_ready(
            backend=select_project_container_backend(),
            project_name=project_name,
            compose_file=compose_file,
            service_names=names,
        )
    except click.ClickException as exc:
        click.echo(
            f"Warning: {exc.format_message()}\nThe new services are not set up yet; "
            "run `phlo services start` once they are healthy.",
            err=True,
        )
        return
    _run_service_hooks(
        "post_start",
        [name for name in names if name in ready],
        project_name=project_name,
        project_root=Path.cwd(),
    )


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


def _install_service_packages(names: list[str]) -> bool:
    """Install the first-party packages that provide ``names``, as uv add would.

    Only names the plugin registry lists are installed. A package can ship a
    service under an entry of another type, so discovery afterwards decides;
    any name still missing is reported as unknown by the caller.
    """
    from phlo.plugins.project_install import PluginInstallError, install_packages
    from phlo.plugins.registry_client import get_plugin

    packages = []
    for name in names:
        entry = get_plugin(name)
        if entry is not None:
            packages.append(entry.package)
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
