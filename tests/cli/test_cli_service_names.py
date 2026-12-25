"""Plain service names count the same as ``--service``."""

from __future__ import annotations

import click
import pytest
from click.testing import CliRunner

from phlo.cli.commands.services.common import parse_service_args, service_names
from phlo.cli.commands.services.reset import reset_cmd
from phlo.cli.commands.services.restart import restart_cmd
from phlo.cli.commands.services.start import start_cmd
from phlo.cli.commands.services.status import status_cmd
from phlo.cli.commands.services.stop import stop_cmd


@pytest.mark.parametrize(
    "typed",
    [["postgres", "minio"], ["--service", "postgres,minio"], ["postgres", "--service", "minio"]],
)
def test_names_and_options_say_the_same(typed: list[str]) -> None:
    @click.command()
    @service_names("Only these")
    def command(service: tuple[str, ...]) -> None:
        click.echo(" ".join(parse_service_args(service)))

    assert CliRunner().invoke(command, typed).output == "postgres minio\n"


@pytest.mark.parametrize("command", [start_cmd, stop_cmd, restart_cmd, status_cmd, reset_cmd])
def test_every_command_about_services_takes_plain_names(command: click.Command) -> None:
    assert "names" in [parameter.name for parameter in command.params]
