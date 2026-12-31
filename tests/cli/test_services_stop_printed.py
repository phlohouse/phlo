"""What `phlo services stop`, `restart`, `reset` and `logs` ask of Compose, and all they print."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.cli import show
from phlo.cli.commands.services import common, containerless, logs, processes, reset, restart, stop
from phlo.cli.commands.services.logs import logs_cmd
from phlo.cli.commands.services.reset import reset_cmd
from phlo.cli.commands.services.restart import restart_cmd
from phlo.cli.commands.services.stop import stop_cmd
from phlo.runs import journal, live, now, render

Shown = Callable[..., str]

COMPOSE = """\
services:
  db: {volumes: [db-data:/data]}
  db-setup: {volumes: [db-data:/data]}
  web: {}
  grafana: {profiles: [observability]}
volumes: {db-data: {}}
"""


class Discovery:
    """Two profiles, one of which has no service."""

    def get_available_profiles(self) -> set[str]:
        return {"observability", "empty"}

    def discover(self) -> dict[str, Any]:
        return {}


@pytest.fixture
def stack(shown: Shown, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A stack that is set up, and what is asked of Compose, the helper and the processes."""
    folder = tmp_path / ".phlo"
    folder.mkdir()
    (folder / "docker-compose.yml").write_text(COMPOSE)
    state = SimpleNamespace(
        asked=[],
        codes=[],
        stderr="",
        events=[],
        helper=[],
        processes=[],
        remaining=[],
        waited=[],
        running=[],
        own=[],
    )

    def base(*, profiles: Any = (), backend_name: str | None = None, **_options: Any) -> list[str]:
        flags = [part for name in profiles for part in ("--profile", name)]
        return [backend_name or "docker", *flags]

    def run(cmd: list[str], **_options: Any) -> SimpleNamespace:
        state.asked.append(" ".join(cmd))
        code = state.codes.pop(0) if state.codes else 0
        return SimpleNamespace(returncode=code, stderr=state.stderr, stdout="")

    def event(name: str, services: list[str], **more: Any) -> None:
        state.events.append((name, services, more.get("status"), more["metadata"]))

    def of_profiles(names: tuple[str, ...]) -> list[str]:
        return ["grafana"] if "observability" in names else []

    for module in (stop, restart, reset, logs):
        monkeypatch.setattr(module, "require_container_backend", lambda _backend: None)
        monkeypatch.setattr(module, "ensure_compose_project", lambda: folder)
        monkeypatch.setattr(module, "compose_base_cmd", base)
        monkeypatch.setattr(module, "run_compose", run)
        monkeypatch.setattr(module, "get_project_name", lambda: "shop")
    for module in (stop, restart):
        monkeypatch.setattr(module, "get_profile_service_names", of_profiles)
    for module in (stop, common):
        monkeypatch.setattr(module, "ServiceDiscovery", Discovery)
    monkeypatch.setattr(stop, "_emit_service_lifecycle_events", event)
    monkeypatch.setattr(stop, "_remaining_project_containers", lambda *_args: state.remaining)
    monkeypatch.setattr(stop, "stop_with_services", lambda root: state.helper.append("stop"))
    monkeypatch.setattr(
        restart, "start_with_services", lambda _root, names: state.helper.append(names)
    )
    monkeypatch.setattr(restart, "select_project_container_backend", lambda **_options: None)
    monkeypatch.setattr(
        restart,
        "_wait_for_services_ready",
        lambda *, service_names, **_options: state.waited.append(service_names),
    )
    monkeypatch.setattr(processes, "running", lambda _root: state.running)
    monkeypatch.setattr(processes, "own", lambda _root: state.own)
    monkeypatch.setattr(
        processes, "restart", lambda names: state.processes.append(("restart", names))
    )
    monkeypatch.setattr(
        processes, "stop", lambda names, asked: state.processes.append(("stop", names))
    )
    return state


def test_stop(shown: Shown, stack: SimpleNamespace) -> None:
    assert (
        shown(stop_cmd)
        == """\
[0]
Stopping the project's services
✓ The project's services stopped

  phlo services start   start them again
"""
    )
    assert stack.asked == [
        "docker --profile empty --profile observability down --remove-orphans",
    ]
    everything = ["db", "db-setup", "grafana", "web"]
    assert [(name, sorted(names), how, more) for name, names, how, more in stack.events] == [
        ("pre_stop", everything, None, {"native": False}),
        ("post_stop", everything, "success", {"native": False}),
    ]
    assert (stack.helper, stack.processes) == (["stop"], [("stop", [])])


def test_stop_some(shown: Shown, stack: SimpleNamespace) -> None:
    stack.remaining = ["shop-db-1"]
    assert (
        shown(stop_cmd, "--service", "web,db", "--backend", "podman")
        == """\
[0]
Stopping web and db
✓ web and db stopped

  phlo services start   start them again
"""
    )
    assert (
        shown(stop_cmd, "--profile", "observability")
        == """\
[0]
Stopping observability
✓ Grafana stopped

  phlo services start   start them again
"""
    )
    assert (
        shown(stop_cmd, "web", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.message = "web stopped"
data.project = "shop"
data.stopped = ["web"]
data.volumes_deleted = false
"""
    )
    assert stack.asked == [
        "podman stop web db",
        "docker --profile observability stop grafana",
        "docker stop web",
    ]
    assert stack.helper == []


@pytest.mark.parametrize("more", [(), ("--volumes", "--yes")])
def test_stop_of_a_profile_that_is_not_there_stops_nothing(
    shown: Shown, stack: SimpleNamespace, more: tuple[str, ...]
) -> None:
    """Without a service to name, Compose would take the whole project down."""
    assert shown(stop_cmd, "--profile", "observabilty", *more) == (
        """\
[1]
Stopping observabilty
! Error: Invalid profile: observabilty. Valid profile options: empty, observability
"""
    )
    assert "Error: profile(s) resolve to no services: empty\n" in shown(
        stop_cmd, "--profile", "empty", *more
    )
    assert (stack.asked, stack.processes) == ([], [])


def test_stop_and_delete(shown: Shown, stack: SimpleNamespace) -> None:
    assert (
        shown(stop_cmd, "--volumes")
        == """\
[2]
Stopping the project's services
! This stops every service and deletes all of the project's data volumes, including the default services' data. This cannot be undone.
! Error: Confirmation required
!
! Review what it will change, then pass --yes to approve it.
"""
    )
    assert stack.asked == []
    assert (
        shown(stop_cmd, "--volumes", "--yes")
        == """\
[0]
Stopping the project's services
✓ The project's services stopped

  Data   deleted with the volumes

  phlo services start   start them again
"""
    )
    assert "\n  Data   deleted with the volumes\n" in shown(
        stop_cmd, "-v", "--yes", "--profile", "observability"
    )
    assert stack.asked == [
        "docker --profile empty --profile observability down --remove-orphans -v",
        "docker --profile observability down --remove-orphans -v",
    ]
    assert "phlo services reset --service web,db" in shown(stop_cmd, "-v", "web", "db")
    assert len(stack.asked) == 2


def test_stop_that_fails(shown: Shown, stack: SimpleNamespace) -> None:
    stack.codes = [17]
    assert (
        shown(stop_cmd, "web")
        == """\
[1]
Stopping web
  ✗ Stop the services
!
! Error: docker could not stop the services (exit code 17)
! Add --verbose to see its command and all that it prints.
"""
    )
    assert stack.events[-1] == (
        "post_stop",
        ["web"],
        "failure",
        {"native": False, "returncode": 17},
    )
    stack.remaining = ["shop-db-1", "shop-web-1"]
    assert (
        shown(stop_cmd)
        == """\
[1]
Stopping the project's services
  ✗ Stop the services
!
! Error: container compose completed but containers still running: shop-db-1, shop-web-1
"""
    )
    assert stack.helper == []


def test_stop_the_processes_alone(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    ended = []
    monkeypatch.setattr(
        stop, "_stop_native_services", lambda _root, names, _id: ended.append(names)
    )
    assert (
        shown(stop_cmd, "--native")
        == """\
[0]
Stopping the project's services
✓ The services that ran as processes stopped

  phlo services start   start them again
"""
    )
    assert "data.native = true" in shown(stop_cmd, "--native", "--json")
    assert stack.asked == []
    shown(stop_cmd, "--native", "web")
    assert stack.asked == ["docker stop web"]
    assert ended == [(), (), ("web",)]


def test_stop_without_containers(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = [["web", "api"], [], ["web"]]
    monkeypatch.setattr(stop, "runs_without_containers", lambda _root: True)
    monkeypatch.setattr(containerless, "stop", lambda _names, asked: answers.pop(0))
    assert (
        shown(stop_cmd)
        == """\
[0]
Stopping the project's services
✓ web and api stopped

  phlo services start   start them again
"""
    )
    assert (
        shown(stop_cmd)
        == """\
[0]
Stopping the project's services
✓ No services were running
"""
    )
    assert stack.helper == ["stop", "stop"]
    assert (
        shown(stop_cmd, "web", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.message = "web stopped"
data.project = "shop"
data.stopped = ["web"]
"""
    )
    assert len(stack.helper) == 2


def test_restart(shown: Shown, stack: SimpleNamespace) -> None:
    assert (
        shown(restart_cmd)
        == """\
[0]
Restarting the project's services
✓ The project's services restarted

  phlo services status   see how each one is
"""
    )
    assert stack.asked == ["docker down", "docker up -d"]
    assert stack.waited == stack.helper == [["db", "db-setup", "web"]]
    assert stack.processes == [("restart", [])]


def test_restart_some(shown: Shown, stack: SimpleNamespace) -> None:
    assert (
        shown(restart_cmd, "web", "--build", "--backend", "podman")
        == """\
[0]
Restarting web
✓ web restarted

  phlo services status   see how each one is
"""
    )
    assert (
        shown(restart_cmd, "--profile", "observability")
        == """\
[0]
Restarting the project's services
✓ Grafana restarted

  phlo services status   see how each one is
"""
    )
    assert (
        shown(restart_cmd, "db", "--json")
        == """\
[0]
reason_code = null
status = "success"
data.message = "db restarted"
data.project = "shop"
data.restarted = ["db"]
"""
    )
    assert stack.asked == [
        "podman stop web",
        "podman up -d --build web",
        "docker --profile observability stop grafana",
        "docker --profile observability up -d grafana",
        "docker stop db",
        "docker up -d db",
    ]
    assert (stack.waited, stack.helper) == ([["web"], ["grafana"], ["db"]], [])


def test_restart_that_fails(shown: Shown, stack: SimpleNamespace) -> None:
    stack.codes = [3, 4]
    assert (
        shown(restart_cmd, "web")
        == """\
[1]
Restarting web
  ✗ Start the services
! ! Stopping the services failed with code 3.
!
! Error: docker could not start the services again (exit code 4)
! Add --verbose to see its command and all that it prints.
"""
    )
    assert (stack.waited, stack.helper) == ([], [])


def test_restart_refuses(shown: Shown, stack: SimpleNamespace) -> None:
    assert "dev mode not implemented for restart" in shown(restart_cmd, "--dev")
    assert "resolve to no services: empty" in shown(restart_cmd, "--profile", "empty")
    assert "Invalid profile: x." in shown(restart_cmd, "--profile", "x")
    stack.own = ["web"]
    assert "Error: --build, --dev needs containers, and web runs as a process here.\n" in shown(
        restart_cmd, "web", "--build", "--dev"
    )
    assert (stack.asked, stack.processes) == ([], [])


def test_restart_of_processes(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    up: list[str] = []
    monkeypatch.setattr(restart, "running_services", lambda *_args: up)
    stack.own, stack.running = ["api", "web"], ["web"]
    assert (
        shown(restart_cmd)
        == """\
[0]
Restarting the project's services
✓ web restarted

  phlo services status   see how each one is
"""
    )
    assert (
        shown(restart_cmd, "api", "--backend", "docker")
        == """\
[0]
Restarting api
✓ api restarted

  phlo services status   see how each one is
"""
    )
    assert stack.asked == []
    assert stack.processes == [("restart", ["web"]), ("restart", ["api"])]
    # With containers too, no container may start for what is a process.
    up.append("db")
    assert "✓ The project's services restarted\n" in shown(restart_cmd)
    assert stack.asked == ["docker down", "docker up -d --no-deps db db-setup"]


def test_restart_without_containers(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []
    monkeypatch.setattr(restart, "runs_without_containers", lambda _root: True)
    monkeypatch.setattr(containerless, "refuse_options", lambda *_args: None)
    monkeypatch.setattr(containerless, "stop", lambda names: asked.append(("stop", names)))
    monkeypatch.setattr(
        containerless, "start", lambda names, build: asked.append(("start", names, build))
    )
    nothing = """\
[0]
Restarting the project's services
✓ No services run
"""
    assert shown(restart_cmd) == nothing
    assert 'data.restarted = ["web"]' in shown(restart_cmd, "web", "--build", "--json")
    assert asked == [
        ("stop", []),
        ("start", [], False),
        ("stop", ["web"]),
        ("start", ["web"], True),
    ]


@pytest.fixture
def data(stack: SimpleNamespace, tmp_path: Path) -> Path:
    folder = tmp_path / ".phlo" / "volumes"
    (folder / "db").mkdir(parents=True)
    (folder / "db" / "one").write_text("rows")
    return folder


def test_reset_says_what_it_would_do(shown: Shown, stack: SimpleNamespace, data: Path) -> None:
    assert (
        shown(reset_cmd, "--dry-run")
        == """\
[0]
This deletes data
  Project   shop (PROJECT/.phlo)
  Stops     all project services
  Deletes   container volumes: all Compose-managed project volumes
  Folders   PROJECT/.phlo/volumes

Nothing was changed: this was a dry run.
"""
    )
    assert (
        shown(reset_cmd, "db", "web", "--dry-run", "--backend", "podman")
        == """\
[0]
This deletes data
  Project   shop (PROJECT/.phlo)
  Stops     db, web, db-setup
  Deletes   container volumes: volumes of the selected services
  Volumes   shop_db-data
  Folders   PROJECT/.phlo/volumes/db
            PROJECT/.phlo/volumes/web

Nothing was changed: this was a dry run.
"""
    )
    assert (
        shown(reset_cmd, "db", "web", "--dry-run", "--backend", "podman", "--json")
        == """\
[0]
exit_code = 0
next_steps = [{"command": "phlo services reset --yes --backend podman --service db --service web", "when": "Approve this deletion scope from PROJECT"}]
reason_code = null
status = "planned"
data.container_volume_scope = "volumes of the selected services"
data.container_volumes = ["shop_db-data"]
data.project = "shop"
data.project_directory = "PROJECT/.phlo"
data.services = ["db", "web", "db-setup"]
data.volume_paths = ["PROJECT/.phlo/volumes/db", "PROJECT/.phlo/volumes/web"]
"""
    )
    assert stack.asked == [] and (data / "db" / "one").exists()


def test_reset(shown: Shown, stack: SimpleNamespace, data: Path) -> None:
    assert "✓ Deleted the data of every service\n" in shown(reset_cmd, "--yes")
    assert stack.asked == ["docker down -v"]
    assert not data.exists()


def test_reset_some(shown: Shown, stack: SimpleNamespace, data: Path) -> None:
    (data / "web").mkdir()
    assert (
        shown(reset_cmd, "db", "--yes")
        == """\
[0]
This deletes data
  Project   shop (PROJECT/.phlo)
  Stops     db, db-setup
  Deletes   container volumes: volumes of the selected services
  Volumes   shop_db-data
  Folders   PROJECT/.phlo/volumes/db
✓ Deleted the data of db

  phlo services start   start again without it
"""
    )
    assert not (data / "db").exists() and (data / "web").exists()
    assert stack.asked == [
        "docker rm -f -s -v db db-setup",
        "docker volume rm -f shop_db-data",
    ]
    assert (
        shown(reset_cmd, "db", "--yes", "--json")
        == """\
[0]
exit_code = 0
next_steps = [{"command": "phlo services start", "when": "Reset completed"}]
reason_code = null
status = "success"
data.container_volume_scope = "volumes of the selected services"
data.container_volumes = ["shop_db-data"]
data.project = "shop"
data.project_directory = "PROJECT/.phlo"
data.services = ["db", "db-setup"]
data.skipped_paths = ["PROJECT/.phlo/volumes/db"]
data.volume_paths = ["PROJECT/.phlo/volumes/db"]
"""
    )


def test_reset_that_fails(shown: Shown, stack: SimpleNamespace, data: Path) -> None:
    stack.codes = [1]
    said = "! Could not stop all target services. Local data was not deleted.\n"
    assert shown(reset_cmd, "db", "--yes").endswith(said)
    assert (data / "db" / "one").exists()
    stack.codes, stack.stderr = [0, 1], "volume is in use\n"
    (data / "web").write_text("not a folder")
    assert (
        shown(reset_cmd, "db", "web", "--yes")
        == """\
[1]
This deletes data
  Project   shop (PROJECT/.phlo)
  Stops     db, web, db-setup
  Deletes   container volumes: volumes of the selected services
  Volumes   shop_db-data
  Folders   PROJECT/.phlo/volumes/db
            PROJECT/.phlo/volumes/web
! Could not delete the volumes shop_db-data: volume is in use
! Expected a volume directory: PROJECT/.phlo/volumes/web
"""
    )
    assert (data / "web").exists()


def test_reset_needs_a_yes(
    shown: Shown, stack: SimpleNamespace, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "Confirmation required" in shown(reset_cmd, "db")
    monkeypatch.setattr(reset, "confirm_action", lambda *_args, **_options: False)
    assert "! Cancelled. No services or files changed.\n" in shown(reset_cmd, "db")
    said = shown(reset_cmd, "db", "--json")
    assert 'reason_code = "confirmation_declined"' in said and 'status = "cancelled"' in said
    assert (
        shown(reset_cmd, "../x", "--yes")
        == """\
[1]
! ✗ Invalid service name
"""
    )
    assert stack.asked == [] and (data / "db" / "one").exists()


def test_raw_logs(shown: Shown, stack: SimpleNamespace) -> None:
    assert shown(logs_cmd, "--all") == "[0]\n"
    given = ("--since", "2h", "--until", "1h", "--timestamps", "--no-color", "-f", "-n", "5")
    shown(logs_cmd, "web", "-s", "db", *given, "--backend", "podman")
    shown(logs_cmd, "--until", "1h")
    everything = "--since 2h --until 1h --timestamps --no-color -f db web"
    assert [re.sub(" --no-color$", "", asked) for asked in stack.asked] == [
        "docker logs --tail 100",
        f"podman logs --tail 5 {everything}",
        "docker logs --tail 100 --until 1h",
    ]
    stack.codes = [23]
    assert shown(logs_cmd, "web").startswith(
        "[23]\n! Error: docker could not read the logs (exit code 23)"
    )


def test_raw_logs_without_containers(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []
    monkeypatch.setattr(logs, "runs_without_containers", lambda _root: True)
    monkeypatch.setattr(
        containerless, "logs", lambda names, follow, tail: asked.append((names, follow, tail))
    )
    shown(logs_cmd, "web", "-f", "-n", "3")
    assert asked == [(["web"], True, 3)]
    assert "--timestamps" in shown(logs_cmd, "web", "--timestamps")
    assert len(asked) == 1


@pytest.mark.parametrize(
    ("options", "said"),
    [
        (("--run", "last", "--all"), "--run and --runs show runs, not services; drop the others."),
        (("--runs", "web"), "--run and --runs show runs, not services; drop the others."),
        (("--runs", "-s", "web"), "--run and --runs show runs, not services; drop the others."),
        (("--run", "last", "--follow"), "--run and --runs read what is recorded;"),
        (("--run", "last", "--since", "2h"), "--run and --runs read what is recorded;"),
        (("--run", "last", "-n", "2"), "--run and --runs read what is recorded;"),
        (("--attempt", "1"), "--attempt and --verbose go with --run or --runs;"),
        (("--verbose",), "--attempt and --verbose go with --run or --runs;"),
        (("--diff",), "--attempt and --verbose go with --run or --runs;"),
        (("--runs", "--diff"), "--diff compares one run; name it with --run."),
        (("web", "--json"), "--json does not go with raw output."),
        (("--json", "--follow"), "--follow prints as things happen; it does not go with --json."),
        (("--since", "0h"), "--since takes a duration here, such as 10m, 2h or 1d."),
        (("--since", "yesterday"), "--since takes a duration here, such as 10m, 2h or 1d."),
    ],
)
def test_logs_refuses(
    shown: Shown, stack: SimpleNamespace, options: tuple[str, ...], said: str
) -> None:
    text = shown(logs_cmd, *options)
    assert text.startswith("[2]\n") and said in text
    assert stack.asked == []


@pytest.mark.parametrize(
    ("since", "seconds"),
    [("90s", 90), (" 10 M ", 600), ("2h", 7200), ("1d", 86400), ("99999d", 3650 * 86400)],
)
def test_how_far_back(since: str, seconds: int) -> None:
    assert logs._window(since).total_seconds() == seconds
    assert logs._window(None) == now.DEFAULT_WINDOW


def test_logs_outside_a_project(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(journal, "journal_root", lambda: None)
    assert (
        shown(logs_cmd)
        == """\
[1]
! Error: this directory is not a phlo project
!
! Run the command from the project folder (the one holding .phlo).
"""
    )
    assert shown(logs_cmd, "--runs") == shown(logs_cmd)


def test_what_happens_now(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = SimpleNamespace(unusual=[SimpleNamespace(key="a")], to_dict=lambda: {"unusual": ["a"]})
    followed = []

    def follow(_root: Path, **how: Any) -> None:
        followed.append((how["shown"], how["window"], how["style"]))
        raise KeyboardInterrupt

    monkeypatch.setattr(now, "build_view", lambda _root, window: view)
    monkeypatch.setattr(render, "render_view", lambda _view, style: [style("NOW", bold=True)])
    monkeypatch.setattr(live, "follow_everything", follow)
    assert (
        shown(logs_cmd)
        == """\
[0]
NOW

  phlo logs --follow   keep watching
  phlo logs --runs     see the recent runs
  phlo logs --all      see what the services wrote
"""
    )
    assert shown(logs_cmd, "--json") == '[0]\n{"unusual": ["a"]}\n'
    assert (
        shown(logs_cmd, "--follow")
        == """\
[0]
NOW

Watching. Press Ctrl+C to stop.
"""
    )
    assert followed == [({"a"}, now.DEFAULT_WINDOW, render.plain)]


@pytest.mark.parametrize(
    ("terminal", "options", "style"),
    [(True, (), show.styled), (True, ("--no-color",), render.plain), (False, (), render.plain)],
)
def test_colour_is_for_a_terminal(
    shown: Shown,
    stack: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    terminal: bool,
    options: tuple[str, ...],
    style: Callable[..., str],
) -> None:
    used = []
    monkeypatch.setattr(logs, "color_disabled", lambda: False)
    monkeypatch.setattr(
        "click.testing._NamedTextIOWrapper.isatty", lambda _stream: terminal, raising=False
    )
    monkeypatch.setattr(render, "render_view", lambda _view, style: used.append(style) or [])
    monkeypatch.setattr(now, "build_view", lambda _root, window: None)
    monkeypatch.setattr(render, "render_runs", lambda _runs, style: used.append(style) or [])
    monkeypatch.setattr(journal, "list_runs", lambda *_args, **_options: [object()])
    monkeypatch.setattr("phlo.runs.interrupted.note_interrupted", lambda _runs: None)
    shown(logs_cmd, *options)
    shown(logs_cmd, "--runs", *options)
    assert used == [style, style]
