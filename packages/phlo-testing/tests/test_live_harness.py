"""Unit tests for the live harness, with every command faked.

The harness is what the nightly live runs stand on, so its own behaviour
(the commands it issues, how it reads a project, what it reports when a
start fails) is checked here without Docker.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from phlo_testing import live
from phlo_testing.live import LiveCommandError, LiveProject, free_port, live_project, wait_until


class FakeCommands:
    """Stands in for ``subprocess.run``: records commands and plays a user's phlo."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.envs: list[dict[str, str]] = []
        self.replies: dict[str, str] = {}
        self.fail: set[str] = set()

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(command)
        self.envs.append(dict(kwargs.get("env") or {}))
        args = command[3:] if command[1:3] == ["-m", "phlo"] else command
        key = " ".join(args[:2])
        if args[:1] == ["init"]:
            project = Path(kwargs["cwd"]) / args[1]
            (project / ".phlo" / "overrides").mkdir(parents=True)
            (project / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
            (project / "pyproject.toml").write_text(
                '[project]\nname = "demo"\ndependencies = [\n    "phlo",\n]\n', encoding="utf-8"
            )
        code = 1 if key in self.fail else 0
        return subprocess.CompletedProcess(command, code, self.replies.get(key, ""), "boom")

    def phlo_calls(self) -> list[list[str]]:
        return [call[3:] for call in self.calls if call[1:3] == ["-m", "phlo"]]


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeCommands:
    fake = FakeCommands()
    monkeypatch.setattr(live.subprocess, "run", fake)
    monkeypatch.setenv("PHLO_LIVE_ROOT", str(tmp_path / "root"))
    for name in (
        "PHLO_LIVE_KEEP",
        "PHLO_LIVE_CA_CERTS",
        "PHLO_LIVE_COMPOSE_OVERRIDES",
    ):
        monkeypatch.delenv(name, raising=False)
    return fake


def test_a_project_is_created_configured_and_removed(commands: FakeCommands) -> None:
    def choose(config: dict[str, Any]) -> None:
        config["services"] = {"enabled": ["rustfs"]}

    with live_project(
        "demo", stack="puddle", configure=choose, packages=["phlo-rustfs"]
    ) as project:
        directory = project.directory
        assert yaml.safe_load((directory / "phlo.yaml").read_text())["services"] == {
            "enabled": ["rustfs"]
        }
        assert '"phlo-rustfs",' in (directory / "pyproject.toml").read_text()
        project.add("hasura", "postgrest")
        project.start("hasura", profiles=["api"], build=True, ready_timeout=30)

    calls = commands.phlo_calls()
    assert calls[0][:1] == ["init"] and calls[0][2:] == [
        "--template",
        "basic",
        "--stack",
        "puddle",
    ]
    assert calls[1] == ["services", "init", "--no-dev"]
    added = [call for call in calls if call[:2] == ["services", "add"]]
    assert {name for call in added for name in call} >= {"hasura", "postgrest"}
    started = next(call for call in calls if call[:2] == ["services", "start"])
    assert {"--service", "hasura", "--profile", "api", "--build"} <= set(started)
    assert calls[-1] == ["services", "stop", "--volumes", "--yes"]
    assert not directory.exists()


def test_a_project_without_services_starts_and_stops_nothing(commands: FakeCommands) -> None:
    with live_project("demo", stack="puddle", services=False) as project:
        directory = project.directory
    assert [call[0] for call in commands.phlo_calls()] == ["init"]
    assert not directory.exists()


def test_dev_projects_mount_the_source_tree(commands: FakeCommands) -> None:
    with live_project("dev", dev=True, init_args=["--auth"]) as project:
        assert project.phlo_source is not None
    init = commands.phlo_calls()[1]
    assert init[:3] == ["services", "init", "--auth"]
    assert init[3:5] == ["--dev", "--phlo-source"]


def test_kept_projects_and_extra_certificates(
    commands: FakeCommands, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    certs = tmp_path / "certs"
    certs.mkdir()
    (certs / "proxy.crt").write_text("cert", encoding="utf-8")
    monkeypatch.setenv("PHLO_LIVE_KEEP", "1")
    monkeypatch.setenv("PHLO_LIVE_CA_CERTS", str(certs))

    with live_project("kept") as project:
        directory = project.directory

    assert (directory / ".phlo" / "certs" / "proxy.crt").read_text() == "cert"
    assert not [call for call in commands.phlo_calls() if call[:2] == ["services", "stop"]]


def test_a_failed_start_reports_status_and_troubled_containers(
    commands: FakeCommands, capsys: pytest.CaptureFixture[str]
) -> None:
    commands.fail.add("services start")
    commands.replies["services status"] = "clickhouse  Up (unhealthy)"
    commands.replies["docker ps"] = (
        "demo-clickhouse-1\tUp 2 minutes (unhealthy)\n"
        "demo-postgres-1\tUp 2 minutes (healthy)\n"
        "demo-setup-1\tExited (0) 1 minute ago\n"
        "demo-trino-1\tExited (1) 1 minute ago\n"
    )
    commands.replies["docker logs"] = "listen failed"

    with pytest.raises(LiveCommandError, match="services start"), live_project("bad") as project:
        project.start()

    logged = [call[-1] for call in commands.calls if call[:2] == ["docker", "logs"]]
    assert logged == ["demo-clickhouse-1", "demo-trino-1"]
    report = capsys.readouterr().err
    assert "clickhouse  Up (unhealthy)" in report and "listen failed" in report


def test_host_overrides_only_name_services_the_project_has(
    commands: FakeCommands, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text(
        yaml.safe_dump({"services": {"clickhouse": {"mem_limit": "1g"}, "superset": {}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("PHLO_LIVE_COMPOSE_OVERRIDES", str(overrides))

    with live_project("over") as project:
        compose = project.write(".phlo/docker-compose.yml", "services:\n  clickhouse: {}\n")
        project.start()
        target = project.phlo_dir / "overrides" / "compose.yaml"
        assert yaml.safe_load(target.read_text()) == {
            "services": {"clickhouse": {"mem_limit": "1g"}}
        }
        compose.write_text("services:\n  postgres: {}\n", encoding="utf-8")
        project.start()
        assert not target.exists()


def test_project_helpers_read_ports_secrets_settings_and_logs(commands: FakeCommands) -> None:
    commands.replies["services ports"] = json.dumps(
        {
            "data": [
                {"service": "hasura", "host_port": None, "container_port": 9},
                {"service": "hasura", "host_port": 18080, "container_port": 8080},
            ]
        }
    )
    commands.replies["secrets get"] = "note\ns3cret\n"
    commands.replies["services exec"] = "1\n"
    commands.replies["services logs"] = "ready"

    with live_project("helpers") as project:
        assert project.host_port("hasura") == 18080
        assert project.url("hasura", "/healthz", 8080) == "http://127.0.0.1:18080/healthz"
        with pytest.raises(LookupError):
            project.host_port("hasura", 1)
        assert project.secret("POSTGRES_PASSWORD") == "s3cret"
        project.write(".phlo/overrides/.env", "# note\nPOSTGRES_PORT = 10000\n")
        assert project.setting("POSTGRES_PORT") == "10000"
        assert project.setting("MISSING", "x") == "x"
        with pytest.raises(LookupError):
            project.setting("MISSING")
        assert project.psql("select 1", database="app") == "1\n"
        assert project.logs("hasura") == "readyboom"

    exec_call = next(call for call in commands.phlo_calls() if call[:2] == ["services", "exec"])
    assert exec_call[2:5] == ["--no-tty", "postgres", "--"] and exec_call[-2:] == [
        "select 1",
        "app",
    ]


def test_commands_do_not_inherit_the_callers_stack_or_cloud_credentials(
    commands: FakeCommands, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "mine")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "other")
    LiveProject(directory=tmp_path).phlo("status", env={"EXTRA": "1"})
    assert commands.envs[-1]["EXTRA"] == "1"
    assert not {"AWS_ACCESS_KEY_ID", "COMPOSE_PROJECT_NAME"} & commands.envs[-1].keys()


def test_adding_packages_needs_a_dependency_list(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text("[project]\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="no dependencies list"):
        live._add_dependencies(pyproject, ["phlo-rustfs"])


def test_wait_until_retries_then_gives_the_last_reason() -> None:
    answers = iter([False, AssertionError("not yet"), "ready"])

    def probe() -> Any:
        answer = next(answers)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    assert wait_until(probe, interval=0) == "ready"

    def never() -> bool:
        raise LookupError("no port")

    with pytest.raises(AssertionError, match="waiting for the port.*no port"):
        wait_until(never, timeout=0, interval=0, describe="the port")


def test_free_port_is_not_one_that_outgoing_connections_take() -> None:
    """Such a connection took the port before the service under test could listen."""
    assert all(20000 <= free_port() < 32000 for _ in range(200))


def test_free_port_gives_no_port_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two services of one test got the same port, and the second could not start."""
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "4")
    given = []
    for worker in ("gw0", "gw3"):
        monkeypatch.setenv("PYTEST_XDIST_WORKER", worker)
        given += [free_port() for _ in range(500)]
    assert len(set(given)) == 1000
    assert {port % 4 for port in given[:500]}.isdisjoint(port % 4 for port in given[500:])
