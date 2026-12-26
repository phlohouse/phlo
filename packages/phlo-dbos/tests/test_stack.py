"""Commands typed on the host run in the stack's ``dbos-worker`` container when it is enabled."""

from __future__ import annotations

import json
import os
import subprocess
import time
from importlib.resources import files
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from phlo_dbos import cli, stack
from phlo_dbos.adapter import DbosOrchestratorAdapter
from phlo_dbos.plugin import DbosWorkerServicePlugin


@pytest.fixture
def worker(shop, monkeypatch, tmp_path):
    """A project with the service on; keeps the commands Docker was asked to run."""
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nservices:\n  dbos-worker:\n    enabled: true\n", encoding="utf-8"
    )
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    (tmp_path / ".phlo" / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    monkeypatch.delenv(stack.IN_WORKER_ENV, raising=False)
    state = {
        "running": "postgres\ndbos-worker\n",
        "code": 0,
        "stdout": None,
        "asked": [],
        "installs": 0,
    }

    def ps(command, **_options):
        if stack.READY_FILE in command:
            state["installs"] -= 1
            return subprocess.CompletedProcess(command, int(state["installs"] >= 0), "", "")
        return subprocess.CompletedProcess(command, 0, stdout=state["running"], stderr="")

    def run_linked(command, **options):
        state["options"] = options
        state["asked"].append(command[command.index("phlo") :] if "phlo" in command else command)
        state["command"] = command
        return subprocess.CompletedProcess(command, state["code"], stdout=state["stdout"])

    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.compose_base_cmd", lambda **_: ["docker", "compose"]
    )
    monkeypatch.setattr(stack.subprocess, "run", ps)
    clock = SimpleNamespace(monotonic=time.monotonic, sleep=lambda _seconds: None)
    monkeypatch.setattr(stack, "time", clock)
    monkeypatch.setattr("phlo.cli.launcher_link.run_linked", run_linked)
    # Shows what the shell wrapper around the command would run.
    monkeypatch.setattr("phlo.plugins.compose.secret_env.with_secret_env", lambda command: command)
    return state


def _phlo(command, *arguments):
    return CliRunner().invoke(command, list(arguments))


def test_a_command_is_repeated_in_the_container(worker):
    result = _phlo(
        cli.materialize, "a+", "--partition", "2026-01-01", "--tag", "x=1", "--tag", "y=2", "--wait"
    )
    assert result.exit_code == 0, result.output
    [asked] = worker["asked"]
    assert asked[:2] == ["phlo", "materialize"] and asked[-2:] == ["--", "a+"]
    assert {"--partition=2026-01-01", "--tag=x=1", "--tag=y=2", "--wait"} <= set(asked)
    assert "-T" in worker["command"] and "dbos-worker" in worker["command"]


def test_a_worker_that_is_a_process_here_gets_the_command_too(worker, tmp_path):
    """Regression: with ``--native`` phlo said that the worker is not available."""
    (tmp_path / ".phlo" / "native-processes.json").write_text(
        json.dumps({"dbos-worker": {"pid": os.getpid()}}), encoding="utf-8"
    )
    worker["running"] = ""
    result = _phlo(cli.materialize, "orders", "--partition", "2026-12-01")
    assert result.exit_code == 0, result.output
    assert worker["asked"][0][:3] == ["phlo", "materialize", "--partition=2026-12-01"]
    assert "docker" not in worker["command"]
    assert worker["options"]["env"]["PHLO_STOP_WITH_LAUNCHER"] == "1"


def test_the_exit_code_and_the_json_answer_come_back(worker):
    worker["code"] = 3
    assert _phlo(cli.materialize, "a").exit_code == 3
    worker.update(code=0, stdout='{"assets": []}\n')
    result = _phlo(cli.status, "--json")
    assert json.loads(result.stdout)["data"] == {"assets": []}


def test_a_stopped_stack_is_named(worker):
    worker["running"] = "postgres\n"
    result = _phlo(cli.materialize, "a")
    assert result.exit_code != 0 and worker["asked"] == []
    assert "dbos-worker" in f"{result.output}{result.exception}"


def test_a_command_waits_until_the_container_installed_the_project(worker, monkeypatch):
    worker["installs"] = 3
    result = _phlo(cli.materialize, "a")
    assert result.exit_code == 0 and len(worker["asked"]) == 1
    assert result.stderr.count("Waiting for dbos-worker") == 1
    worker["installs"] = 3
    monkeypatch.setattr(stack, "READY_WITHIN_SECONDS", -1)
    assert _phlo(cli.materialize, "a").exit_code != 0 and len(worker["asked"]) == 1


def test_in_the_container_the_command_runs_there(worker, monkeypatch):
    assert stack.handed_to_worker()
    assert DbosOrchestratorAdapter().exec_service_name() == "dbos-worker"
    monkeypatch.setenv(stack.IN_WORKER_ENV, "true")
    assert not stack.handed_to_worker()
    # ``services start --native`` runs the same service as a process, which says so too.
    manifest = yaml.safe_load(files("phlo_dbos").joinpath("service.yaml").read_text())
    assert manifest["dev"]["environment"][stack.IN_WORKER_ENV] == "true"


def test_without_the_service_nothing_is_handed_over(shop):
    assert stack.worker_service() is None and not stack.handed_to_worker()


def test_the_service_is_off_until_a_project_enables_it():
    service = DbosWorkerServicePlugin().service_definition
    service = service if isinstance(service, dict) else yaml.safe_load(service)
    assert service["name"] == "dbos-worker" and service["default"] is False
    assert service["orchestrator"] == "dbos"


def test_a_worker_beside_the_project_leaves_commands_where_they_are(worker, tmp_path):
    """Without containers `phlo materialize` runs here, whether or not the worker is up."""
    with (tmp_path / "phlo.yaml").open("a", encoding="utf-8") as settings:
        settings.write("infrastructure:\n  container_backend: none\n")
    assert stack.worker_service() is None and not stack.handed_to_worker()
