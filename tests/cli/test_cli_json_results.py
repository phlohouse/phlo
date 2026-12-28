"""Commands with their own ``--json`` result, and the boundary's reading of trailing JSON."""

from __future__ import annotations

import json

from click.testing import CliRunner

from phlo.cli.contract import _split_trailing_json
from phlo.cli.main import cli


def test_trailing_json_keeps_the_result_and_reports_what_came_before() -> None:
    content, chatter = _split_trailing_json('Container db Started\n\n{"ok": true}\n')

    assert json.loads(content) == {"ok": True}
    assert chatter == ["Container db Started"]


def test_plain_json_and_plain_text_come_back_unchanged() -> None:
    assert _split_trailing_json('{"ok": true}') == ('{"ok": true}', [])
    assert _split_trailing_json("just words") == ("just words", [])


def test_lineage_column_without_a_database_fails_with_a_recovery_step(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo_lineage.store.resolve_lineage_db_url_with_postgres_fallback", lambda: None
    )

    result = CliRunner().invoke(cli, ["lineage", "column", "upstream", "silver.orders", "--json"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "No lineage database configured" in result.stderr


def test_a_native_command_that_prints_its_failure_reports_that_text(monkeypatch) -> None:
    import click

    from phlo.cli.contract import PhloCommand, PhloGroup
    from phlo.cli.output import json_option

    @click.command(cls=PhloCommand)
    @json_option
    def failing(output_json: bool) -> None:
        click.echo("Could not load schema history for demo.orders")
        raise SystemExit(1)

    @click.group(cls=PhloGroup)
    def root() -> None: ...

    root.add_command(failing)

    result = CliRunner().invoke(root, ["failing", "--json"])

    assert result.exit_code == 1
    assert result.stdout == ""
    document = json.loads(result.stderr)
    assert document["errors"] == ["Could not load schema history for demo.orders"]


def test_commands_advertise_json_unless_they_refuse_it_or_pass_arguments_through() -> None:
    from phlo.cli.commands.commands import describe_commands

    without = {
        entry["command"]
        for entry in describe_commands(cli)
        if entry["kind"] == "command" and not entry["capabilities"]["json"]
    }

    assert without == {
        "phlo dev",
        "phlo host run",
        "phlo mcp serve",
        "phlo monitor",
        "phlo minio",
        "phlo postgres",
        "phlo secrets exec",
        "phlo services exec",
        "phlo trino",
    }


def test_upgrade_plan_json_carries_the_plan_not_just_a_summary(capsys) -> None:
    from types import SimpleNamespace

    from phlo.cli.commands.services.upgrade import _report_plan

    current = SimpleNamespace(
        model_dump=lambda **_: {"files": ["compose.yml"]}, token=lambda: "abc123"
    )

    _report_plan(current, None, True)

    data = json.loads(capsys.readouterr().out)["data"]
    assert data == {
        "applied": False,
        "plan": {"files": ["compose.yml"]},
        "token": "abc123",
        "plan_file": None,
    }


def test_missing_phlo_yaml_for_config_upgrade_is_a_real_error(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["config", "upgrade", "--json"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "No phlo.yaml found" in json.loads(result.stderr)["errors"][0]


def test_json_after_a_wrapper_subcommand_is_honoured(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["polaris", "status", "--json"])

    assert json.loads(result.stdout)["schema_version"] == 1


def test_a_phlo_error_keeps_its_message_in_json(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["airbyte", "status", "--json"])

    assert result.exit_code == 1
    assert "AIRBYTE_CLIENT_ID is not set" in json.loads(result.stderr)["errors"][0]


def test_services_migrate_dry_run_returns_the_plan(tmp_path, monkeypatch) -> None:
    state = tmp_path / ".phlo"
    state.mkdir()
    (state / "docker-compose.yml").write_text("services:\n  db:\n    image: postgres\n")
    (state / ".env").write_text("A=1\n")
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["services", "migrate", "--dry-run", "--json"])

    assert result.exit_code == 0, result.stderr
    document = json.loads(result.stdout)
    assert document["warnings"] == []
    assert document["data"]["applied"] is False
    assert {"from": ".phlo/.env", "to": ".phlo/overrides/.env"} in document["data"]["moves"]


def test_a_native_result_followed_by_a_failing_exit_still_reports_an_error() -> None:
    import click

    from phlo.cli.contract import PhloCommand, PhloGroup
    from phlo.cli.output import echo_json, json_option

    @click.command(cls=PhloCommand)
    @json_option
    def checking(output_json: bool) -> None:
        click.echo("2 models failed", err=True)
        echo_json({"exit_code": 1})
        raise SystemExit(1)

    @click.group(cls=PhloGroup)
    def root() -> None: ...

    root.add_command(checking)

    result = CliRunner().invoke(root, ["checking", "--json"])

    assert result.exit_code == 1
    document = json.loads(result.stdout)
    assert document["status"] == "error"
    assert document["errors"] == ["2 models failed"]
    assert document["data"] == {"exit_code": 1}


def test_hasura_partial_failures_are_listed(capsys) -> None:
    import pytest
    from phlo_hasura.cli import _echo_item_results

    with pytest.raises(SystemExit):
        _echo_item_results({"schema": "api"}, {"tables": {"orders": True, "users": False}})

    data = json.loads(capsys.readouterr().out)["data"]
    assert data["configured"] is False
    assert data["failed"] == ["tables:users"]


def test_a_failing_result_that_lists_its_errors_reports_them() -> None:
    import click

    from phlo.cli.contract import PhloCommand, PhloGroup
    from phlo.cli.output import echo_json, json_option

    @click.command(cls=PhloCommand)
    @json_option
    def syncing(output_json: bool) -> None:
        echo_json({"errors": ["table a failed", {"table": "b"}]})
        raise SystemExit(1)

    @click.group(cls=PhloGroup)
    def root() -> None: ...

    root.add_command(syncing)

    result = CliRunner().invoke(root, ["syncing", "--json"])

    document = json.loads(result.stdout)
    assert document["errors"] == ["table a failed", '{"table": "b"}']


def test_nested_failure_text_is_found_with_the_name_of_its_part() -> None:
    from phlo.cli.contract import _errors_in

    data = {
        "backends": {"hasura": {"errors": ["role missing"]}},
        "schemas": [{"schema": "Orders", "error": "bad column"}, {"schema": "Ok"}],
    }

    assert _errors_in(data) == ["hasura: role missing", "Orders: bad column"]
