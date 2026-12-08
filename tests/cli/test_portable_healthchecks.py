"""Rendered healthchecks must survive Podman's Docker-compatible API.

Podman (4.9, through docker-compose as its compose provider) splits exec-form
healthcheck arguments on whitespace, so a ``CMD`` test with an inline script
never passes there. The generator renders such tests as ``CMD-SHELL``.
"""

from __future__ import annotations

import re
import shlex
import subprocess

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.main import cli
from phlo.plugins.compose.generator import _make_healthcheck_portable


def test_exec_form_with_whitespace_becomes_an_equivalent_shell_command() -> None:
    script = 'import sys\nraise SystemExit(sys.argv[1] != "host:4000")\n'
    config = {"healthcheck": {"test": ["CMD", "python", "-c", script, "host:4000"]}}

    _make_healthcheck_portable(config)

    kind, command = config["healthcheck"]["test"]
    assert kind == "CMD-SHELL"
    assert shlex.split(command) == ["python", "-c", script, "host:4000"]
    assert subprocess.run(["sh", "-c", command.replace("python", "python3", 1)]).returncode == 0


@pytest.mark.parametrize(
    "test",
    [
        ["CMD", "pg_isready", "-U", "phlo"],
        ["CMD-SHELL", "curl -f http://localhost:8080/ || exit 1"],
        ["NONE"],
    ],
)
def test_portable_healthchecks_are_left_alone(test: list[str]) -> None:
    config = {"healthcheck": {"test": list(test)}}

    _make_healthcheck_portable(config)

    assert config["healthcheck"]["test"] == test


def test_rendered_stack_has_no_whitespace_in_exec_form_healthchecks(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: library\n", encoding="utf-8")
    result = CliRunner().invoke(cli, ["services", "init", "--no-dev", "--force"])
    assert result.exit_code == 0, result.output

    services = yaml.safe_load((tmp_path / ".phlo" / "docker-compose.yml").read_text())["services"]
    offenders = {
        name: service["healthcheck"]["test"]
        for name, service in services.items()
        if isinstance(service.get("healthcheck"), dict)
        and service["healthcheck"].get("test", [None])[0] == "CMD"
        and any(re.search(r"\s", str(arg)) for arg in service["healthcheck"]["test"][1:])
    }
    assert offenders == {}
    assert services["dagster-code"]["healthcheck"]["test"][0] == "CMD-SHELL"
