"""What phlo asks of the container engine about the services of a project, and what it makes of it."""

from __future__ import annotations

import subprocess
from subprocess import CompletedProcess
from types import SimpleNamespace
from typing import TYPE_CHECKING

import click
import pytest

from phlo.cli.commands.services import first_start, running
from phlo.cli.commands.services.first_start import NotStarted, finish_setup
from phlo.infrastructure.container_backend import ServiceStatus

if TYPE_CHECKING:
    from datetime import datetime
    from pathlib import Path

COMPOSE = """\
services:
  db: {labels: {}}
  web: {profiles: [pages, extra]}
  code: {labels: {phlo.host-identity-home: /home/me}}
  other-code: {labels: [phlo.host-identity-home=/home/me]}
"""


class Engine:
    """An engine that answers what the test says, and remembers what it was asked."""

    name = "docker"

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.answers: dict[str, object] = {}
        self.statuses: list[ServiceStatus] = []
        self.stopped: set[str] = set()

    def compose(self, cmd: list[str], **options: object) -> CompletedProcess[str]:
        asked = " ".join(cmd)
        self.asked.append(asked + (" (read)" if options.get("capture_output") else ""))
        answer = next((said for words, said in self.answers.items() if words in asked), (0, ""))
        if isinstance(answer, Exception):
            raise answer
        code, text = answer
        return CompletedProcess(cmd, code, text, "")

    def base(
        self, *, profiles: tuple[str, ...] = (), creates_containers: bool = True, **_more: object
    ) -> list[str]:
        return ["compose" if creates_containers else "look", *profiles]

    def project_service_statuses(self, project: str, *, deadline: float) -> list[ServiceStatus]:
        if not self.statuses:
            raise subprocess.TimeoutExpired("docker", 30)
        return self.statuses

    def list_project_containers(self, project: str) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(service=status.service, name=f"{project}-{status.service}-1")
            for status in self.statuses
        ]

    def project_container_details(self, project: str) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(service=name, was_stopped=name in self.stopped)
            for name in ("db", "web")
        ]

    def project_events(self, project: str, *, since: datetime, until: datetime) -> list[object]:
        raise NotImplementedError

    def container_output(
        self, container: str, *, since: datetime, until: datetime, limit: int
    ) -> list[object]:
        raise NotImplementedError

    def watch_events_command(self) -> list[str]:
        raise NotImplementedError


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Engine:
    engine = Engine()
    monkeypatch.setattr(running, "run_compose", engine.compose)
    monkeypatch.setattr(running, "compose_base_cmd", engine.base)
    monkeypatch.setattr(running, "select_project_container_backend", lambda: engine)
    return engine


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "docker-compose.yml").write_text(COMPOSE)
    return tmp_path


BROKEN = click.ClickException("no engine")


@pytest.mark.parametrize(
    ("answer", "up"), [((0, "db\nweb\n"), ["db", "web"]), ((1, "db"), []), (BROKEN, [])]
)
def test_which_services_run(engine: Engine, folder: Path, answer: object, up: list[str]) -> None:
    engine.answers = {"ps": answer}
    assert running.running_services(folder, "shop") == up
    assert engine.asked == ["look ps --services --status running (read)"]


def test_nothing_runs_without_a_stack(engine: Engine, tmp_path: Path) -> None:
    assert running.running_services(tmp_path, "shop") == []
    assert (engine.asked, running.rendered_services(tmp_path)) == ([], {})
    running.require_rendered(tmp_path, ["anything"])


def test_a_name_that_is_no_service(folder: Path) -> None:
    running.require_rendered(folder, ["db", "web"])
    with pytest.raises(click.ClickException, match="no service called nobody, none"):
        running.require_rendered(folder, ["db", "nobody", "none"])


@pytest.mark.parametrize(("answer", "fine"), [((0, ""), True), ((1, ""), False), (BROKEN, False)])
def test_new_settings_for_what_runs(
    engine: Engine, folder: Path, capsys: pytest.CaptureFixture[str], answer: object, fine: bool
) -> None:
    engine.answers = {"up": answer}
    running.restart_services(folder, "shop", [])
    assert engine.asked == []
    running.restart_services(folder, "shop", ["db", "web"])
    assert engine.asked == ["compose up -d --no-deps db web"]
    warning = (
        "Warning: could not apply the new settings to running services; "
        "run `phlo services start` to apply them.\n"
    )
    assert capsys.readouterr().err == ("" if fine else warning)


@pytest.mark.parametrize(
    ("answer", "found"), [((0, "a\nb\n"), {"a", "b"}), ((1, "a"), None), (BROKEN, None)]
)
def test_the_volumes_of_a_project(engine: Engine, answer: object, found: set[str] | None) -> None:
    engine.answers = {"volume ls": answer}
    assert running.project_volumes("shop", engine="podman") == found
    assert running.project_volumes("shop") == found
    look = "volume ls --quiet --filter label=com.docker.compose.project=shop (read)"
    assert engine.asked == [f"podman {look}", f"docker {look}"]


@pytest.mark.parametrize(
    ("before", "now", "removed"),
    [
        ({"a"}, (0, "a c b"), ["docker volume rm b c (read)"]),
        (set(), (0, "a"), ["docker volume rm a (read)"]),
        ({"a", "b"}, (0, "a"), []),
        (None, (0, "a"), []),
        ({"a"}, (1, ""), []),
    ],
)
def test_only_new_volumes_are_deleted(
    engine: Engine, before: set[str] | None, now: object, removed: list[str]
) -> None:
    engine.answers = {"volume ls": now}
    running.remove_new_volumes("shop", before)
    assert engine.asked[1:] == removed


@pytest.mark.parametrize(
    ("state", "health", "code", "restarts", "broken"),
    [
        ("running", None, None, (0, "0"), False),
        ("running", "healthy", None, (0, "4"), False),
        ("running", "healthy", None, (0, "5"), True),
        ("running", "healthy", None, (1, "5"), False),
        ("running", "healthy", None, (0, "?"), False),
        ("running", "healthy", None, BROKEN, False),
        ("running", "starting", None, (0, "0"), False),
        ("running", "unhealthy", None, (0, "0"), True),
        ("dead", None, None, (0, "0"), True),
        ("exited", None, 0, (0, "0"), False),
        ("exited", None, 1, (0, "0"), True),
        ("created", None, 1, (0, "0"), False),
    ],
)
def test_which_services_are_broken(
    engine: Engine, state: str, health: str | None, code: int | None, restarts: object, broken: bool
) -> None:
    engine.statuses = [ServiceStatus("web", state, health, code), ServiceStatus("db", "dead", None)]
    engine.answers = {"inspect": restarts}
    assert running.broken_among("shop", ["web", "none"]) == (["web"] if broken else [])
    assert engine.asked == ["docker inspect --format {{.RestartCount}} shop-web-1 (read)"]


def test_nobody_knows_what_is_broken(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    assert running.broken_among("shop", ["web"]) == []
    monkeypatch.setattr(
        running, "select_project_container_backend", lambda: SimpleNamespace(name="docker")
    )
    assert running.broken_among("shop", ["web"]) == []
    assert running.stopped_among("shop", ["web"]) == set()


def test_what_someone_stopped(engine: Engine) -> None:
    engine.stopped = {"db", "web"}
    assert running.stopped_among("shop", ["web", "none"]) == {"web"}
    assert running.stopped_among("shop", []) == set()


def test_containers_are_removed(engine: Engine, folder: Path) -> None:
    assert running.remove_containers(folder, "shop", ["none"]) is True
    assert engine.asked == []
    assert running.remove_containers(folder, "shop", ["db", "none", "web"]) is True
    engine.answers = {"rm": (1, "")}
    assert running.remove_containers(folder, "shop", ["db"]) is False
    assert engine.asked == [
        "look extra pages rm --stop --force db web",
        "look rm --stop --force db",
    ]


def test_what_loads_project_packages_restarts(
    engine: Engine, folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    running.restart_project_runtimes(phlo_dir=folder, project_name="shop")
    engine.answers = {"restart": (1, "")}
    running.restart_project_runtimes(phlo_dir=folder, project_name="shop")
    assert engine.asked == ["compose restart code other-code"] * 2
    said = capsys.readouterr()
    assert said.out == "Restarting code, other-code to load the new packages...\n" * 2
    assert said.err == (
        "Warning: could not restart code, other-code; restart them with "
        "`phlo services restart --service code,other-code`.\n"
    )


@pytest.mark.parametrize("text", [None, "[", "", "services: {db: {}}"])
def test_nothing_that_loads_project_packages(
    engine: Engine, tmp_path: Path, text: str | None
) -> None:
    if text is not None:
        (tmp_path / "docker-compose.yml").write_text(text)
    running.restart_project_runtimes(phlo_dir=tmp_path, project_name="shop")
    assert engine.asked == []


@pytest.fixture
def setup(folder: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """What happens after new services started, with a clock that goes on as phlo waits."""
    state = SimpleNamespace(did=[], slow=[], broken=[], words=[], now=0.0)

    def wait(names: list[str], seconds: float) -> list[str]:
        state.did.append(f"wait {seconds:g}s for {' '.join(names)}")
        state.now += seconds
        return state.slow.pop(0) if state.slow else []

    stack = SimpleNamespace(wait_healthy=wait, last_words=lambda _service: state.words)
    monkeypatch.setattr(first_start, "_stack", lambda: stack)
    monkeypatch.setattr(first_start, "broken_among", lambda *_args: state.broken)
    monkeypatch.setattr(first_start, "time", SimpleNamespace(monotonic=lambda: state.now))
    monkeypatch.setattr(
        first_start,
        "restart_services",
        lambda _folder, _project, names: state.did.append(f"restart {' '.join(names)}"),
    )
    monkeypatch.setattr(
        first_start,
        "_run_service_hooks",
        lambda when, names, **_more: state.did.append(f"{when} {' '.join(names)}"),
    )

    def finish(*names: str, restarts: tuple[str, ...] = ()) -> list[str]:
        finish_setup(
            phlo_dir=folder,
            project_name="shop",
            started=list(names),
            restarts=restarts,
            restart_processes=lambda: state.did.append("processes"),
        )
        return state.did

    state.finish = finish
    return state


def test_new_services_that_come_up(setup: SimpleNamespace) -> None:
    setup.slow = [["web"]]
    assert setup.finish("db", "web", "outside", restarts=("code",)) == [
        "wait 30s for db web",
        "wait 30s for db web",
        "restart code",
        "wait 300s for code",
        "processes",
        "post_start db web",
    ]


def test_new_services_without_a_container(setup: SimpleNamespace) -> None:
    assert setup.finish("outside", restarts=("code",)) == ["restart code", "processes"]


def test_a_new_service_that_stays_slow(
    setup: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    setup.slow = [["web"]] * 20
    did = setup.finish("db", "web")
    assert did == [*["wait 30s for db web"] * 10, "processes", "post_start db"]
    assert capsys.readouterr().err == (
        "Warning: web did not answer within 5 minutes, and may still be starting. "
        "Run `phlo services start` later to finish setting it up.\n"
    )


@pytest.mark.parametrize(
    ("words", "said"),
    [
        (["no disk", "bye"], "{} did not start. The last lines of its log:\nno disk\nbye"),
        ([], "{} did not start, and its log is empty."),
    ],
)
def test_a_new_service_that_is_broken(setup: SimpleNamespace, words: list[str], said: str) -> None:
    setup.slow, setup.broken, setup.words = [["web"]], ["db", "web"], words
    with pytest.raises(NotStarted) as failure:
        setup.finish("db", "web")
    assert str(failure.value) == f"{said.format('db')}\n{said.format('web')}"
    assert setup.did == ["wait 30s for db web"]
