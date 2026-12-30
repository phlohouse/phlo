"""What rotating secrets asks of the stack, and what a rotation tells programs and people."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo import secret_rotation as rotation
from phlo.infrastructure import container_backend
from phlo.plugins.compose.secret_env import with_secret_env
from phlo.secret_rotation import RotationContext, RotationError, RotationPlan, SecretPlan
from phlo.upgrade.engine import CommandResult

if TYPE_CHECKING:
    from pathlib import Path

ENGINE = """#!{python}
import json, os, sys
said = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
with open({log!r}, "a") as log:
    log.write(json.dumps([sys.argv[1:], said, "VIRTUAL_ENV" in os.environ, os.getcwd()]) + "\\n")
print("out")
print("err", file=sys.stderr)
sys.exit(int(os.environ.get("ENGINE_EXIT", "0")))
"""


class Backend:
    name = "engine"

    def list_project_containers(self, project_name: str):
        assert project_name == "shop"
        return [
            SimpleNamespace(name="shop-db-1", service="db", state="exited"),
            SimpleNamespace(name="shop-db-2", service="db", state="running"),
            SimpleNamespace(name="shop-api-1", service="api", state="running"),
            SimpleNamespace(name="shop-job-1", service="job", state="exited"),
        ]

    def compose_base_cmd(self, *, phlo_dir: Path, project_name: str, profiles: tuple[str, ...]):
        return ["engine", "compose", *(f"--profile={profile}" for profile in profiles)]

    def container_exec_cmd(self, *, container_name: str, command: list[str], user: str | None):
        return ["engine", "exec", *(["-u", user] if user else []), container_name, *command]


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A stack whose container engine is a small program that notes how it is called."""
    log = tmp_path / "calls.jsonl"
    program = tmp_path / "bin" / "engine"
    program.parent.mkdir()
    program.write_text(ENGINE.format(python=sys.executable, log=str(log)))
    program.chmod(0o755)
    root = tmp_path / "shop"
    (root / ".phlo").mkdir(parents=True)
    (root / "phlo.yaml").write_text("name: shop\n")
    (root / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  db: {image: db, profiles: [core]}\n  api: {image: api}\n"
    )
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere")
    monkeypatch.setattr(container_backend, "select_project_container_backend", Backend)

    def calls() -> list[list[Any]]:
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return SimpleNamespace(
        stack=rotation.RotationStack(root, rotation.subprocess_runner), root=root, calls=calls
    )


def test_a_command_runs_in_the_running_container_with_its_secret_on_standard_input(stack):
    result = stack.stack.exec_input("db", ["psql", "-1"], input="ALTER ROLE", user="postgres")
    assert (result.returncode, result.stdout, result.stderr) == (0, "out\n", "err\n")
    assert stack.calls() == [
        [
            ["exec", "-i", "-u", "postgres", "shop-db-2", "psql", "-1"],
            "ALTER ROLE",
            False,
            str(stack.root),
        ]
    ]


def test_a_command_for_a_service_that_does_not_run_is_not_started(stack):
    result = stack.stack.exec_input("job", ["true"], input=None)
    assert (result.returncode, result.stderr) == (125, "service job is not running")
    assert stack.calls() == []


def test_a_one_off_container_starts_nothing_else(stack):
    stack.stack.run_input("db", ["init"], input="x")
    ((argv, said, _, _),) = stack.calls()
    assert argv == ["compose", "--profile=core", "run", "--rm", "--no-deps", "-T", "db", "init"]
    assert said == "x"


UP = ["compose", "--profile=core", "up", "-d", "--no-build"]


@pytest.mark.parametrize(
    ("method", "argv"),
    [
        ("recreate", [*UP, "--no-deps", "--force-recreate", "db", "api"]),
        # What they depend on comes up as well.
        ("start", [*UP, "db", "api"]),
    ],
)
def test_services_are_brought_up(stack, monkeypatch, method, argv):
    bring = getattr(stack.stack, method)
    bring([])
    assert stack.calls() == []
    bring(["db", "api"])
    assert [call[0] for call in stack.calls()] == [argv]
    monkeypatch.setenv("ENGINE_EXIT", "3")
    word = {"recreate": "restart", "start": "start"}[method]
    with pytest.raises(RotationError, match=f"(?s)could not {word} db, api:.*err"):
        bring(["db", "api"])


def test_containers_of_removed_services_go_and_the_named_one_stays(stack, monkeypatch):
    stack.stack.remove_orphans("db")
    assert [call[0] for call in stack.calls()] == [[*UP, "--no-deps", "--remove-orphans", "db"]]
    monkeypatch.setenv("ENGINE_EXIT", "1")
    with pytest.raises(RotationError, match="could not remove stopped services"):
        stack.stack.remove_orphans("db")


def test_running_services_join_each_network_once_more_or_not_at_all(stack):
    answers = {"back": CommandResult(1, "", "endpoint already exists in network")}
    asked: list[list[str]] = []

    def run(argv, **options):
        assert options == {"cwd": stack.root}
        asked.append(argv)
        return answers.get(argv[3].removeprefix("shop_"), CommandResult(0, "", ""))

    joining = rotation.RotationStack(stack.root, run)
    joining.join_networks(["db", "api", "job"], ["front", "back"])
    assert asked == [
        ["engine", "network", "connect", network, container]
        for network in ("shop_front", "shop_back")
        for container in ("shop-db-2", "shop-api-1")
    ]
    answers["front"] = CommandResult(1, "", "no such network")
    with pytest.raises(RotationError, match="(?s)could not join shop-db-2 to front:.*no such"):
        joining.join_networks(["db"], ["front"])


def test_an_engine_that_is_missing_or_hangs_is_an_answer_and_no_crash(stack, monkeypatch):
    run = stack.stack._run_input
    missing = run(["no-such-engine", "x"], None)
    assert missing.returncode == 127
    assert missing.stderr.startswith("no-such-engine: not found (")

    def hang(*_: object, timeout: float, **__: object) -> None:
        raise subprocess.TimeoutExpired("engine", timeout)

    monkeypatch.setattr(rotation.subprocess, "run", hang)
    late = run(["engine"], None)
    assert (late.returncode, late.stderr) == (
        124,
        f"timed out after {rotation.COMMAND_TIMEOUT_SECONDS:.0f}s",
    )


class Running:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def exec_input(self, *arguments: Any, **options: Any) -> CommandResult:
        self.calls.append(("exec", *arguments, options))
        return CommandResult(0, "", "")

    def run_input(self, *arguments: Any, **options: Any) -> CommandResult:
        self.calls.append(("run", *arguments, options))
        return CommandResult(0, "", "")


def test_what_a_service_can_do_with_its_new_secret(tmp_path):
    running = Running()
    context = RotationContext("PW", "old", "new", "db", tmp_path, running)
    context.exec(["psql"], input="x", user="postgres")
    context.exec(["psql"], service="api", secret_env=True)
    context.run(["init"], input="y")
    context.run(["init"], service="api")
    assert running.calls == [
        ("exec", "db", ["psql"], {"input": "x", "user": "postgres"}),
        ("exec", "api", with_secret_env(["psql"]), {"input": None, "user": None}),
        ("run", "db", ["init"], {"input": "y"}),
        ("run", "api", ["init"], {"input": None}),
    ]
    right = CommandResult(0, "fine", "")
    assert context.check(right, "asking") is right
    with pytest.raises(RotationError, match=r"(?s)asking failed \(exit 2\):\n.*broken"):
        context.check(CommandResult(2, "", "broken"), "asking")


ITEMS = (
    SecretPlan(
        "PW",
        ("api", "db"),
        "apply",
        impacts=("people sign in again",),
        appliers=(("db", "m:f"), ("api", "m:f"), ("db", "m:g")),
    ),
    SecretPlan("KEY", ("api",), "restart"),
    SecretPlan("HASH", ("db",), "refuse", reason="rows would stop joining"),
)


def test_a_plan_as_json_and_as_lines():
    plan = RotationPlan(ITEMS, running=("db", "api"), blockers=("wait",))
    empty = {"reason": None, "impacts": [], "applied_in": []}
    assert plan.as_dict() == {
        "rotate": [
            {
                "name": "PW",
                "services": ["api", "db"],
                "action": "apply",
                "reason": None,
                "impacts": ["people sign in again"],
                "applied_in": ["api", "db"],
            },
            {"name": "KEY", "services": ["api"], "action": "restart", **empty},
        ],
        "refused": [
            {
                "name": "HASH",
                "services": ["db"],
                "action": "refuse",
                **empty,
                "reason": "rows would stop joining",
            }
        ],
        "running_services": ["db", "api"],
        "blockers": ["wait"],
    }
    assert rotation.describe(ITEMS) == [
        "  PW: changed in api, db, then services restarted with it\n    people sign in again",
        "  KEY: services restarted with it",
        "  HASH: not rotated: rows would stop joining",
    ]


def test_a_plan_that_is_blocked_or_empty_is_not_carried_out(tmp_path):
    with pytest.raises(RotationError, match="^first\nsecond$"):
        rotation.rotate(tmp_path, RotationPlan(ITEMS, (), blockers=("first", "second")))
    with pytest.raises(RotationError, match="Nothing to rotate"):
        rotation.rotate(tmp_path, RotationPlan(ITEMS[2:], ()))
    assert list(tmp_path.iterdir()) == []


def test_the_services_of_a_project_are_those_in_its_compose_file(tmp_path):
    with pytest.raises(RotationError, match="phlo services init"):
        rotation.installed_services(tmp_path)
    compose = tmp_path / ".phlo" / "docker-compose.yml"
    compose.parent.mkdir()
    compose.write_text("services: {trino: {}, postgres: {}, nessie: {}, made-up: {}}\n")
    names = [service.name for service in rotation.installed_services(tmp_path)]
    assert sorted(names) == ["nessie", "postgres", "trino"]
    assert names.index("nessie") < names.index("trino"), "what others need comes first"
    for nothing in ("", "[]", "services:\n"):
        compose.write_text(nothing)
        assert rotation.installed_services(tmp_path) == []


@pytest.mark.parametrize("record", ["{", "[]"])
def test_a_record_that_cannot_be_read_says_where_the_old_values_are(tmp_path, record):
    path = tmp_path / rotation.JOURNAL
    path.parent.mkdir(parents=True)
    path.write_text(record)
    with pytest.raises(RotationError, match=f"cannot be read.*{rotation.PREVIOUS_PREFIX}<name>"):
        rotation.rollback(tmp_path)
    assert path.is_file()


def test_there_is_nothing_to_roll_back_without_a_record_or_old_values(tmp_path):
    with pytest.raises(RotationError, match="No unfinished rotation"):
        rotation.rollback(tmp_path)
    path = tmp_path / rotation.JOURNAL
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"names": ["PW"]}))
    with pytest.raises(RotationError, match="no longer hold the old values of PW"):
        rotation.rollback(tmp_path)


@pytest.mark.parametrize("target", ["no_such_module_here:apply", "json:no_such_function"])
def test_a_change_that_cannot_be_loaded_is_named(tmp_path, target):
    context = RotationContext("PW", "old", "new", "db", tmp_path, Running())
    with pytest.raises(RotationError, match=f"^db: cannot load {target}"):
        rotation._call(target, context)
