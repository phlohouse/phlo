"""``phlo monitor``: a live terminal view of the lakehouse.

Services come from the container runtime, assets and pipelines from
phlo-api, runs from the project's run journal. A source that cannot answer
is named on screen with what to do; the others keep working.

The screen is the ``phlo-monitor`` program, shipped in the phlo-monitor
package. It starts this command again with ``--feed``, which reads the
sources and writes them to it as JSON lines (see ``phlo.monitor.feed``).

Contributed to the phlo CLI by ``phlo_monitor.cli_plugin``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import click
from phlo.cli.contract import refuses_json
from phlo.cli.output import user_error

from phlo_monitor.screen import ScreenMissing, binary_path

if TYPE_CHECKING:
    from pathlib import Path

_OUTPUT_LINES = 300


@refuses_json("it is a live screen")
@click.command("monitor")
@click.option("--env", "env", default=None, help="Environment to read assets and pipelines from.")
@click.option(
    "--api-url",
    default=None,
    help="phlo-api to read, when it is not the one this project's stack publishes.",
)
@click.option(
    "--backend",
    "backend_name",
    type=click.Choice(["docker", "podman", "auto"]),
    default=None,
    help="Container backend for this command.",
)
@click.option("--feed", is_flag=True, hidden=True, help="Write the screen's feed (internal).")
def monitor_cmd(env: str | None, api_url: str | None, backend_name: str | None, feed: bool) -> None:
    """Watch the lakehouse live: services, assets, jobs and runs.

    Opens on an overview: runs in progress, what needs attention (failed
    runs, stale assets, services that are down), service health and recent
    runs. Tabs 2 to 5 list every run, asset, pipeline and service.
    Keys: enter opens, r runs again, c cancels, p pauses a schedule,
    1-5 switch tabs, ? lists every key.

    \b
    Examples:
        phlo monitor
        phlo monitor --env prod
    """
    from phlo.runs import journal

    root = journal.journal_root()
    if root is None:
        raise user_error(
            "this directory is not a phlo project",
            details=["Run the command from the project folder (the one holding .phlo)."],
        )
    if feed:
        _feed(root, env=env, api_url=api_url, backend_name=backend_name)
        return
    if not sys.stdout.isatty() or not sys.stdin.isatty():
        raise user_error(
            "phlo monitor needs an interactive terminal",
            details=["For scripts use `phlo services status --json` or `phlo logs --runs --json`."],
        )
    binary = _screen_binary()
    command = [sys.executable, "-m", "phlo", "monitor", "--feed"]
    for flag, value in (("--env", env), ("--api-url", api_url), ("--backend", backend_name)):
        if value:
            command += [flag, value]
    # The screen runs in this terminal and starts the feed itself; a quit or
    # Ctrl-C there ends both.
    raise SystemExit(subprocess.run([str(binary), "--", *command], check=False).returncode)


def _screen_binary() -> Path:
    """The program that draws the screen, for this machine."""
    try:
        return binary_path()
    except ScreenMissing as exc:
        raise user_error("phlo monitor cannot start", details=[str(exc)]) from exc


def _feed(root: Path, *, env: str | None, api_url: str | None, backend_name: str | None) -> None:
    from phlo.config.env import resolve_project_root
    from phlo.config.project import runs_without_containers
    from phlo.monitor.feed import MonitorSources, main
    from phlo.monitor.runs import RunsSource

    project_root = resolve_project_root(None)
    sources = MonitorSources(
        project=project_root.name, services=None, runs=RunsSource(root), api=None, env=env
    )
    if runs_without_containers(project_root):
        _attach_processes(sources, project_root)
    else:
        _attach_services(sources, backend_name)
    sources.env = _attach_api(
        sources, project_root, env=env, api_url=api_url, backend_name=backend_name
    )
    try:
        main(sources)
    finally:
        if sources.api is not None:
            sources.api.close()
        if sources.services is not None:
            sources.services.close()


def _attach_processes(sources, project_root: Path) -> None:
    """Read the services of a stack without containers."""
    from phlo.infrastructure.utils import get_project_name
    from phlo.monitor.processes import ProcessRuntime
    from phlo.monitor.services import ServiceMonitor

    runtime = ProcessRuntime(project_root)
    sources.project = get_project_name()
    sources.services = ServiceMonitor(runtime, sources.project, capacity=_capacity(runtime))
    sources.restart = _restart
    sources.service_output = lambda service: runtime.last_output(service, _OUTPUT_LINES)


def _restart(service: str, *options: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "phlo", "services", "restart", "--service", service]
    return subprocess.run([*command, *options], capture_output=True, text=True, check=False)


def _attach_services(sources, backend_name: str | None) -> None:
    from phlo.infrastructure.container_activity import ContainerActivity
    from phlo.infrastructure.container_backend import select_project_container_backend
    from phlo.infrastructure.utils import get_project_name
    from phlo.monitor.services import ServiceMonitor

    try:
        backend = select_project_container_backend(cli_backend=backend_name)
        project_name = get_project_name()
    except Exception as exc:  # noqa: BLE001  # reason: the other tabs work without a runtime
        sources.services_note = f"No container runtime, so services are not shown: {exc}"
        return
    if not isinstance(backend, ContainerActivity):
        sources.services_note = f"The {backend.name} backend cannot report container state."
        return
    sources.project = project_name
    sources.services = ServiceMonitor(
        backend,
        project_name,
        available=backend.check_available,
        capacity=_capacity(backend),
        usage_stream=_usage_stream(backend),
    )
    options = ["--backend", backend_name] if backend_name else []
    sources.restart = lambda service: _restart(service, *options)

    def output(container: str) -> list[str]:
        now = datetime.now(UTC)
        lines = backend.container_output(
            container, since=now - timedelta(hours=24), until=now, limit=_OUTPUT_LINES
        )
        return [f"{line.at[11:19]}  {line.text}" for line in lines]

    sources.service_output = output


def _usage_stream(backend):
    """The runtime's kept-running stats, when it can keep them running."""
    from phlo.infrastructure.container_usage import ContainerUsageStream, UsageStream

    if not isinstance(backend, ContainerUsageStream):
        return None
    return UsageStream(backend.usage_stream_command())


def _capacity(backend):
    from phlo.infrastructure.container_usage import ContainerUsage

    return backend.runtime_capacity if isinstance(backend, ContainerUsage) else None


def _attach_api(
    sources, project_root: Path, *, env: str | None, api_url: str | None, backend_name: str | None
) -> str | None:
    from phlo.monitor.lakehouse import ApiError, LakehouseApi, auth_headers, resolve_target

    def compose_services() -> dict:
        from phlo.cli.infrastructure.command import run_command
        from phlo.cli.infrastructure.compose import compose_base_cmd
        from phlo.infrastructure.utils import get_project_name

        command = compose_base_cmd(
            phlo_dir=project_root / ".phlo",
            project_name=get_project_name(),
            backend_name=backend_name,
            profiles=("*",),
        )
        result = run_command([*command, "config", "--format", "json"], check=False)
        if result.returncode:
            raise ValueError(
                (result.stderr or "").strip().splitlines()[-1:] or "compose config failed"
            )
        return json.loads(result.stdout).get("services") or {}

    try:
        target = resolve_target(
            project_root, api_url=api_url, env=env, compose_services=compose_services
        )
    except ApiError as exc:
        sources.api_note = str(exc)
        return env
    sources.api = LakehouseApi(target, headers=auth_headers(target.url, project_root))
    return target.env
