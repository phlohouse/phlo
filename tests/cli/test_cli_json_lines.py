"""A --json run that someone follows says how it goes as it goes."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from phlo.hostjobs.lines import JSON_LINES_ENV

_COMMAND = """
import click, os
from phlo.cli.contract import PhloCommand, PhloGroup

@click.group(cls=PhloGroup)
def tool(): pass

@tool.command("work", cls=PhloCommand)
@click.option("--json", "output_json", is_flag=True)
def work(output_json):
    click.echo("starting")
    click.echo("halfway", err=True)
    click.echo('{"data": {"asked": "%s"}, "warnings": [], "errors": []}' % os.environ.get("NAME"))

tool()
""".replace("NAME", JSON_LINES_ENV)


def _run(**env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", _COMMAND, "work", "--json"],
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        check=True,
    )


def test_what_a_run_says_is_in_its_result_unless_someone_follows_it() -> None:
    alone = _run()
    assert "halfway" in json.loads(alone.stdout)["warnings"]
    assert "halfway" not in alone.stderr

    followed = _run(**{JSON_LINES_ENV: "1"})
    answer = json.loads(followed.stdout)
    assert answer["warnings"] == []
    assert "starting" in followed.stderr and "halfway" in followed.stderr
    # The runs it starts answer as they always do.
    assert answer["data"]["asked"] == "None"
