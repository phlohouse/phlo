"""What every command-line test needs."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from copy import deepcopy
from pathlib import Path
from subprocess import CompletedProcess

import click
import pytest
from click.testing import CliRunner

from phlo import installed_packages
from phlo.cli import show
from phlo.cli.commands.services import running
from phlo.cli.contract import _configure
from phlo.config.project_secrets import ProjectSecretsError
from phlo.hostjobs.helper import JOB_ENV
from phlo.orchestrators import selection
from phlo.plugins.discovery.service_manifest import ServiceManifestResolver


@pytest.fixture(autouse=True)
def no_helper_on_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Starting services starts the helper on the host, which would outlive the test."""
    monkeypatch.setenv(JOB_ENV, "a-test")


@pytest.fixture(autouse=True)
def steps_that_take_no_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Commands and steps show their time from half a second on, which a busy machine takes."""
    real = show._Row.took
    monkeypatch.setattr(show._Row, "took", lambda row: None if real(row) is None else 0.0)
    monkeypatch.setattr(show.Work, "took", lambda _work: 0.0)


@pytest.fixture(autouse=True)
def compose_calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Adding and removing services asks the container engine; here none of them answers."""
    calls: list[list[str]] = []

    def no_engine(cmd: list[str], **_kwargs: object) -> CompletedProcess[str]:
        calls.append(list(cmd))
        return CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(running, "run_compose", no_engine)
    return calls


@pytest.fixture(scope="session")
def installed_readings() -> dict[str, object]:
    return {}


@pytest.fixture
def installed_once(monkeypatch: pytest.MonkeyPatch, installed_readings: dict[str, object]) -> None:
    """Read the installed service plugins and distributions once per worker.

    A command reads both again after root conftest forgets them, which is where a file
    with many commands spends its time. What is installed does not change during a run,
    so opt in only where no test changes it, or where one that does replaces these readings.
    """
    resolve = ServiceManifestResolver.resolve_plugin_manifests
    scan = installed_packages.installed_packages

    def manifests(resolver: ServiceManifestResolver):
        # The project's orchestrator decides which of its services run by default.
        try:
            orchestrator = selection.active_orchestrator_name()
        except ProjectSecretsError:
            return resolve(resolver)
        found = f"manifests for {orchestrator}"
        if found not in installed_readings:
            installed_readings[found] = resolve(resolver)
        return deepcopy(installed_readings[found])

    def packages() -> dict[str, str]:
        if "packages" not in installed_readings:
            installed_readings["packages"] = scan()
        return dict(installed_readings["packages"])

    monkeypatch.setattr(ServiceManifestResolver, "resolve_plugin_manifests", manifests)
    monkeypatch.setattr(installed_packages, "installed_packages", packages)


@pytest.fixture
def utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The computer's own time is UTC."""
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "UTC")
        time.tzset()
        yield
    time.tzset()


def brief(output: str) -> str:
    """A `--json` answer with one line for each field that says something."""
    if not output.startswith("{\n"):
        return output
    answer = json.loads(output)
    assert answer.pop("schema_version") == 1
    data = answer.pop("data") or {}
    parts = data.items() if isinstance(data, dict) else enumerate(data)
    fields = [*answer.items(), *((f"data.{key}", value) for key, value in parts)]
    return "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields if value != [])


@pytest.fixture
def shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """Runs a command in a small project and gives all that it printed."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    # How long a step took differs between computers.
    monkeypatch.setattr(show, "seconds", lambda _took: "")

    def run(command: click.Command, *args: str) -> str:
        """The exit status, what went to stdout, then what went to stderr after `! `."""
        _configure(command)  # As the group does that the command is in.
        result = CliRunner().invoke(command, args)
        if result.exception and not isinstance(result.exception, SystemExit):
            raise result.exception  # A crash is not something that a command prints.
        beside = "".join(f"! {line}".rstrip() + "\n" for line in result.stderr.splitlines())
        text = f"[{result.exit_code}]\n{brief(result.stdout)}{beside}"
        return text.replace(str(tmp_path), "PROJECT")

    return run
