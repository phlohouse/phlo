"""Behavioural contracts for agent output and native terminal/pipe invocations.

Exercise the actual Click boundary, including parse errors before callbacks and
passthrough arguments. The tests assert that unsupported JSON requests cannot
execute work and that machine consumers never need to parse human diagnostics.
"""

import json

import click
from click.testing import CliRunner

from phlo.cli.contract import PhloCommand, PhloGroup, refuses_json
from phlo.cli.output import json_envelope, user_error


def _envelope(result):
    """The JSON document a run printed: the result on stdout, or the error on stderr.

    A failure's error document is the last line of stderr.
    """
    return json.loads(result.stdout or result.stderr.strip().splitlines()[-1])


def test_machine_parse_error_is_one_json_document():
    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    @click.option("--count", type=int)
    def command(output_json, count):
        raise AssertionError("Must not execute on invalid input")

    result = CliRunner().invoke(command, ["--count", "bad", "--json"])
    payload = _envelope(result)
    assert result.exit_code == payload["exit_code"] == 2
    assert payload["reason_code"] == "invalid_arguments"
    assert payload["status"] == "error"
    assert "count" in payload["errors"][0]


def test_malformed_machine_flag_is_one_json_error_document():
    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    def command(output_json):
        raise AssertionError("Must not execute on invalid input")

    result = CliRunner().invoke(command, ["--json=true"])
    payload = _envelope(result)
    assert result.exit_code == payload["exit_code"] == 2
    assert payload["reason_code"] == "invalid_arguments"


def test_machine_failure_carries_same_recovery_as_human():
    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    def command(output_json):
        raise user_error("Missing project", reason_code="project_missing", run="phlo init")

    runner = CliRunner()
    human = runner.invoke(command, [])
    machine = runner.invoke(command, ["--json"])
    payload = _envelope(machine)
    assert human.exit_code == machine.exit_code == 1
    assert "phlo init" in human.stderr
    assert payload["reason_code"] == "project_missing"
    assert payload["next_steps"][0]["command"] == "phlo init"


def test_global_json_selects_registered_plugin_renderer():
    @click.group(cls=PhloGroup)
    def root():
        pass

    @click.group()
    def plugin():
        pass

    root.add_command(plugin)

    # Late registration is common for built-in service and optional packages.
    @plugin.command()
    @click.option("--json", "output_json", is_flag=True)
    def status(output_json):
        click.echo(json.dumps({"running": True}) if output_json else "Running")

    result = CliRunner().invoke(root, ["--json", "plugin", "status"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"] == {"running": True}


def test_global_json_refuses_unsupported_command_before_mutation():
    @click.group(cls=PhloGroup)
    def root():
        pass

    @refuses_json("it streams")
    @root.command()
    def mutate():
        raise AssertionError("Must not execute unsupported commands")

    result = CliRunner().invoke(root, ["--json", "mutate"])
    assert result.exit_code == 1
    assert _envelope(result)["reason_code"] == "json_not_supported"


def test_misspelled_command_with_json_reports_an_envelope():
    @click.group(cls=PhloGroup)
    def root():
        pass

    @root.group()
    def branch():
        pass

    for args in (["brnch", "--json"], ["branch", "lst", "--json"], ["--json", "brnch"]):
        result = CliRunner().invoke(root, args)
        assert result.exit_code == 2
        assert result.stdout == ""
        assert _envelope(result)["reason_code"] == "invalid_arguments"


def test_native_passthrough_json_flag_is_not_phlo_output():
    @click.group(cls=PhloGroup)
    def root():
        pass

    @root.command(context_settings={"ignore_unknown_options": True})
    @click.argument("args", nargs=-1, type=click.UNPROCESSED)
    def child(args):
        click.echo("|".join(args))

    for args in [["child", "--", "program", "--json"], ["child", "program", "--json"]]:
        result = CliRunner().invoke(root, args)
        assert result.exit_code == 0
        assert result.stdout == "program|--json\n"


def test_json_as_option_value_does_not_change_output_mode():
    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    @click.option("--value")
    def command(output_json, value):
        click.echo(value)

    result = CliRunner().invoke(command, ["--value", "--json"])
    assert result.exit_code == 0
    assert result.stdout == "--json\n"


def test_native_json_format_remains_a_raw_document():
    @click.command(cls=PhloCommand)
    @click.option("--format", "output_format")
    def command(output_format):
        click.echo('{"raw": true}')

    result = CliRunner().invoke(command, ["--format", "json"])
    assert json.loads(result.stdout) == {"raw": True}


def test_partial_result_preserved_and_never_exits_successfully():
    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    def command(output_json):
        click.echo(
            json_envelope(data={"completed": ["one"]}, status="partial", errors=["two failed"])
        )

    result = CliRunner().invoke(command, ["--json"])
    payload = json.loads(result.stdout)
    assert result.exit_code == 1
    assert payload["data"]["completed"] == ["one"]
    assert payload["status"] == "partial"


def test_internal_exception_does_not_expose_secret_details():
    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    def command(output_json):
        raise ValueError("password=very-secret")

    result = CliRunner().invoke(command, ["--json"])
    assert "very-secret" not in result.output
    assert _envelope(result)["reason_code"] == "internal_error"


def test_no_json_or_noninteractive_policy_leaks_between_invocations():
    @click.group(cls=PhloGroup)
    def root():
        pass

    @root.command()
    @click.option("--json", "output_json", is_flag=True)
    def status(output_json):
        click.echo(json_envelope(data=True) if output_json else "human")

    runner = CliRunner()
    assert runner.invoke(root, ["--json", "status"]).exit_code == 0
    assert runner.invoke(root, ["status"]).stdout == "human\n"


def test_adaptation_preserves_package_callback_identity_and_direct_calls():
    @click.group(cls=PhloGroup)
    def root():
        pass

    @click.command()
    @click.argument("value")
    def plugin(value):
        return value

    original_callback = plugin.callback
    root.add_command(plugin)
    assert plugin.callback is original_callback
    assert plugin.callback("direct") == "direct"


def test_authorization_reason_survives_machine_boundary(monkeypatch):
    from types import SimpleNamespace

    from phlo.cli import authorization, authorization_wrappers
    from phlo.cli.authorization_wrappers import require_mutation_authorization

    monkeypatch.setattr(authorization_wrappers, "check_cli_surface_active", lambda: True)
    denial = SimpleNamespace(allowed=False, reason_code="forbidden", explanation="Access denied")
    adapter = SimpleNamespace(enforce_mutation=lambda *_args: denial)
    monkeypatch.setattr(authorization, "get_cli_adapter", lambda: adapter)

    @click.command(cls=PhloCommand)
    @click.option("--json", "output_json", is_flag=True)
    @require_mutation_authorization("services.reset")
    def command(output_json):
        raise AssertionError("Denied commands must not run")

    result = CliRunner().invoke(command, ["--json"])
    payload = _envelope(result)
    assert result.exit_code == 1
    assert payload["reason_code"] == "forbidden"
    assert "Access denied" in payload["errors"][0]


def test_variadic_command_path_json_still_uses_boundary():
    @click.command(cls=PhloCommand)
    @click.argument("path", nargs=-1)
    @click.option("--json", "output_json", is_flag=True)
    def command(path, output_json):
        raise click.BadParameter("Unknown command path", param_hint="PATH")

    result = CliRunner().invoke(command, ["services", "oops", "--json"])
    assert result.exit_code == 2
    assert _envelope(result)["reason_code"] == "invalid_arguments"


def _generic_root():
    @click.group(cls=PhloGroup)
    def root():
        pass

    return root


def test_command_without_its_own_json_result_returns_its_output():
    root = _generic_root()

    @root.command()
    def plain():
        click.echo("\x1b[32mall good\x1b[0m")
        click.echo("second line")

    for argv in (["--json", "plain"], ["plain", "--json"]):
        result = CliRunner().invoke(root, argv)
        assert result.exit_code == 0, result.output
        document = json.loads(result.stdout)
        assert document["status"] == "success"
        assert document["data"] == {"output": "all good\nsecond line"}


def test_json_mode_keeps_stderr_chatter_out_of_stderr_on_success():
    root = _generic_root()

    @root.command()
    def chatty():
        click.echo("progress", err=True)
        click.echo("answer")

    result = CliRunner().invoke(root, ["chatty", "--json"])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    document = json.loads(result.stdout)
    assert document["data"] == {"output": "answer"}
    assert document["warnings"] == ["progress"]


def test_json_mode_captures_what_a_child_process_prints():
    import subprocess
    import sys

    root = _generic_root()

    @root.command()
    def spawn():
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; print('from child'); print('noise', file=sys.stderr)",
            ],
            check=True,
        )

    result = CliRunner().invoke(root, ["spawn", "--json"])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    document = json.loads(result.stdout)
    assert document["data"] == {"output": "from child"}
    assert document["warnings"] == ["noise"]


def test_failing_command_without_a_result_is_one_stderr_line_and_empty_stdout():
    root = _generic_root()

    @root.command()
    def broken():
        raise click.ClickException("nope")

    result = CliRunner().invoke(root, ["broken", "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["errors"] == ["nope"]


def test_streaming_command_refuses_json_before_running():
    root = _generic_root()

    @refuses_json("it streams")
    @root.command()
    def follow():
        raise AssertionError("must not run")

    result = CliRunner().invoke(root, ["follow", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stderr)["reason_code"] == "json_not_supported"


def test_a_failure_of_another_phlo_is_told_as_it_said_it():
    root = _generic_root()

    @root.command()
    @click.option("--json", "output_json", is_flag=True)
    def outer(output_json):
        said = json.loads(json_envelope(errors=["no such model"], reason_code="not_found"))
        click.echo("Copying the project", err=True)
        click.echo(json.dumps(said), err=True)
        raise SystemExit(1)

    result = CliRunner().invoke(root, ["outer", "--json"])

    assert result.exit_code == 1
    document = _envelope(result)
    assert (document["errors"], document["reason_code"]) == (["no such model"], "not_found")
    assert document["warnings"] == ["Copying the project"]
