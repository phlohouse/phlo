"""``phlo.cli.show``: the look that every command shares."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from typing import Any

import click
import pytest
from click.testing import CliRunner, Result

from phlo.cli import show
from phlo.cli.contract import PhloCommand
from phlo.cli.output import echo_json, user_error
from phlo.hostjobs import steps


def _run(body: Callable[[], Any], *arguments: str) -> Result:
    """Run ``body`` as a phlo command."""

    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    def command(output_json: bool) -> None:
        body()

    return CliRunner().invoke(command, list(arguments))


@pytest.fixture(autouse=True)
def no_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(show, "seconds", lambda _took: "")


@pytest.fixture
def every_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Show quick steps too, which are left out otherwise."""
    monkeypatch.setattr(show._Row, "took", lambda _row: 0.3)


def test_a_result_is_a_line_then_facts_then_commands() -> None:
    said = _run(
        lambda: show.done(
            "Added the web app.",
            {"Web app": "http://localhost:3001", "Also added": None, "Notes": "", "Files": "a\nb"},
            next=[("phlo status", "see what runs"), ("phlo run", "")],
            note="new",
        )
    )
    assert said.output == (
        "✓ Added the web app  new\n"
        "\n"
        "  Web app   http://localhost:3001\n"
        "  Files     a\n"
        "            b\n"
        "\n"
        "  phlo status   see what runs\n"
        "  phlo run\n"
    )


@pytest.mark.usefixtures("every_step")
def test_a_log_gets_a_line_for_each_step_and_the_result_after_them() -> None:
    def body() -> None:
        with show.working("Adding a database"):
            steps.step("Install its package")
            show.detail("$ uv sync")
            steps.step("Start it")
            show.done("Added a database")

    said = _run(body)
    assert said.output == ("Adding a database\n  ✓ Packages\n  ✓ Start it\n\n✓ Added a database\n")


@pytest.mark.usefixtures("every_step")
def test_a_failed_step_stays_with_what_it_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    def body() -> None:
        with show.working("Adding a database"):
            steps.step("Install its package")
            show.detail("no network")
            raise user_error("the package was not installed", run="phlo doctor")

    said = _run(body)
    assert said.exit_code == 1
    assert said.stdout == "Adding a database\n  ✗ Packages\n"
    assert said.stderr == "\n    no network\n\n✗ The package was not installed\n\n  phlo doctor\n"

    monkeypatch.setenv("PHLO_VERBOSE", "1")
    said = _run(body)
    assert said.stdout == "Adding a database\nno network\n  ✗ Packages\n"
    assert said.stderr == "✗ The package was not installed\n\n  phlo doctor\n"


@pytest.mark.usefixtures("every_step")
def test_a_command_that_found_a_failure_did_its_steps() -> None:
    def body() -> None:
        with show.working("Looking"):
            steps.step("Read the tables")
            show.failed("2 tables are broken", {"Tables": "a and b"})
            raise click.exceptions.Exit(1)

    said = _run(body)
    assert said.exit_code == 1
    assert said.stdout == "Looking\n  ✓ Read the tables\n"
    assert said.stderr == "\n✗ 2 tables are broken\n\n  Tables   a and b\n"


def test_a_command_that_another_one_runs_leaves_the_result_to_it() -> None:
    def body() -> None:
        with show.working("Adding a tool"), show.working("Starting"):
            show.done("Everything runs", {"Web app": "http://localhost:3001"})
        show.done("Added a tool")

    assert _run(body).output == "Adding a tool\n✓ Added a tool\n"


def test_json_has_nothing_else_on_standard_output() -> None:
    def body() -> None:
        with show.working("Adding"):
            steps.step("Install its package")
            show.detail("$ uv sync")
            show.done("Added.", {"Port": 1})
            echo_json({"added": 1})

    answer = json.loads(_run(body, "--json").stdout)
    assert (answer["data"], answer["warnings"]) == ({"added": 1}, [])


def test_a_table_leaves_out_an_empty_column_and_puts_numbers_at_the_right() -> None:
    def body() -> None:
        show.table(
            ("Table", "Rows", "Note", "Ready"), [("a", 1200, None, True), ("long name", 7, "")]
        )
        show.facts({"In all": 2})

    assert _run(body).output == (
        "Table       Rows  Ready\na          1,200  yes\nlong name      7  -\n\n  In all   2\n"
    )
    assert _run(lambda: show.table(("Table",), [], empty="No tables.")).output == "No tables.\n"


def test_two_parts_that_both_leave_room_leave_one_empty_line() -> None:
    def body() -> None:
        show.line("one")
        show.line()
        show.line()
        show.line("two")

    assert _run(body).output == "one\n\ntwo\n"


def test_a_wait_is_in_a_log_before_it_is_over() -> None:
    def body() -> None:
        with show.working("Running orders"):
            show.waiting("Earlier runs", "waits for run-1")

    assert _run(body).stderr == "Earlier runs: waits for run-1\n"


def test_an_error_for_someone_elses_stream_has_no_look() -> None:
    kept = io.StringIO()
    show.failure(user_error("it broke", details=["The disk is full."]), file=kept)
    assert kept.getvalue() == "it broke\nThe disk is full.\n"


@pytest.mark.parametrize(
    ("moment", "said"),
    [
        (None, "-"),
        ("", "-"),
        ("last week", "last week"),
        ("2026-12-31T14:05:59+00:00", "2026-12-31 14:05"),
        ("2026-12-31T14:05:59", "2026-12-31 14:05"),
        (0, "1970-01-01 00:00"),
    ],
)
def test_a_moment_has_no_seconds_and_no_zone(
    monkeypatch: pytest.MonkeyPatch, moment: str | float | None, said: str
) -> None:
    import time

    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    assert show.minute(moment) == said


@pytest.mark.parametrize(
    ("items", "said"),
    [([], ""), (["a"], "a"), (["a", "b"], "a and b"), (["a", "b", "c"], "a, b and c")],
)
def test_names_in_words(items: list[str], said: str) -> None:
    assert show.names(items) == said


def test_a_terminal_gets_long_text_below_its_own_beginning(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setenv("COLUMNS", "50")
    long = "it reads tables only through a SQL server that it knows"
    show.table(("Tool", "Through"), [("looker", long)])
    show.line(long, symbol="·")
    assert click.unstyle(capsys.readouterr().out) == (
        "Tool    Through\n"
        "looker  it reads tables only through a SQL server\n"
        "        that it knows\n"
        "  · it reads tables only through a SQL server that\n"
        "    it knows\n"
    )


@pytest.mark.usefixtures("every_step")
def test_an_image_that_did_not_build_says_what_broke_it() -> None:
    def body() -> None:
        with show.working("Starting"):
            steps.step("Build the images")
            for text in ("#8 0.1 a", "------", " > [web 2/3] RUN uv sync:", "0.3 no such package"):
                show.detail(text)
            show.detail("------\nDockerfile:9\n" + "  9 | >>> RUN uv sync\n" * 20)
            raise user_error("docker could not start the services")

    assert _run(body).stderr == (
        "\n    0.3 no such package\n\n✗ docker could not start the services\n"
    )


def test_what_is_printed_above_the_steps_stays(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(show, "_draws", lambda: True)
    monkeypatch.setenv("TTY_COMPATIBLE", "1")
    with show.working("Putting v2 live"):
        steps.step("Check it")
        show.line("Put v2 live?")
        capsys.readouterr()
        with show.paused():
            pass
        drawn = capsys.readouterr().out
    # It takes the steps away, and draws them again without going up a line first.
    assert "\x1b[1A" in drawn.partition("\x1b[?25h")[2]
    assert "\x1b[1A" not in drawn.partition("\x1b[?25l")[2].partition("Putting")[0]


@pytest.mark.usefixtures("every_step")
def test_a_container_that_stops_and_is_removed_is_one_line() -> None:
    def body() -> None:
        with show.working("Restarting"):
            steps.step("Stop the services")
            for state in ("stopping", "stopped", "stopping", "stopped"):
                steps.service("notes", state)
            steps.service("store", "stopping")
            steps.service("store", "stopped")
        show.done("Restarted.")

    assert _run(body).output.count("✓ notes") == 1
