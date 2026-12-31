"""Restart command for restarting services.

Restarts rendered compose services, optionally scoped with --profile or
--service, with optional pre-start image builds and dev-mode source mounts.
Requires an initialized compose project and passes mutation authorization
before touching running services.
"""

from collections.abc import Mapping
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.helper import start_with_services
from phlo.cli.commands.services import processes
from phlo.cli.commands.services.common import (
    compose_failure,
    default_compose_profiles,
    default_compose_service_names,
    load_enabled_service_names,
    parse_service_args,
    run_compose,
    service_names,
    validate_requested_profiles,
)
from phlo.cli.commands.services.running import require_rendered, running_services
from phlo.cli.commands.services.start import _wait_for_services_ready
from phlo.cli.commands.services.tool_use import titles_of
from phlo.cli.commands.services.utils import (
    ensure_compose_project,
    get_profile_service_names,
    require_container_backend,
)
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import json_option, report
from phlo.config.project import runs_without_containers
from phlo.hostjobs import steps
from phlo.logging import get_logger

logger = get_logger(__name__)

RESTART_READINESS_TIMEOUT_SECONDS = 180
LOOK = [("phlo services status", "see how each one is")]


def _restart_processes(names: list[str], refused: Mapping[str, object]) -> list[str] | None:
    """Restart all that is asked for as processes. ``None`` when there are containers too."""
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless

        containerless.refuse_options(names, refused)
        containerless.stop(names)
        containerless.start(names, build=bool(refused.get("--build")))
        return names or processes.running(Path.cwd())
    if (any(refused.values()) and not names) or not _only_processes(names):
        return None
    if used := [name for name, value in refused.items() if value and name != "--backend"]:
        raise click.UsageError(
            f"{', '.join(used)} needs containers, and {', '.join(names)} runs as a process here."
        )
    names = names or processes.running(Path.cwd())
    processes.restart(names)
    return names


def _only_processes(names: list[str]) -> bool:
    """Whether all that is to restart runs as a process, after ``phlo services start --native``."""
    here = set(processes.own(Path.cwd()) if names else processes.running(Path.cwd()))
    if not here or names:
        return bool(here) and here.issuperset(names)
    return not running_services(Path.cwd() / ".phlo", get_project_name())


def _processes_among(names: list[str]) -> list[str]:
    """Those of ``names``, or of all services, that ``phlo services start --native`` runs."""
    if names:
        # One that someone stopped comes back as what it was.
        return [name for name in processes.own(Path.cwd()) if name in names]
    return processes.running(Path.cwd())


def _without(names: list[str], native: list[str]) -> list[str]:
    return [name for name in names if name not in native]


@click.command("restart", help="Restart the project's services.")
@click.option("--build", is_flag=True, help="Build images before starting")
@click.option(
    "--profile",
    multiple=True,
    help="Restart optional profile services (e.g., observability, api)",
)
@service_names("Restart only specific service(s) (e.g., --service postgres,minio)")
@click.option(
    "--dev",
    is_flag=True,
    help="Development mode: mount local phlo source for instant iteration",
)
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@json_option
@require_mutation_authorization("services.restart")
@show.while_working(
    lambda service, **_: (
        "Restarting "
        + (show.names(titles_of(parse_service_args(service))) or "the project's services")
    )
)
def restart_cmd(
    build: bool,
    profile: tuple[str, ...],
    service: tuple[str, ...],
    dev: bool,
    backend_name: str | None,
    output_json: bool,
):
    """Restart the project's services.

    Combines stop and start in a single command for convenience, and returns
    once the restarted services are ready.

    Examples:
        phlo services restart
        phlo services restart --profile observability
        phlo services restart postgres
        phlo services restart --build
    """
    refused = {"--build": build, "--dev": dev, "--profile": profile, "--backend": backend_name}
    restarted = _restart_processes(parse_service_args(service), refused)
    if restarted is not None:
        said = f"{show.names(titles_of(restarted))} restarted" if restarted else "No services run"
        report(said, output_json=output_json, next=LOOK if restarted else (), restarted=restarted)
        return
    require_container_backend(backend_name)
    if dev:
        logger.warning("services_restart_dev_mode_not_supported")
        raise click.UsageError("dev mode not implemented for restart")

    phlo_dir = ensure_compose_project()
    project_name = get_project_name()
    profile = validate_requested_profiles(profile)
    logger.info(
        "services_restart_requested",
        project_name=project_name,
        build=build,
        profile_count=len(profile),
    )

    # Parse comma-separated services
    services_list = parse_service_args(service)
    require_rendered(phlo_dir, services_list)

    # When --profile is specified without --service, target only profile services
    if profile and not services_list:
        services_list = get_profile_service_names(profile)
        if not services_list:
            profile_list = ", ".join(profile)
            logger.warning(
                "services_restart_profile_resolved_empty",
                project_name=project_name,
                profiles=profile_list,
            )
            raise click.UsageError(f"profile(s) resolve to no services: {profile_list}")
    logger.info(
        "services_restart_targets_resolved",
        project_name=project_name,
        service_count=len(services_list),
        service_names=services_list,
    )

    # A full restart covers the profile services the project enabled in
    # phlo.yaml too, as `phlo services start` does.
    compose_file = phlo_dir / "docker-compose.yml"
    enabled_names = load_enabled_service_names(Path.cwd())
    targets = services_list or default_compose_service_names(compose_file, enabled_names)
    asked = services_list
    native = _processes_among(services_list)
    targets = _without(targets, native)
    services_list = _without(services_list, native)
    if not services_list:
        profile = default_compose_profiles(compose_file, enabled_names)

    # A full restart uses `down` so containers orphaned by config changes are
    # removed too; targeting named services only stops those containers.
    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=profile,
        backend_name=backend_name,
    )
    if services_list:
        cmd.extend(["stop", *services_list])
    else:
        cmd.append("down")
    logger.info(
        "services_restart_stop_started",
        project_name=project_name,
        service_count=len(services_list),
        service_names=services_list,
    )

    from phlo.runs.recorder import Asked

    steps.coming(["Stop the services", "Start the services", "Wait until they answer"])
    steps.step("Stop the services")
    with Asked("restart", services_list):
        result = run_compose(cmd, check=False, capture_output=False)
    if result.returncode != 0:
        logger.warning(
            "services_restart_stop_failed",
            project_name=project_name,
            returncode=result.returncode,
            service_count=len(services_list),
            service_names=services_list,
        )
        show.warning(f"Stopping the services failed with code {result.returncode}.")
    else:
        logger.info(
            "services_restart_stop_completed",
            project_name=project_name,
            service_count=len(services_list),
            service_names=services_list,
        )

    # Start services
    steps.step("Start the services")
    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=profile,
        backend_name=backend_name,
    )
    cmd.extend(["up", "-d"])

    if build:
        cmd.append("--build")

    # Nor may a container start for a service that is a process, by itself or for another.
    cmd.extend(["--no-deps"] if native else [])
    if services_list or profile or native:
        # An active profile must not start the rest of its services.
        cmd.extend(targets)
    logger.info(
        "services_restart_start_started",
        project_name=project_name,
        service_count=len(services_list),
        service_names=services_list,
        build=build,
    )

    result = run_compose(cmd, check=False, capture_output=False)
    if result.returncode == 0:
        if not services_list:
            start_with_services(Path.cwd(), targets)
        # Compose returns once the containers exist, before their services answer.
        _wait_for_services_ready(
            backend=select_project_container_backend(cli_backend=backend_name),
            project_name=project_name,
            compose_file=compose_file,
            service_names=targets,
            timeout_seconds=RESTART_READINESS_TIMEOUT_SECONDS,
        )
        processes.restart(native)
        logger.info(
            "services_restart_succeeded",
            project_name=project_name,
            service_count=len(services_list),
            service_names=services_list,
            build=build,
        )
        if asked:
            report(
                f"{show.names(titles_of(asked))} restarted",
                output_json=output_json,
                next=LOOK,
                project=project_name,
                restarted=asked,
            )
        else:
            report(
                "The project's services restarted",
                output_json=output_json,
                next=LOOK,
                project=project_name,
                restarted=[],
            )
    else:
        logger.error(
            "services_restart_start_failed",
            project_name=project_name,
            returncode=result.returncode,
            service_count=len(services_list),
            service_names=services_list,
        )
        raise click.ClickException(
            compose_failure("start the services again", cmd, result.returncode)
        )
