"""What an upgrade asks of the running stack, command by command."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.infrastructure import container_backend
from phlo.upgrade import engine
from phlo.upgrade.engine import CommandResult, UpgradeError

if TYPE_CHECKING:
    from pathlib import Path


class Backend:
    name = "docker"

    def __init__(self) -> None:
        self.containers = [
            SimpleNamespace(name="shop-trino-1", service="trino", state="running"),
            SimpleNamespace(name="shop-api-1", service="api", state="restarting"),
            SimpleNamespace(name="shop-api-2", service="api", state="running"),
            SimpleNamespace(name="shop-setup-1", service="setup", state="exited"),
        ]
        self.asked: list[str] = []

    def list_project_containers(self, project_name: str):
        self.asked.append(project_name)
        return list(self.containers)

    def project_service_statuses(self, project_name: str, *, deadline: float):
        return [SimpleNamespace(service=item.service) for item in self.containers]

    def compose_base_cmd(self, *, phlo_dir: Path, project_name: str, profiles: tuple[str, ...]):
        flags = [part for profile in profiles for part in ("--profile", profile)]
        return ["docker", "compose", "-f", str(phlo_dir), "-p", project_name, *flags]

    def container_exec_cmd(self, *, container_name: str, command: list[str]):
        return ["docker", "exec", container_name, *command]


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n"
        "  trino: {image: trino, profiles: [query]}\n"
        "  grafana: {image: grafana, profiles: [monitoring, extras]}\n"
        "  api: {image: api}\n"
        "  bare:\n"
    )
    made = SimpleNamespace(calls=[], result=CommandResult(0, "", ""), backend=Backend())

    def run(argv, **options: Any) -> CommandResult:
        made.calls.append((list(argv), options))
        return made.result

    monkeypatch.setattr(container_backend, "select_project_container_backend", lambda: made.backend)
    made.stack = engine.ComposeStack(tmp_path, run)
    made.root = tmp_path
    made.base = ["docker", "compose", "-f", str(tmp_path / ".phlo"), "-p", "shop"]
    return made


def test_services_are_told_apart_by_how_their_containers_are(stack: SimpleNamespace) -> None:
    assert stack.stack.running_services() == ("api", "trino")
    assert stack.stack.restarting_services() == ("api",)
    assert stack.stack.created_services() == ("api", "setup", "trino")
    assert set(stack.backend.asked) == {"shop"}


def test_the_profiles_of_the_services_are_joined(stack: SimpleNamespace) -> None:
    profiles_for = stack.stack.profiles_for
    assert profiles_for(["trino", "grafana", "api"]) == ("extras", "monitoring", "query")
    assert profiles_for(["api", "bare", "unknown"]) == ()


def test_stopping_all_names_every_container(stack: SimpleNamespace) -> None:
    stack.stack.stop_all()
    ((argv, options),) = stack.calls
    assert argv == [
        "docker",
        "stop",
        "shop-trino-1",
        "shop-api-1",
        "shop-api-2",
        "shop-setup-1",
    ]
    assert options == {"cwd": stack.root, "timeout": 600}


def test_a_stack_without_containers_has_nothing_to_stop(stack: SimpleNamespace) -> None:
    stack.backend.containers = []
    stack.stack.stop_all()
    assert stack.calls == []


@pytest.mark.parametrize("word", ["stop", "start"])
def test_services_are_driven_with_their_profiles(stack: SimpleNamespace, word: str) -> None:
    drive = getattr(stack.stack, f"{word}_services")
    drive([], ["query"])
    assert stack.calls == []
    drive(["trino", "api"], ["query"])
    ((argv, options),) = stack.calls
    assert argv == [*stack.base, "--profile", "query", word, "trino", "api"]
    assert options == {"cwd": stack.root, "timeout": 600}


@pytest.mark.parametrize(
    ("step", "message"),
    [
        (lambda s: s.stop_all(), "could not stop containers"),
        (lambda s: s.stop_services(["trino", "api"], []), "could not stop trino, api"),
        (lambda s: s.start_services(["trino"], []), "could not start trino"),
    ],
)
def test_a_step_that_docker_refuses_stops_the_upgrade(
    stack: SimpleNamespace, step: Any, message: str
) -> None:
    stack.result = CommandResult(1, "", "daemon is away")
    with pytest.raises(UpgradeError, match=f"{message}:\ndaemon is away"):
        step(stack.stack)


def test_a_one_off_run_leaves_the_other_services_alone(stack: SimpleNamespace) -> None:
    stack.result = CommandResult(3, "", "")
    result = stack.stack.run_oneoff("api", ["phlo-api", "migrate"], ["query"])
    ((argv, options),) = stack.calls
    assert argv == [
        *stack.base,
        *("--profile", "query", "run", "--rm", "--no-deps", "-T", "api", "phlo-api", "migrate"),
    ]
    assert options["timeout"] == 1800
    assert result.returncode == 3


def test_a_directory_that_cannot_be_made_stops_a_one_off_run(
    stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(phlo_dir: Path, services: list[str]) -> None:
        raise ValueError(f"{services[0]} points outside the project")

    monkeypatch.setattr(engine, "prepare_runtime_directories", refuse)
    with pytest.raises(UpgradeError, match="api points outside the project"):
        stack.stack.run_oneoff("api", ["true"], [])
    assert stack.calls == []


def test_images_are_built_for_the_services_asked(stack: SimpleNamespace) -> None:
    assert stack.stack.build(["api"]) is stack.result
    ((argv, options),) = stack.calls
    assert argv == [*stack.base, "build", "api"]
    assert options["timeout"] == 3600


def test_the_last_words_are_the_newest_different_lines(stack: SimpleNamespace) -> None:
    said = ["starting", "a", "b", "", "\x1b[31mc\x1b[0m", "d", "e" * 400, "a"]
    stack.result = CommandResult(0, "\n".join(said), "")
    assert stack.stack.last_words("trino") == ["b", "c", "d", "e" * 300, "a"]
    ((argv, _),) = stack.calls
    assert argv == [
        *stack.base,
        *("--profile", "query", "logs", "--no-log-prefix", "--tail", "40", "trino"),
    ]


def test_a_service_whose_log_cannot_be_read_said_nothing(stack: SimpleNamespace) -> None:
    stack.result = CommandResult(1, "", "no such service")
    assert stack.stack.last_words("trino") == []


def test_a_command_runs_in_the_container_that_is_up(stack: SimpleNamespace) -> None:
    stack.stack.exec("api", ["psql", "-c", "select 1"])
    ((argv, options),) = stack.calls
    assert argv == ["docker", "exec", "shop-api-2", "psql", "-c", "select 1"]
    assert options["timeout"] == 1800


def test_a_command_in_a_service_that_is_down_is_not_run(stack: SimpleNamespace) -> None:
    result = stack.stack.exec("setup", ["true"])
    assert (result.returncode, result.stderr) == (125, "service setup is not running")
    assert stack.calls == []


def test_waiting_asks_for_the_projects_services(
    stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple] = []

    def wait(*args: Any) -> list[str]:
        asked.append(args)
        return ["trino"]

    monkeypatch.setattr(container_backend, "wait_for_healthy_services", wait)
    assert stack.stack.wait_healthy(["trino", "api"], 12.0) == ["trino"]
    assert asked == [(stack.backend, "shop", ["trino", "api"], 12.0)]


def test_a_container_is_found_under_either_programs_labels(stack: SimpleNamespace) -> None:
    listed = {"io.podman.compose": "shop_trino_1\nshop_trino_2\n"}

    def run(argv: list[str], **options: Any) -> CommandResult:
        stack.calls.append(argv)
        scheme = argv[4].removeprefix("label=").removesuffix(".project=shop")
        return CommandResult(0, listed.get(scheme, ""), "")

    stack.stack.run = run
    assert stack.stack._service_container("podman", "shop", "trino") == "shop_trino_1"
    assert "label=io.podman.compose.service=trino" in stack.calls[1]
    listed.clear()
    assert stack.stack._service_container("podman", "shop", "trino") is None


def test_a_list_that_fails_is_not_an_absent_container(stack: SimpleNamespace) -> None:
    stack.result = CommandResult(1, "", "daemon is away")
    with pytest.raises(UpgradeError, match="could not list trino containers"):
        stack.stack._service_container("docker", "shop", "trino")


def test_a_failing_row_count_names_the_service(stack: SimpleNamespace) -> None:
    stack.result = CommandResult(1, "", "no such table")
    with pytest.raises(UpgradeError, match="trino query failed:\nno such table"):
        stack.stack._query("trino", ["trino", "--execute"], "SELECT 1")


def test_backups_are_made_and_restored_through_the_backup_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple] = []
    module = SimpleNamespace(
        create_backup=lambda root, **kw: (
            calls.append((root, kw)) or SimpleNamespace(backup_id="b-1")
        ),
        restore_backup=lambda root, backup_id, **kw: calls.append((root, backup_id, kw)),
    )
    monkeypatch.setattr(engine.PhloBackups, "_module", staticmethod(lambda: module))
    said: list[str] = []
    backups = engine.PhloBackups(said.append)
    assert backups.create(tmp_path, "before 2.0") == "b-1"
    backups.restore(tmp_path, "b-1", options={"skip": ["trino"]})
    backups.restore(tmp_path, "b-2")
    always = {"restart": False, "progress": backups.progress}
    assert calls == [
        (tmp_path, {"reason": "before 2.0", "progress": backups.progress}),
        (tmp_path, "b-1", {"confirm": "b-1", "skip": ["trino"], **always}),
        (tmp_path, "b-2", {"confirm": "b-2", **always}),
    ]
    reload = SimpleNamespace(reload=lambda root, backup_id, progress: {"rows": backup_id})
    assert backups.reload(tmp_path, "b-1", reload) == {"rows": "b-1"}
