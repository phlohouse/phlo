"""Where a project's assets run: this machine, or the ``dbos-worker`` service of its stack.

A project whose catalogue and query engine are services enables ``dbos-worker``
in phlo.yaml. Its assets then run in that container, which reaches the services,
their credentials and the run database. ``phlo run`` and ``phlo status``
on the host run the same command in there (:func:`run_in_worker`).
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from typing import Any

import click
from phlo.cli import show

from phlo_dbos.settings import get_process_settings

WORKER_SERVICE = "dbos-worker"
# Set in the worker's container (service.yaml), where commands run what they are asked to.
IN_WORKER_ENV = "PHLO_DBOS_IN_WORKER"
LAUNCHED_BY_ENV = "PHLO_DBOS_LAUNCHED_BY"
# The container's entrypoint creates it once the project's packages are installed.
READY_FILE = "/tmp/phlo-dbos-ready"
READY_WITHIN_SECONDS = 600


def worker_service() -> str | None:
    """The stack's service that runs this project's assets; None when they run on this machine."""
    from phlo.cli.commands.services.common import load_enabled_service_names
    from phlo.config.env import resolve_project_root
    from phlo.config.project import runs_without_containers

    root = resolve_project_root(None)
    if runs_without_containers(root):  # Its worker is a process on this machine too.
        return None
    enabled = load_enabled_service_names(root)
    return WORKER_SERVICE if WORKER_SERVICE in enabled else None


def handed_to_worker() -> bool:
    """Whether a command given here must run in the worker's container instead."""
    return not get_process_settings().phlo_dbos_in_worker and worker_service() is not None


def _arguments(ctx: click.Context) -> list[str]:
    """What the person typed, as arguments for the same command elsewhere."""
    options: list[str] = []
    positional: list[str] = []
    for param in ctx.command.params:
        value = ctx.params.get(param.name or "")
        if value in (None, False, ()):
            continue
        if isinstance(param, click.Argument):
            positional.append(str(value))
        elif value is True:
            options.append(param.opts[-1])
        else:
            for item in value if isinstance(value, tuple) else (value,):
                options.append(f"{param.opts[-1]}={item}")
    return [*options, *(["--", *positional] if positional else [])]


def _is_process() -> bool:
    """Whether the stack's worker is a process on this machine, as with ``--native``."""
    from phlo.cli.commands.as_process import runs_as_process
    from phlo.config.env import resolve_project_root

    return runs_as_process(resolve_project_root(None), WORKER_SERVICE)


def _exec_command(arguments: list[str], launched_by: str | None) -> list[str]:
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd, host_identity_exec_args
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.cli.launcher_link import LAUNCHER_LINK_ENV, terminal_exec_args
    from phlo.plugins.compose.secret_env import with_secret_env

    return [
        *compose_base_cmd(phlo_dir=ensure_phlo_dir(), project_name=get_project_name()),
        "exec",
        # No terminal, but standard input stays attached: closing it is how
        # Ctrl-C here cancels the launch in there (exec forwards no signal).
        "-T",
        "-e",
        f"{LAUNCHER_LINK_ENV}=1",
        *([] if "--json" in arguments else terminal_exec_args()),
        *(["-e", f"{LAUNCHED_BY_ENV}={launched_by}"] if launched_by else []),
        *host_identity_exec_args(WORKER_SERVICE),
        WORKER_SERVICE,
        *with_secret_env(["phlo", *arguments]),
    ]


def run_in_worker(ctx: click.Context, *, launched_by: str | None = None) -> None:
    """Run this command in the worker, as if it had been typed there."""
    from phlo.cli.commands.as_process import command_as
    from phlo.cli.launcher_link import LAUNCHER_LINK_ENV, run_linked
    from phlo.cli.output import echo_forwarded_json, service_unavailable_error

    arguments = [ctx.command.name or "", *_arguments(ctx)]
    process = _is_process()
    options: dict[str, Any] = {}
    if process:
        command = command_as(WORKER_SERVICE, ["phlo", *arguments])
        options["env"] = {
            **os.environ,
            LAUNCHER_LINK_ENV: "1",
            **({LAUNCHED_BY_ENV: launched_by} if launched_by else {}),
        }
    else:
        command = _exec_command(arguments, launched_by)
    as_json = bool(ctx.params.get("output_json"))
    with tempfile.TemporaryFile(mode="w+") as stderr:
        try:
            if not process:
                _require_ready()
            if as_json:
                # The JSON contract reads this command's output, not the child's
                # file descriptor, so the child's result is echoed through it.
                result = run_linked(
                    command, stdout=subprocess.PIPE, stderr=stderr, text=True, **options
                )
            else:
                result = run_linked(command, **options)
        except FileNotFoundError:
            raise service_unavailable_error(WORKER_SERVICE) from None
        stderr.seek(0)
        errors = stderr.read()
    if as_json:
        echo_forwarded_json(result.stdout or "", errors)
    if result.returncode:
        raise click.exceptions.Exit(result.returncode)


def _require_ready() -> None:
    """Wait for the worker's container to have the project installed; refuse when it is not up.

    A container that just started installs the project's packages first, and a
    command run before that fails on whichever package is still missing.
    """
    from phlo.cli.commands.services.utils import ensure_phlo_dir
    from phlo.cli.infrastructure.compose import compose_base_cmd
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.cli.output import service_unavailable_error

    base = compose_base_cmd(phlo_dir=ensure_phlo_dir(), project_name=get_project_name())
    deadline = time.monotonic() + READY_WITHIN_SECONDS
    waiting = False
    while True:
        running = _ask([*base, "ps", "--status", "running", "--services"])
        if WORKER_SERVICE not in running.stdout.split() or time.monotonic() > deadline:
            raise service_unavailable_error(WORKER_SERVICE)
        if _ask([*base, "exec", "-T", WORKER_SERVICE, "test", "-f", READY_FILE]).returncode == 0:
            return
        if not waiting:
            show.note("Waiting for dbos-worker to install the project...", err=True)
            waiting = True
        time.sleep(1)


def _ask(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
    )
