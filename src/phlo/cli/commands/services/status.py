"""Show service state via the ``phlo services status`` command.

Wraps ``compose ps`` for the project, emitting either a table or JSON; a
failed compose invocation surfaces as a ClickException rather than a
traceback.
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.commands.services.common import parse_service_args, run_compose, service_names
from phlo.cli.commands.services.processes import _pid_running
from phlo.cli.commands.services.utils import (
    _load_native_state,
    ensure_compose_project,
    require_container_backend,
)
from phlo.cli.contract import PhloCommand
from phlo.cli.infrastructure.compose import compose_base_cmd
from phlo.cli.infrastructure.container_backend import (
    ContainerRuntimeUnavailable,
    select_project_container_backend,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import json_envelope, user_error
from phlo.config.project import runs_without_containers
from phlo.logging import get_logger

logger = get_logger(__name__)


@click.command("status", cls=PhloCommand)
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@click.option("--json", "output_json", is_flag=True, help="Output as JSON")
@service_names(
    "Show only specific service(s), e.g. --service postgres,minio or --service postgres."
)
def status_cmd(backend_name: str | None, output_json: bool, service: tuple[str, ...]):
    """Show whether the project's services are running.

    Examples:
        phlo services status
        phlo services status --json
    """
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import containerless, tool_containers

        asked = parse_service_args(service)
        rows: list[dict[str, object]] = _running_native_services(Path.cwd(), asked) + [
            {
                "service": name,
                "name": name,
                "state": "running",
                "status": "Up (in a container)",
                "ports": [],
            }
            for name in tool_containers.running(Path.cwd())
            if not asked or name in asked
        ]
        _report_native_only(rows, output_json, stopped=containerless.stopped(asked))
        return
    phlo_dir = ensure_compose_project()
    project_name = get_project_name()
    services_list = parse_service_args(service)
    native = _running_native_services(Path.cwd(), services_list)
    only_native_asked = set(services_list) <= {str(row["service"]) for row in native}
    if (
        native
        and only_native_asked
        and not _container_backend_available(backend_name, project_name)
    ):
        # A stack run with --native alone needs no running container runtime. A named
        # service that is not native does: leaving it out would hide it.
        _report_native_only(native, output_json)
        return
    require_container_backend(backend_name)
    logger.info(
        "services_status_requested",
        project_name=project_name,
        phlo_dir=str(phlo_dir),
        service_names=services_list,
    )

    cmd = compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name=project_name,
        backend_name=backend_name,
        creates_containers=False,
    )
    cmd.extend(["ps", *services_list, "--format", "json"])

    result = run_compose(cmd, check=False, capture_output=True)
    if result.returncode != 0:
        logger.warning(
            "services_status_failed",
            project_name=project_name,
            returncode=result.returncode,
        )
        raise user_error(
            "Could not check service status.",
            reason_code="service_status_failed",
            run="phlo services status",
        )
    try:
        services = _parse_compose_json_status(result.stdout or "") + native
    except json.JSONDecodeError as exc:
        raise user_error(
            "Could not parse container status output.", reason_code="invalid_container_status"
        ) from exc
    if output_json:
        show.raw(
            json_envelope(
                data=services,
                next_steps=(
                    [{"command": "phlo services start", "when": "No services are running"}]
                    if not services
                    else []
                ),
            )
        )
        logger.info("services_status_succeeded", project_name=project_name, output="json")
        return

    if services:
        _list_services(services)
    else:
        show.attention("No services are running", next=[("phlo services start", "start them")])
    logger.info("services_status_succeeded", project_name=project_name)


def _parse_compose_json_status(stdout: str) -> list[dict[str, object]]:
    """Parse compose ps JSON output across Docker Compose variants."""
    text = stdout.strip()
    if not text:
        return []

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Compose v2 emits a single JSON array; some builds emit one object
        # per line instead. Fall back to line-delimited parsing.
        parsed = [json.loads(line) for line in text.splitlines() if line.strip()]

    if not isinstance(parsed, (dict, list)):
        raise json.JSONDecodeError("Expected an object or array", text, 0)
    items = [parsed] if isinstance(parsed, dict) else parsed

    services: list[dict[str, object]] = []
    for item in items:
        if not isinstance(item, dict):
            raise json.JSONDecodeError("Expected a service object", text, 0)
        services.append(
            {
                "service": item.get("Service") or item.get("Name") or item.get("service"),
                "name": item.get("Name") or item.get("Container") or item.get("name"),
                "state": item.get("State") or item.get("state"),
                "status": item.get("Status") or item.get("status"),
                "ports": item.get("Publishers") or item.get("Ports") or item.get("ports") or [],
            }
        )
    return services


def _running_native_services(
    project_root: Path, services_list: list[str]
) -> list[dict[str, object]]:
    """Services started with ``--native`` whose process is still alive."""
    rows: list[dict[str, object]] = []
    for name, entry in sorted(_load_native_state(project_root).items()):
        if services_list and name not in services_list:
            continue
        pid = entry.get("pid") if isinstance(entry, dict) else None
        if not _pid_running(pid):
            continue
        rows.append(
            {
                "service": name,
                "name": f"native pid {pid}",
                "state": "running",
                "status": f"Up (native, pid {pid})",
                "ports": [],
                "native": True,
            }
        )
    return rows


def _container_backend_available(backend_name: str | None, project_name: str) -> bool:
    """Report whether the runtime is installed and answers for this project."""
    try:
        require_container_backend(backend_name)
        select_project_container_backend(cli_backend=backend_name).list_project_containers(
            project_name
        )
    except (click.ClickException, ContainerRuntimeUnavailable):
        return False
    return True


def _list_services(rows: list[dict[str, object]]) -> None:
    show.table(
        ["Service", "Status", "Ports"],
        [[row["service"], *_how(row), _ports(row["ports"])] for row in rows],
    )
    if any(row["state"] != "running" for row in rows):
        show.what_next([("phlo services start", "start what is stopped")])


def _how(row: Mapping[str, object]) -> list[str]:
    """How a service is, with a symbol. The id of its process is for ``--verbose``."""
    status = str(row["status"] or row["state"])
    if not show.verbose() and status.startswith("Up (") and "health" not in status:
        status = "running in a container" if "container" in status else "running"
    symbol = "✓" if row["state"] == "running" and "unhealthy" not in status else "✗"
    return [f"{show.mark(symbol if status != 'Stopped' else '·')} {status.lower()}"]


def _ports(ports: object) -> str:
    """The ports of this computer that lead to the service."""
    if not isinstance(ports, list):
        return str(ports or "")
    published = {
        port["PublishedPort"] for port in ports if isinstance(port, dict) and port["PublishedPort"]
    }
    return ", ".join(str(port) for port in sorted(published))


def _report_native_only(
    native: list[dict[str, object]], output_json: bool, stopped: Sequence[str] = ()
) -> None:
    rows = list(native)
    for name in stopped:
        rows.append(
            {"service": name, "name": name, "state": "exited", "status": "Stopped", "ports": []}
        )
    if output_json:
        show.raw(json_envelope(data=rows, next_steps=[]))
        return
    if not rows:
        show.attention(
            "This project has no services",
            next=[("phlo services add observatory", "add the web app")],
        )
        return
    _list_services(rows)
