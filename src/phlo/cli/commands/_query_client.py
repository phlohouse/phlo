"""Run a query command where the query engine's credentials are.

A Docker stack keeps them in one of its services, so ``phlo query`` and
``phlo semantic query`` run again inside that service, or with what it gets when
it is a process here. A stack without services
has no such place and the command runs in the caller's process.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import click

from phlo.cli.launcher_link import terminal_exec_args
from phlo.cli.output import echo_forwarded_json

# A development service runs the workspace's phlo, which only its main process
# finds by itself; its entrypoint leaves the path to it in this file.
_WORKSPACE_PHLO = (
    'if [ "${PHLO_DEV_MODE:-}" = true ] && [ -r /tmp/phlo-dev-pythonpath ]; then '
    'PYTHONPATH="$(cat /tmp/phlo-dev-pythonpath)"; export PYTHONPATH; fi; exec "$@"'
)


def query_client_service(phlo_dir: Path) -> str | None:
    """Name the generated service that holds the query engine's client credentials.

    Services declare ``client_of: [query_engine]`` in their manifest; the first
    one the project renders runs the query, so no service name is hard-coded.
    """
    import yaml

    from phlo.plugins.discovery.services import ServiceDiscovery
    from phlo.yaml_reader import load_yaml

    try:
        compose = load_yaml((phlo_dir / "docker-compose.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    rendered = set((compose or {}).get("services") or {})
    clients = sorted(
        name
        for name, definition in ServiceDiscovery().discover().items()
        if "query_engine" in definition.client_of and name in rendered
    )
    return clients[0] if clients else None


def run_in_query_client(command: list[str], options: list[str]) -> int | None:
    """Run ``phlo COMMAND --local OPTIONS`` in the query engine's client service.

    Returns its exit status, or None when the project renders no such service
    and the caller should run in this process.
    """
    from phlo.cli.commands.as_process import command_as, runs_as_process
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.plugins.compose.secret_env import with_secret_env

    try:
        phlo_dir = ensure_phlo_dir()
    except (SystemExit, click.ClickException):
        return None
    service = query_client_service(phlo_dir)
    if not service:
        return None
    child = ["phlo", *command, "--local", *options]
    if runs_as_process(phlo_dir.parent, service):
        argv = command_as(service, child)
    else:
        argv = [
            *compose_base_cmd(phlo_dir=phlo_dir, project_name=get_project_name()),
            "exec",
            "-T",
            *([] if "--json" in options else terminal_exec_args()),
            *host_identity_exec_args(service),
            service,
            *with_secret_env(["/bin/sh", "-c", _WORKSPACE_PHLO, "phlo-query", *child]),
        ]
    try:
        if "--json" not in options:
            return subprocess.run(argv, check=False).returncode
        # Relay the child's result through this process, so its JSON document
        # is this command's result rather than bytes written past it.
        completed = subprocess.run(argv, check=False, capture_output=True, text=True)
    except FileNotFoundError:
        return None
    echo_forwarded_json(completed.stdout or "", completed.stderr or "")
    return completed.returncode
