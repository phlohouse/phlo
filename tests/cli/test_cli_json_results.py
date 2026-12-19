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
