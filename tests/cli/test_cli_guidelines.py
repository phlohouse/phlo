"""Rules every installed command keeps, checked across the whole command tree.

Help works for every command, with ``-h`` or ``--help``, and changes nothing on
disk. A group run alone shows its help and succeeds. Unknown options are usage
errors (exit 2). Nothing prompts without a terminal or in CI: it fails with
exit 2 and names the option to pass instead. Cancelling exits 130.
"""

from __future__ import annotations

import ast
import inspect
import json
import re
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from phlo.cli.contract import (
    CANCELLED_EXIT_CODE,
    GLOBAL_OPTION_NAMES,
    GLOBAL_OPTIONS_POINTER,
    PhloCommand,
    PhloGroup,
    passes_options_through,
)
from phlo.cli.main import cli
from phlo.cli.output import confirm_action, is_interactive, prompt_value


def _envelope(result):
    """The JSON document a run printed: the result on stdout, or the error on stderr."""
    return json.loads(result.stdout or result.stderr)


def _command_paths() -> list[tuple[tuple[str, ...], click.Command]]:
    cli.materialize_commands()
    found: list[tuple[tuple[str, ...], click.Command]] = []

    def walk(path: tuple[str, ...], command: click.Command) -> None:
        found.append((path, command))
        if isinstance(command, click.Group):
            with click.Context(command) as ctx:
                for name in command.list_commands(ctx):
                    child = command.get_command(ctx, name)
                    if child is not None and not child.hidden:
                        walk((*path, name), child)

    walk((), cli)
    return found


COMMANDS = _command_paths()
IDS = [" ".join(path) or "phlo" for path, _ in COMMANDS]


def _passes_through(command: click.Command) -> bool:
    """Wrapped tools (trino, psql, mc) own their own options."""
    return passes_options_through(command)


def _files_under(root: Path) -> set[str]:
    return {str(path.relative_to(root)) for path in root.rglob("*")}


@pytest.mark.parametrize(("path", "command"), COMMANDS, ids=IDS)
def test_help_works_with_both_spellings_and_writes_nothing(
    path: tuple[str, ...], command: click.Command, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    flags = ("--help",) if _passes_through(command) else ("--help", "-h")
    for flag in flags:
        result = runner.invoke(cli, [*path, flag], catch_exceptions=False)
        assert result.exit_code == 0, result.output
        assert result.stdout.startswith("Usage:"), result.output
        assert "```" not in result.stdout
    assert _files_under(tmp_path) == set()


@pytest.mark.parametrize(
    ("path", "command"),
    [(p, c) for p, c in COMMANDS if isinstance(c, click.Group) and c.no_args_is_help],
    ids=[
        i
        for i, (_, c) in zip(IDS, COMMANDS, strict=True)
        if isinstance(c, click.Group) and c.no_args_is_help
    ],
)
def test_group_without_a_command_shows_help_and_succeeds(
    path: tuple[str, ...], command: click.Command, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, list(path))
    assert result.exit_code == 0, result.output
    assert "Usage:" in result.stdout
    as_json = CliRunner().invoke(cli, ["--json", *path])
    assert as_json.exit_code == 0, as_json.output
    assert json.loads(as_json.stdout)["data"]["help"].startswith("Usage:")


@pytest.mark.parametrize(
    ("path", "command"),
    [(p, c) for p, c in COMMANDS if not isinstance(c, click.Group) and not _passes_through(c)],
    ids=[
        i
        for i, (_, c) in zip(IDS, COMMANDS, strict=True)
        if not isinstance(c, click.Group) and not _passes_through(c)
    ],
)
def test_unknown_option_is_a_usage_error(
    path: tuple[str, ...], command: click.Command, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, [*path, "--no-such-option"])
    assert result.exit_code == 2, result.output
    assert "--no-such-option" in result.stderr


def test_wrapped_tools_keep_their_own_dash_h() -> None:
    wrapped = [c for _, c in COMMANDS if not isinstance(c, click.Group) and _passes_through(c)]
    assert wrapped, "expected pass-through commands such as postgres or trino"
    for command in wrapped:
        with click.Context(command, parent=click.Context(cli)) as ctx:
            assert "-h" not in ctx.help_option_names, command.name


def test_wrapped_tool_receives_dash_h() -> None:
    received: list[tuple[str, ...]] = []

    @click.command(context_settings={"ignore_unknown_options": True})
    @click.argument("args", nargs=-1, type=click.UNPROCESSED)
    def tool(args: tuple[str, ...]) -> None:
        received.append(args)

    @click.group(cls=PhloGroup, context_settings={"help_option_names": ["-h", "--help"]})
    def root() -> None:
        pass

    root.add_command(tool)
    result = CliRunner().invoke(root, ["tool", "-h", "db.internal"])
    assert result.exit_code == 0, result.output
    assert received == [("-h", "db.internal")]


def test_root_help_groups_commands_and_never_cuts_summaries(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "Start and check a project:" in result.stdout
    assert "Run the stack:" in result.stdout
    commands_part = result.stdout.split("Start and check a project:", 1)[1]
    assert "..." not in commands_part


def test_help_command_matches_help_option(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert (
        runner.invoke(cli, ["help", "services", "start"]).stdout
        == runner.invoke(cli, ["services", "start", "--help"]).stdout
    )
    unknown = runner.invoke(cli, ["help", "services", "nope"])
    assert unknown.exit_code == 2
    assert "Unknown command nope for phlo services" in unknown.stderr


def test_examples_keep_one_command_per_line() -> None:
    @click.command(cls=PhloCommand)
    def command() -> None:
        """Do a thing.

        Examples:
            phlo thing --one
            phlo thing --two
        """

    result = CliRunner().invoke(command, ["--help"])
    assert "    phlo thing --one\n" in result.stdout
    assert "    phlo thing --two\n" in result.stdout


@pytest.mark.parametrize("ci", ["1", "true"])
def test_ci_is_never_interactive(monkeypatch, ci: str) -> None:
    monkeypatch.setenv("CI", ci)
    with click.Context(click.Command("x")):
        assert is_interactive() is False


def test_confirmation_without_terminal_is_missing_input() -> None:
    @click.command(cls=PhloCommand)
    @click.option("--yes", is_flag=True)
    def command(yes: bool) -> None:
        confirm_action("Delete it?", yes=yes, abort=True)
        click.echo("deleted")

    runner = CliRunner()
    refused = runner.invoke(command, [])
    assert refused.exit_code == 2
    assert "--yes" in refused.stderr
    assert runner.invoke(command, ["--yes"]).stdout == "deleted\n"


def test_prompt_without_terminal_names_the_option() -> None:
    @click.command(cls=PhloCommand)
    def command() -> None:
        prompt_value("Name", how="--name", action="create the thing")

    result = CliRunner().invoke(command, [])
    assert result.exit_code == 2
    assert "Can't create the thing without --name in non-interactive mode." in result.stderr


def test_cancelling_exits_130(monkeypatch) -> None:
    @click.group(cls=PhloGroup)
    def root() -> None:
        pass

    @root.command()
    @click.option("--json", "output_json", is_flag=True)
    def stop(output_json: bool) -> None:
        raise click.Abort()

    result = CliRunner().invoke(root, ["stop"])
    assert result.exit_code == CANCELLED_EXIT_CODE
    assert "Cancelled." in result.stderr
    machine = CliRunner().invoke(root, ["--json", "stop"])
    assert machine.exit_code == CANCELLED_EXIT_CODE


def test_secrets_rotate_json_still_needs_yes(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from phlo import secret_rotation
    from phlo.cli.commands import secrets as secrets_cli

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    plan = SimpleNamespace(blockers=[], refused=[], rotating=["POSTGRES_PASSWORD"], as_dict=dict)
    rotated = []
    monkeypatch.setattr(secret_rotation, "plan_rotation", lambda root, names: plan)
    monkeypatch.setattr(secrets_cli, "_block_on_native_services", lambda root, p: p)
    monkeypatch.setattr(secret_rotation, "rotate", lambda *a, **k: rotated.append(a))
    result = CliRunner().invoke(cli, ["secrets", "rotate", "--json"])
    assert result.exit_code == 2, result.output
    assert '"confirmation_required"' in result.stderr
    assert result.stdout == ""
    assert rotated == []


def test_secrets_set_without_a_value_does_not_prompt(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    result = CliRunner().invoke(cli, ["secrets", "set", "API_TOKEN"])
    assert result.exit_code == 2, result.output
    assert "VALUE or --stdin" in result.stderr


def test_no_option_prompts_while_parsing() -> None:
    """Click's ``prompt=`` asks before the command can check for a terminal."""
    prompting = [
        f"{' '.join(path) or 'phlo'} {param.opts[0]}"
        for path, command in COMMANDS
        for param in command.params
        if isinstance(param, click.Option) and param.prompt
    ]
    assert prompting == []


def test_every_command_takes_the_global_options() -> None:
    """``--no-color`` and ``--non-interactive`` work after any command, not only before it."""
    missing = [
        f"{' '.join(path) or 'phlo'} {name}"
        for path, command in COMMANDS
        if not _passes_through(command)
        for name in GLOBAL_OPTION_NAMES
        if not any(name in param.opts for param in command.params)
    ]
    assert missing == []


def test_non_interactive_after_the_command_turns_prompts_off() -> None:
    seen: list[bool] = []

    @click.command("drop")
    def drop() -> None:
        seen.append(bool(click.get_current_context().meta.get("phlo_non_interactive")))

    group = PhloGroup("demo")
    group.add_command(drop)
    result = CliRunner().invoke(group, ["drop", "--non-interactive"])
    assert result.exit_code == 0, result.output
    assert seen == [True]


def test_no_color_after_the_command_turns_colour_off(monkeypatch) -> None:
    seen: list[bool | None] = []

    @click.command("paint")
    @click.pass_context
    def paint(ctx: click.Context) -> None:
        seen.append(ctx.color)

    group = PhloGroup("demo")
    group.add_command(paint)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("CLICOLOR", raising=False)
    result = CliRunner().invoke(group, ["paint", "--no-color"], color=True)
    assert result.exit_code == 0, result.output
    assert seen == [False]


def test_help_points_to_root_for_global_options() -> None:
    root = CliRunner().invoke(cli, ["--help"])
    assert "Global Options:\n" in root.output
    leaf = CliRunner().invoke(cli, ["services", "list", "--help"])
    assert leaf.output.rstrip().endswith(GLOBAL_OPTIONS_POINTER)
    assert "--non-interactive" not in leaf.output


_REPO_ROOT = Path(__file__).resolve().parents[2]
_RECOVERY_COMMAND = re.compile(r"`phlo [^`]+`|Run:? `?phlo |run `?phlo ")


def _raw_click_errors() -> list[tuple[str, str]]:
    """Return every ``click.ClickException(...)`` written in phlo's source, with its text."""
    roots = [_REPO_ROOT / "src" / "phlo", *sorted((_REPO_ROOT / "packages").glob("*/src"))]
    found = []
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            if "ClickException(" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "ClickException"
                ):
                    where = f"{path.relative_to(_REPO_ROOT)}:{node.lineno}"
                    found.append((where, ast.get_source_segment(source, node) or ""))
    return found


def test_errors_that_name_a_recovery_command_carry_it() -> None:
    """A recovery command in the prose belongs in ``user_error(run=...)``.

    That puts it in the ``Run:`` line people read and in ``next_steps`` for
    ``--json`` callers; a raw ClickException gives agents nothing to run.
    """
    raw = [where for where, text in _raw_click_errors() if _RECOVERY_COMMAND.search(text)]
    assert raw == []


def test_error_text_does_not_repeat_click_prefix() -> None:
    """Click already prints ``Error: `` before the message."""
    doubled = [where for where, text in _raw_click_errors() if re.search(r'f?"Error: ', text)]
    assert doubled == []


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_workflow_create_names_missing_options_without_a_terminal(
    tmp_path, monkeypatch, extra: list[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["workflow", "create", *extra, "--table", "events"])
    assert result.exit_code == 2, result.output
    assert "--domain and --unique-key" in result.stderr + result.output
    assert not (tmp_path / "workflows").exists()


DESTRUCTIVE = [
    ("secrets", "unset"),
    ("secrets", "recipients", "remove"),
    ("secrets", "rotate"),
    ("branch", "delete"),
    ("services", "remove"),
    ("services", "reset"),
    ("services", "stop"),
    ("wap", "discard"),
    ("migrate", "schema", "apply"),
]


@pytest.mark.parametrize("path", DESTRUCTIVE, ids=[" ".join(p) for p in DESTRUCTIVE])
def test_destructive_commands_ask_first_and_take_yes(path: tuple[str, ...]) -> None:
    command = dict(COMMANDS)[path]
    assert any("--yes" in getattr(param, "opts", []) for param in command.params), path


def test_secrets_recipients_remove_needs_yes_without_a_terminal(monkeypatch, tmp_path) -> None:
    from phlo.config import project_secrets as store

    removed: list[str] = []
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    monkeypatch.setattr(store, "remove_recipient", lambda _dir, key: removed.append(key))
    refused = CliRunner().invoke(cli, ["secrets", "recipients", "remove", "age1abc"])
    assert refused.exit_code == 2, refused.output
    assert "whoever holds only that key" in refused.stderr
    assert removed == []
    approved = CliRunner().invoke(cli, ["secrets", "recipients", "remove", "age1abc", "--yes"])
    assert approved.exit_code == 0, approved.output
    assert removed == ["age1abc"]


def test_a_commands_own_no_color_also_turns_click_colour_off(monkeypatch) -> None:
    seen: list[bool | None] = []

    @click.command("paint")
    @click.option("--no-color", is_flag=True)
    @click.pass_context
    def paint(ctx: click.Context, no_color: bool) -> None:
        seen.append(ctx.color)

    group = PhloGroup("demo")
    group.add_command(paint)
    # --no-color writes NO_COLOR for child tools; keep it out of later tests.
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("CLICOLOR", raising=False)
    result = CliRunner().invoke(group, ["paint", "--no-color"], color=True)
    assert result.exit_code == 0, result.output
    assert seen == [False]


def test_wap_discard_asks_before_recording(monkeypatch, tmp_path) -> None:
    import phlo.wap_discard as wap_discard

    recorded: list[str] = []

    def fake_request(_root, run_id, *, actor, reason=None, approve=None):
        if approve is not None:
            approve()
        recorded.append(run_id)
        return {"run_id": run_id, "actor": actor}

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(wap_discard, "request_discard", fake_request)
    refused = CliRunner().invoke(cli, ["wap", "discard", "run-1"])
    assert refused.exit_code == 2, refused.output
    assert "cannot be undone" in refused.stderr
    assert recorded == []
    approved = CliRunner().invoke(cli, ["wap", "discard", "run-1", "--yes"])
    assert approved.exit_code == 0, approved.output
    assert recorded == ["run-1"]


def test_stopping_with_volumes_asks_first(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    refused = runner.invoke(cli, ["services", "stop", "--volumes"])
    assert refused.exit_code == 2, refused.output
    assert "cannot be undone" in refused.stderr
    profile = runner.invoke(cli, ["services", "stop", "--volumes", "--profile", "observability"])
    assert profile.exit_code == 2
    assert "the default services and the observability profile services" in profile.stderr
    assert "all of the project's data volumes" in profile.stderr
    one = runner.invoke(cli, ["services", "stop", "--volumes", "--service", "postgres", "--yes"])
    assert one.exit_code == 2
    assert "phlo services reset --service postgres" in one.stderr


def test_running_outside_a_project_writes_no_log_files(tmp_path, monkeypatch) -> None:
    from phlo.logging import LoggingSettings, get_logger, setup_logging

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    setup_logging(
        LoggingSettings(log_file_template=".phlo/logs/{YMD}.log", router_enabled=False),
        force=True,
    )
    get_logger("phlo.tests.guidelines").warning("outside_project")
    assert not (tmp_path / ".phlo").exists()
    assert list(tmp_path.iterdir()) == []


def test_only_an_unavailable_settings_store_says_start_the_stack() -> None:
    from phlo.cli.main import _is_settings_store_unavailable
    from phlo.plugins.observatory_settings import (
        StorageCorruptionError,
        StorageUnavailableError,
    )

    assert _is_settings_store_unavailable(StorageUnavailableError("down"))
    assert not _is_settings_store_unavailable(StorageCorruptionError("bad value"))


_CHILD_ERROR = (
    '{"data": null, "errors": ["boom"], "exit_code": 1, "next_steps": [], '
    '"reason_code": "child_failed", "schema_version": 1, "status": "error", "warnings": []}'
)


def test_retention_relays_a_failed_child_error_document(monkeypatch) -> None:
    import subprocess
    from types import SimpleNamespace

    def run(command, check, stdout, stderr, text):
        assert stderr == subprocess.PIPE
        return subprocess.CompletedProcess(command, 1, stdout="", stderr=_CHILD_ERROR + "\n")

    monkeypatch.setattr("phlo.cli.commands.retention.subprocess.run", run)
    monkeypatch.setattr("phlo.cli.commands.services.utils.ensure_phlo_dir", lambda: Path())
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.compose_base_cmd", lambda **_: ["docker", "compose"]
    )
    monkeypatch.setattr("phlo.cli.infrastructure.utils.get_project_name", lambda: "p")
    monkeypatch.setattr("phlo.cli.infrastructure.compose.host_identity_exec_args", lambda s: [])
    monkeypatch.setattr(
        "phlo.orchestrators.selection.get_active_orchestrator",
        lambda: SimpleNamespace(exec_service_name=lambda: "dagster"),
    )
    monkeypatch.setattr("phlo.plugins.compose.secret_env.with_secret_env", lambda child: child)

    result = CliRunner().invoke(cli, ["retention", "run", "--json"])

    assert result.exit_code == 1, result.output
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1, result.stderr
    assert json.loads(lines[0])["reason_code"] == "child_failed"


def test_upgrade_relaunch_relays_a_failed_child_error_document(capsys) -> None:
    import os
    import sys

    from phlo.cli.commands.upgrade import _forward

    child = f"import sys; sys.stderr.write('Going on\\n' + {_CHILD_ERROR + chr(10)!r}); sys.exit(1)"

    assert _forward([sys.executable, "-c", child], dict(os.environ)) == 1

    printed = capsys.readouterr()
    # The child's error document becomes this command's result, for the JSON boundary.
    assert json.loads(printed.out)["reason_code"] == "child_failed"
    # What it said on the way is passed on beside it.
    assert printed.err == "Going on\n"


@pytest.mark.parametrize("child_code", [0, 1])
def test_semantic_query_relays_its_service_childs_json_result(monkeypatch, child_code) -> None:
    import subprocess

    from phlo.cli.commands import _query_client as query_client

    success = (
        '{"data": {"rows": []}, "errors": [], "exit_code": 0, "next_steps": [], '
        '"reason_code": null, "schema_version": 1, "status": "success", "warnings": []}'
    )

    def run(command, check, capture_output, text):
        assert capture_output
        if child_code:
            return subprocess.CompletedProcess(command, 1, stdout="", stderr=_CHILD_ERROR + "\n")
        return subprocess.CompletedProcess(command, 0, stdout=success + "\n", stderr="")

    monkeypatch.setattr(query_client.subprocess, "run", run)
    monkeypatch.setattr("phlo.cli.commands.services.utils.ensure_phlo_dir", lambda: Path())
    monkeypatch.setattr(query_client, "query_client_service", lambda _dir: "dagster")
    monkeypatch.setattr(
        "phlo.cli.infrastructure.compose.compose_base_cmd", lambda **_: ["docker", "compose"]
    )
    monkeypatch.setattr("phlo.cli.infrastructure.utils.get_project_name", lambda: "p")
    monkeypatch.setattr("phlo.cli.infrastructure.compose.host_identity_exec_args", lambda s: [])
    monkeypatch.setattr("phlo.plugins.compose.secret_env.with_secret_env", lambda child: child)

    result = CliRunner().invoke(cli, ["semantic", "query", "--metric", "revenue", "--json"])

    assert result.exit_code == child_code, result.output
    if child_code:
        assert result.stdout == ""
        lines = result.stderr.strip().splitlines()
        assert len(lines) == 1, result.stderr
        assert json.loads(lines[0])["reason_code"] == "child_failed"
    else:
        assert json.loads(result.stdout)["data"] == {"rows": []}


def test_forwarded_error_document_survives_whitespace_on_stdout(capsys) -> None:
    from phlo.cli.output import echo_forwarded_json

    echo_forwarded_json("\n", "a warning\n" + _CHILD_ERROR + "\n")
    printed = capsys.readouterr()
    assert json.loads(printed.out)["reason_code"] == "child_failed"
    assert printed.err == "a warning\n"


def test_every_command_takes_json_unless_it_hands_options_on() -> None:
    """``--json`` works after any command, as an answer on stdout and nothing on stderr."""
    missing = [
        " ".join(path)
        for path, command in COMMANDS
        if not _passes_through(command)
        and not any("--json" in param.opts for param in command.params)
    ]
    assert missing == []


def test_json_is_never_a_format_choice() -> None:
    """One way to ask for machine output: ``--json``, not ``--format json``."""
    formats = [
        " ".join(path)
        for path, command in COMMANDS
        for param in command.params
        if "--format" in param.opts
        and isinstance(param.type, click.Choice)
        and "json" in param.type.choices
        and not _writes_a_file(command)
    ]
    assert formats == []


def _writes_a_file(command: click.Command) -> bool:
    """Exporters choose a file format with ``--format``; JSON there is not the CLI's own output."""
    return any("--output" in param.opts for param in command.params)


def test_commands_without_a_json_result_are_the_streaming_ones() -> None:
    from phlo.cli.contract import NO_JSON_ATTRIBUTE

    refusing = sorted(
        " ".join(path) for path, command in COMMANDS if getattr(command, NO_JSON_ATTRIBUTE, None)
    )
    assert refusing == ["dev", "mcp serve", "monitor"]


@pytest.mark.parametrize("argv", [["alerts", "list"], ["alerts", "status"]])
def test_json_answer_is_one_document_on_stdout_and_stderr_stays_empty(
    argv: list[str], tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    for flags in (["--json"],):
        result = CliRunner().invoke(cli, [*argv, *flags])
        document = json.loads(result.stdout)
        assert document["schema_version"] == 1
        assert result.stderr == ""


def test_the_export_evidence_examples_pass_every_required_option() -> None:
    """Each example can be pasted as it stands."""
    from phlo.cli.commands.compliance import compliance_group

    command = compliance_group.commands["export-evidence"]
    examples = [
        line.split()[3:]
        for line in inspect.getdoc(command.callback).splitlines()
        if line.strip().startswith("phlo compliance export-evidence")
    ]

    assert len(examples) == 2
    for example in examples:
        command.make_context("export-evidence", example)
