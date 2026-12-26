"""Wait until Dagster's container can run commands, and say so while it cannot.

A container whose setup fails starts over again and again. Waiting for it helps nobody,
so the wait ends there, with what the container wrote last.
"""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from time import monotonic as _monotonic
from time import sleep as _sleep

import click
from phlo.cli.infrastructure.container_backend import (
    ContainerBackend,
    select_project_container_backend,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import user_error
from phlo.infrastructure.container_activity import ContainerActivity, ContainerDetail

# A quick start says nothing; one that takes longer says what the command waits for.
_QUIET_SECONDS = 5.0
# A setup can fail once or twice, when a service that it needs is not up yet.
_RESTARTS_TOO_MANY = 3
_LINES_SHOWN = 5
_READY = "test -f /tmp/phlo-dagster-ready || python -c 'import phlo_dagster.framework.definitions'"


def wait_for_dagster_runtime(
    container_name: str,
    timeout_seconds: float = 600.0,
    backend: ContainerBackend | None = None,
) -> None:
    """Wait until the Dagster container has finished entrypoint setup.

    Raises a user error when it does not in time, or when it cannot any more.
    """
    selected_backend = backend or select_project_container_backend()
    started = _monotonic()
    told = False
    while _monotonic() - started < timeout_seconds:
        ready = subprocess.run(
            selected_backend.container_exec_cmd(
                container_name=container_name, command=["sh", "-lc", _READY]
            ),
            check=False,
            capture_output=True,
            text=True,
        )
        if ready.returncode == 0:
            return
        _refuse_when_down(selected_backend, container_name)
        if not told and _monotonic() - started >= _QUIET_SECONDS:
            told = True
            click.echo("Waiting for Dagster to finish starting...", err=True)
        _sleep(1)

    raise user_error(
        f"Dagster did not finish starting in {timeout_seconds:.0f} seconds.",
        run="phlo services logs --tail 120 dagster",
        reason_code="services_not_ready",
    )


def _refuse_when_down(backend: ContainerBackend, container_name: str) -> None:
    """Raise when the container stopped, or stops each time that it starts."""
    if not isinstance(backend, ContainerActivity):
        return
    detail = next(
        (
            found
            for found in backend.project_container_details(get_project_name())
            if found.name == container_name
        ),
        None,
    )
    if detail is None:
        return
    if detail.status == "restarting" and detail.restart_count >= _RESTARTS_TOO_MANY:
        why = f"Dagster keeps stopping while it starts ({detail.restart_count} times so far)."
    elif detail.status in {"exited", "dead"}:
        why = "Dagster stopped while it was starting."
    else:
        return
    raise user_error(
        why,
        details=_last_lines(backend, detail),
        run=f"phlo services logs --tail 120 {detail.service}",
        reason_code="services_not_ready",
    )


def _last_lines(backend: ContainerActivity, detail: ContainerDetail) -> list[str]:
    """The last lines that the container wrote, which mostly say why it stopped."""
    now = datetime.now(UTC)
    lines = backend.container_output(
        detail.name, since=now - timedelta(hours=1), until=now, limit=_LINES_SHOWN
    )
    return ["Its last lines:", *(f"  {line.text}" for line in lines)] if lines else []
