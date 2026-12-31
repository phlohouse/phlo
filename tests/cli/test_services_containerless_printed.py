"""What `phlo services` says and does in a project that runs its services as processes."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import click
import pytest

from phlo.cli.commands import helper
from phlo.cli.commands.services import (
    container_tools,
    containerless,
    processes,
    tool_containers,
)
from phlo.cli.commands.services.change_plan import Need, ServiceChange, TakenPort
from phlo.cli.commands.services.remove import remove_cmd
from phlo.config import project as project_settings
from phlo.config import sharing
from phlo.hostjobs import names as host_names
from phlo.hostjobs import usage
from phlo.infrastructure import sign_in
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

Shown = Callable[..., str]


def process(name: str, *needs: str) -> ServiceDefinition:
    dev = {"command": ["serve"], "depends_on": list(needs)}
    return ServiceDefinition(name=name, description=f"The {name}", dev=dev)


KNOWN = [
    process("store"),
    process("screen", "store"),
    process("observatory", "store"),
    process("spare"),
]
SETTINGS = """\
name: shop  # mine
infrastructure: {container_backend: none}
services:
  enabled: [screen, observatory]
  screen: {enabled: true}
"""


@pytest.fixture
def lake(shown: Shown, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A project with two services, and what is asked of its processes."""
    state = SimpleNamespace(did=[], up=["screen", "store", "observatory"], gone={}, now=0.0)

    def discover(discovery: ServiceDiscovery, refresh: bool = False) -> dict[str, object]:
        discovery._services = {service.name: service for service in KNOWN}
        return discovery._services

    def note(what: str) -> Callable[..., None]:
        return lambda *given, **_more: state.did.append(f"{what} {' '.join(sorted(given[-1]))}")

    def sleep(seconds: float) -> None:
        state.now += seconds

    monkeypatch.setattr(ServiceDiscovery, "discover", discover)
    monkeypatch.setattr(processes, "running", lambda _root: state.up)
    monkeypatch.setattr(processes, "stop", lambda names, **_more: note("stop")(names) or [])
    monkeypatch.setattr(processes, "restart", lambda names: note("restart")(list(names)))
    monkeypatch.setattr(containerless, "forget_stopped", note("forget"))
    monkeypatch.setattr(containerless, "stopped_processes", lambda _root: state.gone)
    monkeypatch.setattr(helper, "start_with_services", note("helper"))
    monkeypatch.setattr(usage, "someone_looks", lambda _root: state.did.append("someone looks"))
    monkeypatch.setattr(containerless, "get_project_name", lambda: "shop")
    monkeypatch.setattr(containerless, "monotonic", lambda: state.now)
    monkeypatch.setattr(containerless, "sleep", sleep)
    monkeypatch.setattr(host_names, "are_on", lambda _root: False)
    (tmp_path / "phlo.yaml").write_text(SETTINGS)
    project_settings.clear_config_cache()
    return state


@pytest.fixture
def told(shown: Shown, lake: SimpleNamespace) -> Shown:
    """All that a command printed, what it did, and phlo.yaml if it changed."""

    def run(command: click.Command, *args: str) -> str:
        before = Path("phlo.yaml").read_text()
        text = shown(command, *args) + "".join(f"> {one}\n" for one in lake.did)
        lake.did.clear()
        after = Path("phlo.yaml").read_text()
        return text + (after if after != before else "")

    return run


def test_what_removing_would_change(told: Shown) -> None:
    assert (
        told(remove_cmd, "screen", "--check")
        == """\
[0]
What would change
  Stops     screen
  Changes   phlo.yaml

Nothing was changed: this only looked.
"""
    )
    assert (
        told(remove_cmd, "observatory", "--check", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.complete = true
data.no_containers = null
data.settings = [{"after": "name: shop  # mine\\ninfrastructure: {container_backend: none}\\nservices:\\n  enabled:\\n  - screen\\n  screen: {enabled: true}\\n", "before": "name: shop  # mine\\ninfrastructure: {container_backend: none}\\nservices:\\n  enabled: [screen, observatory]\\n  screen: {enabled: true}\\n", "path": "phlo.yaml"}]
data.stops = [{"description": "The observatory", "name": "observatory"}]
"""
    )


def test_remove(told: Shown) -> None:
    assert (
        told(remove_cmd, "screen")
        == """\
[2]
Removing screen
! This removes screen. Its data is kept.
! Error: Confirmation required
!
! Review what it will change, then pass --yes to approve it.
"""
    )
    assert (
        told(remove_cmd, "screen", "--yes")
        == """\
[0]
Removing screen
✓ Removed screen

  Data   kept

  phlo services add screen   put it back
> stop screen
> forget screen
name: shop  # mine
infrastructure: {container_backend: none}
services:
  enabled:
  - observatory
"""
    )
    assert (
        told(remove_cmd, "observatory", "--yes", "--keep-running", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.message = "Removed observatory and store"
data.removed = ["store", "observatory"]
> forget observatory store
name: shop  # mine
infrastructure: {container_backend: none}
"""
    )


def test_remove_what_cannot_go(told: Shown) -> None:
    Path("phlo.yaml").write_text(SETTINGS.replace("[screen,", "[store, screen,"))
    assert (
        told(remove_cmd, "store", "--yes")
        == """\
[1]
Removing store
! Error: Another enabled service needs store; remove that one first.
"""
    )
    assert (
        told(remove_cmd, "spare", "--yes")
        == """\
[1]
Removing spare
! Error: spare is not enabled in phlo.yaml
!
! Enabled: observatory, screen, store
!
! Run: phlo services status
"""
    )
    Path("phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    assert (
        told(remove_cmd, "spare", "--yes")
        == """\
[1]
Removing spare
! Error: spare is not enabled in phlo.yaml
!
! Enabled: none
!
! Run: phlo services status
"""
    )


def test_remove_a_tool_in_a_container(
    told: Shown, lake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tool_containers, "names", lambda _root: ["screen"])
    monkeypatch.setattr(container_tools, "why_no_containers", lambda: "Docker is not running.")
    assert (
        told(remove_cmd, "screen", "--yes", "--keep-running")
        == """\
[2]
Removing screen
! Usage: remove [OPTIONS] SERVICE_NAME
! Try 'remove --help' for help.
!
! Error: --keep-running is for processes, and screen is in a container.
"""
    )
    assert (
        told(remove_cmd, "screen", "--yes")
        == """\
[1]
Removing screen
! Error: screen runs in a container, so removing it needs Docker or Podman
!
! Docker is not running.
!
! Run: phlo doctor
"""
    )
    assert told(remove_cmd, "observatory", "--yes").startswith("[0]\n")


@pytest.fixture
def started(lake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """What a start does, without the processes themselves."""

    def start(services: list[ServiceDefinition], *_more: object, **options: object) -> None:
        names = " ".join(service.name for service in services)
        lake.did.append(f"start {names} within {options['ready_timeout']}")
        if lake.fails:
            raise click.ClickException("store stopped again.")

    lake.fails = False
    lake.ready = True
    lake.running = []
    monkeypatch.setattr(containerless, "_start_native_processes", start)
    monkeypatch.setattr(containerless, "_is_set_up", lambda *_args: lake.ready)
    monkeypatch.setattr(containerless, "set_up", lambda: lake.did.append("set up"))
    monkeypatch.setattr(containerless, "write_defaults", lambda _root: lake.did.append("defaults"))
    monkeypatch.setattr(containerless, "_preflight_required_env_vars", lambda **_given: None)
    monkeypatch.setattr(containerless, "_load_native_state", lambda _root: {})
    monkeypatch.setattr(containerless, "_running", lambda _state: lake.running)
    monkeypatch.setattr(
        containerless,
        "_show_observatory",
        lambda _root, seconds: lake.did.append(f"show within {seconds:g}s"),
    )
    monkeypatch.setattr(
        containerless,
        "_watch_native_services",
        lambda services, *_more, **_options: lake.did.append(f"watch {len(services)}"),
    )
    return lake


@click.command("start")
@click.argument("names", nargs=-1)
@click.option("--follow", is_flag=True)
@click.option("--timeout", type=float)
def start_cmd(names: tuple[str, ...], follow: bool, timeout: float | None) -> None:
    containerless.start(names, detach=not follow, timeout=timeout)


def test_start(told: Shown, started: SimpleNamespace) -> None:
    assert (
        told(start_cmd)
        == """\
[0]
> defaults
> start store observatory screen within None
> helper observatory screen store
> someone looks
> show within 120s
"""
    )
    started.gone = {"spare": 1, "store": 1}
    assert (
        told(start_cmd, "--follow", "--timeout", "9")
        == """\
[0]
> defaults
> forget spare
> start store observatory screen within 9.0
> helper observatory screen store
> someone looks
> show within 9s
> watch 3
"""
    )


def test_start_some(told: Shown, started: SimpleNamespace) -> None:
    started.running, started.gone = ["store", "screen"], {"spare": 1}
    assert (
        told(start_cmd, "screen")
        == """\
[0]
> defaults
> start screen within None
> helper screen
> someone looks
"""
    )
    started.running, started.ready = [], False
    assert (
        told(start_cmd, "screen")
        == """\
[0]
> set up
> start store screen within None
> helper screen store
> someone looks
"""
    )


def test_start_that_fails(told: Shown, started: SimpleNamespace) -> None:
    started.fails = True
    assert (
        told(start_cmd)
        == """\
[1]
! Error: store stopped again.
> defaults
> start store observatory screen within None
> helper observatory screen store
"""
    )


def test_start_nothing(told: Shown, started: SimpleNamespace) -> None:
    Path("phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    assert told(start_cmd) == "[0]\n"
    assert containerless.has_services(Path.cwd()) is False


def test_which_services_are_stopped(lake: SimpleNamespace) -> None:
    assert containerless.has_services(Path.cwd()) is True
    assert containerless.stopped() == []
    lake.up = ["screen"]
    assert sorted(containerless.stopped()) == ["observatory", "store"]
    assert containerless.stopped(["store", "screen", "spare"]) == ["store"]


@click.command("show")
def show_cmd() -> None:
    containerless._show_observatory(Path.cwd(), 7)


def test_where_observatory_is(
    told: Shown, lake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared = SimpleNamespace(url="https://shop.example")
    found: list[dict[str, str]] = [{}, {}, {"observatory": "http://shop.localhost"}]
    monkeypatch.setattr(sharing, "shared", lambda _root: shared)
    monkeypatch.setattr(sign_in, "api_port", lambda _root: 4000)
    monkeypatch.setattr(sign_in, "observatory_port", lambda _root: 3000)
    monkeypatch.setattr(project_settings, "get_default_environment", lambda _root: "sandbox")
    monkeypatch.setattr(
        containerless,
        "wait_for_dashboard",
        lambda _folder, *given, **more: lake.did.append(f"{given} {more}"),
    )
    assert (
        told(show_cmd)
        == """\
[0]
  Open   https://shop.example
  Access   the people you share it with
"""
    )
    monkeypatch.setattr(sharing, "shared", lambda _root: None)
    assert (
        told(show_cmd)
        == """\
[0]
  Open   http://127.0.0.1:3000

  phlo pipeline create   load your first table
"""
    )
    monkeypatch.setattr(host_names, "are_on", lambda _root: True)
    monkeypatch.setattr(host_names, "addresses", lambda _root: found.pop(0) if found else {})
    with Path("phlo.yaml").open("a") as file:
        file.write("authentication: {provider: static, static: {enabled: true, dev_mode: true}}\n")
    project_settings.clear_config_cache()
    assert (
        told(show_cmd)
        == """\
[0]
  By name   http://shop.localhost

  phlo pipeline create   load your first table
> ('sandbox', 'http://127.0.0.1:4000', 'http://127.0.0.1:3000') {'timeout': 7}
"""
    )
    assert lake.now == 0.5
    assert (
        told(show_cmd)
        == """\
[0]

  phlo pipeline create   load your first table
> ('sandbox', 'http://127.0.0.1:4000', 'http://127.0.0.1:3000') {'timeout': 7}
"""
    )
    assert lake.now == 15.5


@click.command("logs")
@click.argument("names", nargs=-1)
@click.option("--follow", is_flag=True)
def logs_cmd(names: tuple[str, ...], follow: bool) -> None:
    containerless.logs(list(names), follow=follow, tail=20)


def test_logs(told: Shown, lake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(command: list[str], **_options: object) -> SimpleNamespace:
        lake.did.append(" ".join(command).replace(str(Path.cwd()), "PROJECT"))
        return SimpleNamespace(wait=lambda: lake.did.append("wait"))

    monkeypatch.setattr(containerless, "subprocess", SimpleNamespace(run=run, Popen=run))
    monkeypatch.setattr(tool_containers, "names", lambda _root: [])
    assert (
        told(logs_cmd)
        == """\
[0]
No service has run here yet.
"""
    )
    assert (
        told(logs_cmd, "store")
        == """\
[1]
! Error: no log for store
!
! Services with logs: none
!
! Run: phlo services status
"""
    )
    folder = Path(".phlo/native-logs")
    folder.mkdir(parents=True)
    for name in ("store", "screen"):
        (folder / f"{name}.log").touch()
    assert (
        told(logs_cmd)
        == """\
[0]
> tail -n 20 PROJECT/.phlo/native-logs/screen.log PROJECT/.phlo/native-logs/store.log
"""
    )
    assert (
        told(logs_cmd, "store", "--follow")
        == """\
[0]
> tail -n 20 -F PROJECT/.phlo/native-logs/store.log
> wait
"""
    )
    monkeypatch.setattr(tool_containers, "names", lambda _root: ["charts", "db"])
    monkeypatch.setattr(
        tool_containers, "rendered", lambda _root: {"charts": {"profiles": ["watch"]}, "db": {}}
    )
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.compose_base_cmd",
        lambda *, profiles, **_more: ["compose", *profiles],
    )
    assert (
        told(logs_cmd)
        == """\
[0]
> tail -n 20 PROJECT/.phlo/native-logs/screen.log PROJECT/.phlo/native-logs/store.log
> compose watch logs --tail 20 charts db
"""
    )
    assert (
        told(logs_cmd, "charts", "--follow")
        == """\
[0]
> compose watch logs --tail 20 --follow charts
> wait
"""
    )
    assert (
        told(logs_cmd, "store", "nobody")
        == """\
[1]
! Error: no log for nobody
!
! Services with logs: screen, store, charts, db
!
! Run: phlo services status
"""
    )


def test_a_change_that_cannot_be_made(
    lake: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    containerless._refuse_impossible(ServiceChange(needs=[Need("a", "B", "c")]))
    with pytest.raises(click.ClickException, match="store needs port 5432, which another"):
        containerless._refuse_impossible(ServiceChange(taken_ports=[TakenPort("store", 5432)]))
    with pytest.raises(click.ClickException, match="Specify a service name"):
        containerless.add([])
    with pytest.raises(click.ClickException, match="Specify a service name"):
        containerless.check_add([])
