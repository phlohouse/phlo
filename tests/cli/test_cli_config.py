"""Tests for the "phlo config" CLI group.

Covers show in YAML and JSON, validate behavior for missing or defaulted
infrastructure, schema-error and malformed-YAML reporting without tracebacks,
and upgrade writing defaults while respecting --force.
"""

from __future__ import annotations

import json

import click
import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.config import config as config_group
from phlo.cli.main import cli
from phlo.config_schema import InfrastructureConfig, ServiceConfig


def _envelope(result):
    """The JSON document a run printed: the result on stdout, or the error on stderr.

    A failure's error document is the last line of stderr.
    """
    return json.loads(result.stdout or result.stderr.strip().splitlines()[-1])


def test_config_show_supports_yaml_and_json(monkeypatch) -> None:
    infra = InfrastructureConfig(
        services={"dagster": ServiceConfig(service_name="dagster-webserver")}
    )
    monkeypatch.setattr("phlo.cli.config.load_infrastructure_config", lambda: infra)

    runner = CliRunner()

    yaml_result = runner.invoke(config_group, ["inspect"])
    assert yaml_result.exit_code == 0
    assert "Effective Infrastructure Configuration" in yaml_result.output
    assert "dagster-webserver" in yaml_result.output

    json_result = runner.invoke(config_group, ["inspect", "--json"])
    assert json_result.exit_code == 0
    assert '"dagster-webserver"' in json_result.output


def test_config_validate_handles_missing_and_defaulted_infrastructure(
    tmp_path, monkeypatch
) -> None:
    runner = CliRunner()
    monkeypatch.chdir(tmp_path)

    missing_result = runner.invoke(config_group, ["validate"])
    assert missing_result.exit_code == 1
    assert "No phlo.yaml found" in missing_result.output

    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    default_result = runner.invoke(config_group, ["validate"])
    assert default_result.exit_code == 0
    # The section is optional, so its absence is no warning.
    assert "Warning" not in default_result.output


def test_config_validate_reports_schema_errors(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "infrastructure": {
                    "container_naming_pattern": "invalid",
                }
            }
        )
    )

    result = CliRunner().invoke(config_group, ["validate"])

    assert result.exit_code == 1
    assert "Validation Error" in result.output
    assert "container_naming_pattern" in result.output


def test_config_commands_report_malformed_yaml_without_traceback(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: [unterminated\n")

    runner = CliRunner()

    for command in (["inspect"], ["validate"], ["upgrade"]):
        result = runner.invoke(config_group, command)

        assert result.exit_code == 1
        assert "invalid phlo.yaml" in result.output
        assert "Traceback" not in result.output
        assert not isinstance(result.exception, yaml.YAMLError)


def test_config_upgrade_writes_defaults_and_respects_force(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "phlo.yaml"
    config_path.write_text("name: demo\n")
    cleared: list[bool] = []
    monkeypatch.setattr("phlo.cli.config.clear_config_cache", lambda: cleared.append(True))

    runner = CliRunner()

    upgrade_result = runner.invoke(config_group, ["upgrade"])
    assert upgrade_result.exit_code == 0
    upgraded = yaml.safe_load(config_path.read_text())
    assert "infrastructure" in upgraded
    assert cleared == [True]

    skip_result = runner.invoke(config_group, ["upgrade"])
    assert skip_result.exit_code == 1
    assert "Infrastructure section already exists" in skip_result.output

    force_result = runner.invoke(config_group, ["upgrade", "--force"])
    assert force_result.exit_code == 0


def test_config_upgrade_plan_only_detects_and_plans_without_applying(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "phlo.yaml"
    config_path.write_text("name: demo\n")

    runner = CliRunner()
    result = runner.invoke(config_group, ["upgrade", "--plan-only"])

    assert result.exit_code == 0
    assert "infrastructure: add" in result.output
    assert "no changes applied" in result.output
    assert "infrastructure" not in yaml.safe_load(config_path.read_text())


def test_config_upgrade_plan_only_prints_skip_for_existing_infrastructure(
    tmp_path, monkeypatch
) -> None:
    """--plan-only must still emit the plan when a step is a no-op skip."""
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "phlo.yaml"
    config_path.write_text("name: demo\ninfrastructure:\n  platform: local\n")

    runner = CliRunner()
    result = runner.invoke(config_group, ["upgrade", "--plan-only"])

    assert result.exit_code == 0
    assert "infrastructure: skip" in result.output
    assert "no changes applied" in result.output


def test_config_upgrade_validate_rejects_uncoercible_infrastructure(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "phlo.yaml"
    original = "name: demo\ninfrastructure: {}\n"
    config_path.write_text(original)
    monkeypatch.setattr(
        "phlo.cli.config.InfrastructureConfig",
        type(
            "BadInfra",
            (),
            {
                "model_dump": lambda self, **kwargs: {"injected": True},
                "model_validate": staticmethod(
                    lambda value: (_ for _ in ()).throw(ValueError("bad infra"))
                ),
            },
        ),
    )

    runner = CliRunner()
    result = runner.invoke(config_group, ["upgrade", "--force"])

    assert result.exit_code == 1
    assert "validation failed" in result.output
    # A rejected candidate must not replace the installed configuration.
    assert config_path.read_text() == original


def test_config_json_validation_reports_defaults_and_failures(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    missing = runner.invoke(config_group, ["validate", "--json"])
    assert missing.exit_code == 1
    assert _envelope(missing)["errors"]
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    valid = runner.invoke(config_group, ["validate", "--json"])
    assert valid.exit_code == 0, valid.output
    payload = _envelope(valid)
    assert payload["data"]["valid"] is True
    assert not payload.get("warnings")
    (tmp_path / "phlo.yaml").write_text("name: [unterminated\n")
    invalid = runner.invoke(config_group, ["validate", "--json"])
    assert invalid.exit_code == 1
    assert _envelope(invalid)["errors"]


def test_public_config_preserves_canonical_overrides_and_metadata(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    services = {
        "dagster": {
            "enabled": False,
            "ports": ["8080:3000"],
            "environment": {"TOKEN": "${TOKEN}"},
            "files": {"dagster/dagster.yaml": {"source": "instance.yaml"}},
        },
        "grafana": {
            "service_name": "metrics",
            "container_name": "custom-metrics",
            "host": "metrics.example.com",
            "internal_host": "metrics-internal",
            "files": {
                "grafana/dashboards/infrastructure.json": {
                    "source": "dashboard.json",
                    "mode": "replace",
                }
            },
        },
    }
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump({"infrastructure": {"services": services}}), encoding="utf-8"
    )
    runner = CliRunner()
    valid = runner.invoke(cli, ["config", "validate", "--json"])
    assert valid.exit_code == 0, valid.output
    assert json.loads(valid.stdout)["data"]["valid"] is True
    shown = runner.invoke(cli, ["config", "inspect", "--json"])
    assert shown.exit_code == 0, shown.output
    effective = json.loads(shown.stdout)["data"]["infrastructure"]["services"]
    assert effective["dagster"]["service_name"] == "dagster"
    assert effective["dagster"]["files"] == {
        "dagster/dagster.yaml": {"source": "instance.yaml", "mode": "merge"}
    }
    for name, values in services.items():
        for key, value in values.items():
            if key != "files":
                assert effective[name][key] == value
    assert effective["grafana"]["files"] == services["grafana"]["files"]
    assert yaml.safe_load((tmp_path / "phlo.yaml").read_text(encoding="utf-8")) == {
        "infrastructure": {"services": services}
    }


@pytest.mark.parametrize("metadata", [{}, {"service_name": "dagster-webserver"}])
@pytest.mark.parametrize(
    "record",
    [
        {"source": "instance.yaml", "mode": "not-a-mode"},
        {"source": ""},
        {"mode": "replace"},
        {"source": "instance.yaml", "unexpected": True},
    ],
)
def test_public_config_validate_rejects_invalid_canonical_files(
    tmp_path, monkeypatch, metadata, record
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "infrastructure": {
                    "services": {"dagster": {**metadata, "files": {"dagster/dagster.yaml": record}}}
                }
            }
        ),
        encoding="utf-8",
    )
    result = CliRunner().invoke(cli, ["config", "validate", "--json"])
    assert result.exit_code == 1, result.output
    assert _envelope(result)["errors"]
    assert "files" in result.stderr


@pytest.mark.parametrize("as_json", [False, True])
def test_a_wrong_phlo_yaml_value_is_named_without_a_traceback(
    monkeypatch, tmp_path, capsys, as_json
) -> None:
    from phlo.cli import main as cli_main

    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("name: demo\nwap:\n  enabled: maybe\n")
    args = ["wap-check", *(["--json"] if as_json else [])]

    @click.command("wap-check")
    @click.option("--json", "output_json", is_flag=True)
    def wap_check(output_json: bool) -> None:
        from phlo.infrastructure import load_wap_config

        load_wap_config()

    monkeypatch.setitem(cli_main.cli.commands, "wap-check", wap_check)
    monkeypatch.setattr("sys.argv", ["phlo", *args])

    with pytest.raises(SystemExit) as exited:
        cli_main.main()

    assert exited.value.code == 1
    shown = capsys.readouterr().err
    assert "wap.enabled" in shown
    assert "Traceback" not in shown
    assert "Unexpected command failure" not in shown


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("format_version: 99\n", "Install a newer phlo"),
        ("api:\n  audti: true\n", "api -> audti"),
        ("infrastructure:\n  memory_limit: false\n", "memory_limit"),
        ("infrastructure:\n  container_naming_pattern: '{project}-{name}'\n", "{service} only"),
        ("env: [A]\n", "env"),
    ],
)
def test_validate_finds_settings_that_would_be_ignored(tmp_path, monkeypatch, text, said) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text(text)
    result = CliRunner().invoke(config_group, ["validate"])
    assert result.exit_code == 1
    assert said in result.output


def test_validate_warns_about_a_misspelled_block(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "phlo.yaml").write_text("infrastructure: {}\nretentions: {}\nmy_package: {}\n")
    result = CliRunner().invoke(config_group, ["validate", "--json"])
    assert json.loads(result.output)["warnings"] == [
        "phlo has no setting called retentions. Did you mean retention?"
    ]


def test_env_names_count_in_upper_case_only(tmp_path, monkeypatch) -> None:
    from phlo.config.settings import Settings

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_LOG_LEVEL", raising=False)
    (tmp_path / "phlo.yaml").write_text("name: demo\nenv: {phlo_log_level: DEBUG, other: x}\n")
    refused = CliRunner().invoke(config_group, ["validate"])
    assert refused.exit_code == 1
    assert "write PHLO_LOG_LEVEL instead of phlo_log_level" in " ".join(refused.output.split())
    assert Settings().phlo_log_level != "DEBUG"

    (tmp_path / "phlo.yaml").write_text("name: demo\nenv: {PHLO_LOG_LEVEL: DEBUG, other: x}\n")
    assert CliRunner().invoke(config_group, ["validate"]).exit_code == 0
    assert Settings().phlo_log_level == "DEBUG"
