"""Stop command for stopping services.

Stops compose-project services (optionally removing volumes) or native
dev processes, emits service-lifecycle events, and reports containers
left running under the project. Mutation is authorization-gated; a
failed leftover-container check only warns, it never fails the stop.
Services that ``phlo services start --native`` runs as processes stop with
the containers beside them.
"""

from pathlib import Path
from uuid import uuid4

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.helper import stop_with_services
from phlo.cli.commands.services import processes
from phlo.cli.commands.services.common import (
    compose_failure,
    load_compose_service_names,
    parse_service_args,
    run_compose,
    service_names,
    validate_requested_profiles,
)
from phlo.cli.commands.services.processes import _stop_native_services
from phlo.cli.commands.services.running import require_rendered
from phlo.cli.commands.services.tool_use import titles_of
from phlo.cli.commands.services.utils import (
    _emit_service_lifecycle_events,
    ensure_compose_project,
    get_profile_service_names,
    require_container_backend,
)
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import select_project_container_backend
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import confirm_action, json_option, report
from phlo.config.project import runs_without_containers
from phlo.hostjobs import steps
from phlo.logging import get_logger
from phlo.plugins.compose.native import note_stopped
from phlo.plugins.discovery.services import ServiceDiscovery

logger = get_logger(__name__)

START_AGAIN = [("phlo services start", "start them again")]


def _remaining_project_containers(project_name: str, backend_name: str | None) -> list[str]:
    """Return running containers still attached to the compose project."""
    try:
        backend = select_project_container_backend(cli_backend=backend_name)
        return [container.name for container in backend.list_project_containers(project_name)]
    except Exception:
        logger.warning("services_stop_remaining_container_check_failed", exc_info=True)
        return []


@click.command("stop", help="Stop the project's services.")
@click.option(
    "-v",
    "--volumes",
    is_flag=True,
    help="Also delete the services' data volumes. This cannot be undone; asks first.",
)
@click.option(
    "--yes",
    is_flag=True,
    help="Delete volumes without asking (required with --volumes when not in a terminal).",
)
@click.option(
    "--native",
    "stop_native",
    is_flag=True,
    help="Stop only the services that run as processes (`phlo services start --native`)",
)
@click.option(
    "--profile",
    multiple=True,
    help="Stop optional profile services",
)
@service_names(
    "Stop only specific service(s) (e.g., --service postgres,minio or --service postgres --service minio)"
)
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@json_option
@require_mutation_authorization("services.stop")
@show.while_working(
    lambda *, service, profile, **_: (
        f"Stopping {show.names([*titles_of(parse_service_args(service)), *profile])}"
        if service or profile
        else "Stopping the project's services"
    )
)
def stop_cmd(
    volumes: bool,
    yes: bool,
    stop_native: bool,
    profile: tuple[str, ...],
    service: tuple[str, ...],
    backend_name: str | None,
    output_json: bool,
):
    """Stop the project's services.

    Examples:
        phlo services stop
        phlo services stop --volumes --yes
        phlo services stop --profile observability
        phlo services stop postgres
        phlo services stop postgres minio
    """
    project_root = Path.cwd()
    if runs_without_containers(project_root):
        from phlo.cli.commands.services import containerless

        processes.refuse_container_options(
            {"--volumes": volumes, "--profile": profile, "--backend": backend_name}
        )
        stopped = containerless.stop(parse_service_args(service), asked=True)
        if not parse_service_args(service):
            stop_with_services(project_root)
        report(
            f"{show.names(titles_of(stopped))} stopped" if stopped else "No services were running",
            output_json=output_json,
            next=START_AGAIN if stopped else (),
            project=get_project_name(),
            stopped=stopped,
        )
        return
    # Without a service to stop, Compose would take the whole project down instead.
    profile = validate_requested_profiles(profile)
    if profile and not get_profile_service_names(profile):
        raise click.UsageError(f"profile(s) resolve to no services: {', '.join(profile)}")
    if volumes:
        if parse_service_args(service):
            # Compose only deletes volumes when it takes the whole project down.
            raise click.UsageError(
                "Can't use --volumes with --service: it deletes every service's data.\n\n"
                "Reset only these services' data:\n"
                f"    phlo services reset --service {','.join(parse_service_args(service))}"
            )
        # Compose takes the whole project down: default services stop too, and
        # every volume the project declares is deleted, whatever the profile.
        scope = (
            f"the default services and the {', '.join(profile)} profile services"
            if profile
            else "every service"
        )
        if not yes:
            show.line(
                f"This stops {scope} and deletes all of the project's data volumes, "
                "including the default services' data. This cannot be undone.",
                err=True,
            )
        confirm_action("Delete the data volumes?", yes=yes, abort=True)
    lifecycle_request_id = uuid4().hex
    logger.info(
        "services_stop_requested",
        project_name=get_project_name(),
        stop_native=stop_native,
        volumes=volumes,
        profile_count=len(profile),
        service_args_count=len(service),
    )
    if stop_native:
        before = set(processes.running(project_root))
        _stop_native_services(project_root, service, lifecycle_request_id)
        note_stopped(project_root, before - set(processes.running(project_root)))
    else:
        _stop_processes_beside(volumes, profile, service)

    # If --native was explicitly requested, skip Docker unless --volumes, --profile, or --service also given.
    if stop_native and not volumes and not profile and not service:
        logger.info("services_stop_native_only_completed", project_name=get_project_name())
        report(
            "The services that ran as processes stopped",
            output_json=output_json,
            next=START_AGAIN,
            native=True,
        )
        return

    _stop_compose_services(
        volumes, profile, service, backend_name, project_root, lifecycle_request_id, output_json
    )


def _stop_processes_beside(
    volumes: bool, profile: tuple[str, ...], service: tuple[str, ...]
) -> None:
    """Stop those of the services to stop that run as processes beside the containers."""
    names = parse_service_args(service)
    if profile and not names and not volumes:
        names = get_profile_service_names(profile)
    # Deleting the volumes takes the whole project down, whatever the profile.
    processes.stop(names, asked=True)


def _stop_compose_services(
    volumes: bool,
    profile: tuple[str, ...],
    service: tuple[str, ...],
    backend_name: str | None,
    project_root: Path,
    lifecycle_request_id: str,
    output_json: bool = False,
) -> None:
    require_container_backend(backend_name)
    phlo_dir = ensure_compose_project()
    project_name = get_project_name()

    # Parse comma-separated services
    services_list = parse_service_args(service)
    require_rendered(phlo_dir, services_list)

    # When --profile is specified without --service, target only profile services.
    # With --volumes, use compose down for the profile so dependencies and project
    # volumes created by the profile are removed too.
    if profile and not services_list and not volumes:
        services_list = get_profile_service_names(profile)
    logger.info(
        "services_stop_targets_resolved",
        project_name=project_name,
        service_count=len(services_list),
        service_names=services_list,
    )

    steps.step("Stop the services")
    docker_targets = services_list
    if not docker_targets:
        docker_targets = load_compose_service_names(phlo_dir / "docker-compose.yml")
    if docker_targets:
        _emit_service_lifecycle_events(
            "pre_stop",
            docker_targets,
            project_name=project_name,
            project_root=project_root,
            request_id=lifecycle_request_id,
            metadata={"native": False},
        )

    compose_profiles = profile
    # Enable every discovered profile for a full stop: compose only operates
    # on services whose profile is active, so without these flags `down`
    # would leave profile-scoped services running.
    if not services_list and not profile:
        compose_profiles = tuple(sorted(ServiceDiscovery().get_available_profiles()))

    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        profiles=compose_profiles,
        backend_name=backend_name,
        creates_containers=False,
    )

    if services_list:
        # Stop specific services only
        cmd.extend(["stop", *services_list])
    else:
        # Stop all services
        # Also remove containers of services the project no longer generates
        # (a companion whose phlo.yaml key was removed), which would otherwise
        # keep running unseen.
        cmd.extend(["down", "--remove-orphans"])
        if volumes:
            cmd.append("-v")
    logger.info(
        "services_stop_docker_started",
        project_name=project_name,
        service_count=len(services_list),
        service_names=services_list,
        volumes=volumes,
    )

    from phlo.runs.recorder import Asked

    with Asked("stop", services_list):
        result = run_compose(cmd, check=False, capture_output=False)
    if result.returncode == 0:
        remaining = (
            [] if services_list else _remaining_project_containers(project_name, backend_name)
        )
        if remaining:
            logger.error(
                "services_stop_left_running_containers",
                project_name=project_name,
                remaining_count=len(remaining),
                remaining_containers=remaining,
            )
            raise click.ClickException(
                "container compose completed but containers still running: " + ", ".join(remaining)
            )
        logger.info(
            "services_stop_succeeded",
            project_name=project_name,
            service_count=len(docker_targets),
            service_names=docker_targets,
            volumes=volumes,
        )
        if docker_targets:
            _emit_service_lifecycle_events(
                "post_stop",
                docker_targets,
                project_name=project_name,
                project_root=project_root,
                request_id=lifecycle_request_id,
                status="success",
                metadata={"native": False},
            )
        if services_list:
            report(
                f"{show.names(titles_of(services_list))} stopped",
                output_json=output_json,
                next=START_AGAIN,
                project=project_name,
                stopped=services_list,
                volumes_deleted=volumes,
            )
        else:
            if not profile:
                stop_with_services(Path.cwd())
            report(
                "The project's services stopped",
                output_json=output_json,
                facts={"Data": "deleted with the volumes" if volumes else None},
                next=START_AGAIN,
                project=project_name,
                stopped=docker_targets,
                volumes_deleted=volumes,
            )
    else:
        logger.error(
            "services_stop_failed",
            project_name=project_name,
            returncode=result.returncode,
            service_count=len(docker_targets),
            service_names=docker_targets,
            volumes=volumes,
        )
        if docker_targets:
            _emit_service_lifecycle_events(
                "post_stop",
                docker_targets,
                project_name=project_name,
                project_root=project_root,
                request_id=lifecycle_request_id,
                status="failure",
                metadata={"native": False, "returncode": result.returncode},
            )
        raise click.ClickException(compose_failure("stop the services", cmd, result.returncode))
