"""Tests for the pipeline CLI commands.

Covers non-interactive `pipeline create` scaffolding and actionable
`pipeline check` failures, including missing validators and dependencies.
"""

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo.cli.main import cli
from phlo.pipeline_validation import PipelineCheck


def test_authoring_commands_remain_discoverable() -> None:
    """Keeps the authoring path commands visible from root help."""
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0
    assert "pipeline" in result.output
    assert "schema" in result.output
    assert "run  " in result.output
    assert "status" in result.output


def test_pipeline_group_help_lists_create() -> None:
    """Shows the scaffold command in pipeline group help output."""
    runner = CliRunner()
    result = runner.invoke(cli, ["pipeline", "--help"])

    assert result.exit_code == 0
    commands = result.output.split("Commands:", 1)[1]
    rows = [line.split()[0] for line in commands.splitlines() if line.strip()]
    assert "create" in rows


def test_pipeline_create_uses_cron_default_noninteractively(monkeypatch) -> None:
    calls: dict[str, object] = {}

    def fake_create_ingestion_pipeline(**kwargs):
        calls.update(kwargs)
        return [
            "domains/demo/schemas.py",
            "domains/demo/ingest/orders.py",
            "tests/test_orders.py",
        ]

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    result = CliRunner().invoke(
        cli,
        [
            "pipeline",
            "create",
            "--type",
            "ingestion",
            "--provider",
            "dlt",
            "--domain",
            "demo",
            "--table",
            "orders",
            "--unique-key",
            "id",
            "--api-base-url",
            "https://example.com/api",
        ],
    )

    assert result.exit_code == 0, result.output
    assert calls["cron"] == "0 */1 * * *"


def test_pipeline_create_defaults_ingestion_noninteractively(monkeypatch) -> None:
    calls: dict[str, object] = {}

    def fake_create_ingestion_pipeline(**kwargs):
        calls.update(kwargs)
        return [
            "domains/weather/schemas.py",
            "domains/weather/ingest/observations.py",
            "tests/test_weather_observations.py",
        ]

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    result = CliRunner().invoke(
        cli,
        [
            "pipeline",
            "create",
            "--provider",
            "dlt",
            "--domain",
            "weather",
            "--table",
            "observations",
            "--unique-key",
            "station_id",
            "--field",
            "station_id:str",
        ],
    )

    assert result.exit_code == 0, result.output
    assert calls["domain"] == "weather"
    assert calls["api_base_url"] is None
    assert "Pipeline type" not in result.output


def test_pipeline_create_invokes_scaffold(monkeypatch) -> None:
    """Passes CLI options to ingestion scaffold creation."""
    calls = {}

    def fake_create_ingestion_pipeline(
        *,
        domain: str,
        table_name: str,
        unique_key: str,
        cron: str,
        api_base_url: str | None,
        fields: list[str] | None,
        source_kind: str,
        unmet_dependencies: list[str] | None = None,
    ) -> list[str]:
        """Captures scaffold arguments and returns mocked output paths."""
        calls.update(
            {
                "domain": domain,
                "table_name": table_name,
                "unique_key": unique_key,
                "cron": cron,
                "api_base_url": api_base_url,
                "fields": fields,
                "source_kind": source_kind,
            }
        )
        return [
            "domains/weather/schemas.py",
            "domains/weather/ingest/observations.py",
            "domains/tests/weather/test_observations.py",
        ]

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "pipeline",
            "create",
            "--type",
            "ingestion",
            "--provider",
            "dlt",
            "--domain",
            "weather",
            "--table",
            "observations",
            "--unique-key",
            "id",
            "--cron",
            "0 */1 * * *",
            "--api-base-url",
            "https://api.example.com",
            "--field",
            "id:int",
        ],
    )

    assert result.exit_code == 0
    assert calls == {
        "domain": "weather",
        "table_name": "observations",
        "unique_key": "id",
        "cron": "0 */1 * * *",
        "api_base_url": "https://api.example.com",
        "fields": ["id:int"],
        "source_kind": "rest-api",
    }
    assert "Run: phlo run dlt_observations" in result.output


def test_pipeline_create_passes_source_kind(monkeypatch) -> None:
    calls: dict[str, object] = {}

    def fake_create_ingestion_pipeline(**kwargs) -> list[str]:
        calls.update(kwargs)
        return [
            "domains/warehouse/schemas.py",
            "domains/warehouse/ingest/orders.py",
            "domains/warehouse/ingest/orders.sql",
            "tests/test_warehouse_orders.py",
        ]

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    result = CliRunner().invoke(
        cli,
        [
            "pipeline",
            "create",
            "--type",
            "ingestion",
            "--provider",
            "dlt",
            "--domain",
            "warehouse",
            "--table",
            "orders",
            "--unique-key",
            "id",
            "--source-kind",
            "partitioned-sql",
        ],
    )

    assert result.exit_code == 0, result.output
    assert calls["source_kind"] == "partitioned-sql"
    assert "domains/warehouse/ingest/orders.sql" in result.output


def test_pipeline_create_converts_blank_api_base_url_to_none(monkeypatch) -> None:
    """Keeps optional API URL absent when the user accepts the blank prompt default."""
    calls = {}

    def fake_create_ingestion_pipeline(**kwargs) -> list[str]:
        calls.update(kwargs)
        return [
            "domains/events/schemas.py",
            "domains/events/ingest/clicks.py",
            "domains/tests/events/test_clicks.py",
        ]

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "pipeline",
            "create",
            "--type",
            "ingestion",
            "--provider",
            "dlt",
            "--domain",
            "events",
            "--table",
            "clicks",
            "--unique-key",
            "event_id",
            "--cron",
            "0 0 * * *",
            "--api-base-url",
            "",
            "--field",
            "event_id:string!",
            "--field",
            "clicked_at:datetime?",
        ],
    )

    assert result.exit_code == 0
    assert calls["api_base_url"] is None
    assert calls["fields"] == ["event_id:string!", "clicked_at:datetime?"]
    assert "Review schema: domains/events/schemas.py" in result.output


def test_pipeline_create_prints_runnable_next_steps(monkeypatch, tmp_path) -> None:
    """Prints next steps that exist in the current CLI surface."""
    monkeypatch.chdir(tmp_path)

    def fake_create_ingestion_pipeline(**kwargs):
        return [
            "domains/weather/schemas.py",
            "domains/weather/ingest/observations.py",
            "tests/test_weather_observations.py",
        ]

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    result = CliRunner().invoke(
        cli,
        [
            "pipeline",
            "create",
            "--type",
            "ingestion",
            "--provider",
            "dlt",
            "--domain",
            "weather",
            "--table",
            "observations",
            "--unique-key",
            "station_id",
            "--cron",
            "0 */1 * * *",
            "--api-base-url",
            "https://example.test",
        ],
    )

    assert result.exit_code == 0
    assert "phlo services restart" in result.output
    assert "phlo run dlt_observations" in result.output
    assert "Inspect status: phlo status" in result.output
    assert "phlo schema validate domains/weather/schemas.py" not in result.output
    assert "phlo pipeline check domains/weather/ingest/observations.py" not in result.output
    assert "phlo status --select" not in result.output
    assert "phlo test weather" not in result.output
    assert "phlo services restart dagster" not in result.output
    assert "docker restart" not in result.output


def test_pipeline_create_reports_scaffold_failures(monkeypatch) -> None:
    """Exits with a concise error when scaffold creation fails."""

    def fake_create_ingestion_pipeline(**kwargs) -> list[str]:
        raise RuntimeError("schema field is invalid")

    monkeypatch.setattr(
        "phlo_dlt.scaffold.create_ingestion_pipeline",
        fake_create_ingestion_pipeline,
    )

    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "pipeline",
            "create",
            "--type",
            "ingestion",
            "--provider",
            "dlt",
            "--domain",
            "weather",
            "--table",
            "observations",
            "--unique-key",
            "id",
            "--cron",
            "0 */1 * * *",
            "--api-base-url",
            "",
        ],
    )

    assert result.exit_code == 1
    assert "schema field is invalid" not in result.output
    assert "Error: could not create pipeline" in result.output
    assert "Pipeline: ingestion" in result.output
    assert "data product: weather.observations" in result.output
    assert "Run: phlo pipeline create --help" in result.output


def _valid_check(path: str) -> PipelineCheck:
    """A passing check of a file that defines no named asset."""
    return PipelineCheck(path=Path(path), pipelines=(), findings=())


def test_pipeline_check_delegates_to_existing_validators(monkeypatch, tmp_path) -> None:
    """Checks the pipeline and inferred schema before materialization."""
    pipeline_file = tmp_path / "domains" / "weather" / "ingest" / "observations.py"
    schema_file = tmp_path / "domains" / "weather" / "schemas.py"
    pipeline_file.parent.mkdir(parents=True, exist_ok=True)
    schema_file.parent.mkdir(parents=True, exist_ok=True)
    pipeline_file.write_text("import phlo\n")
    schema_file.write_text("class WeatherSchema: pass\n")
    monkeypatch.chdir(tmp_path)

    calls: list[tuple[str, str]] = []

    def fake_validate_schema(path: str) -> None:
        calls.append(("schema", path))

    def fake_validate_pipeline(path: str) -> PipelineCheck:
        calls.append(("pipeline", path))
        return _valid_check(path)

    monkeypatch.setattr("phlo.cli.commands.pipeline._validate_schema_file", fake_validate_schema)
    monkeypatch.setattr(
        "phlo.cli.commands.pipeline._validate_pipeline_file", fake_validate_pipeline
    )

    result = CliRunner().invoke(cli, ["pipeline", "check", str(pipeline_file)])

    assert result.exit_code == 0
    assert ("pipeline", str(pipeline_file)) in calls
    assert ("schema", str(schema_file)) in calls
    assert "phlo run observations" in result.output


def test_pipeline_check_json_suppresses_validator_chatter(monkeypatch, tmp_path) -> None:
    """Keeps --json output parseable even when validators print human diagnostics."""
    pipeline_file = tmp_path / "domains" / "weather" / "ingest" / "observations.py"
    schema_file = tmp_path / "domains" / "weather" / "schemas.py"
    pipeline_file.parent.mkdir(parents=True, exist_ok=True)
    schema_file.parent.mkdir(parents=True, exist_ok=True)
    pipeline_file.write_text("import phlo\n")
    schema_file.write_text("class WeatherSchema: pass\n")
    monkeypatch.chdir(tmp_path)

    def fake_validate_schema(path: str) -> None:
        print(f"schema validator chatter for {path}")

    def fake_validate_pipeline(path: str) -> PipelineCheck:
        print(f"pipeline validator chatter for {path}")
        return _valid_check(path)

    monkeypatch.setattr("phlo.cli.commands.pipeline._validate_schema_file", fake_validate_schema)
    monkeypatch.setattr(
        "phlo.cli.commands.pipeline._validate_pipeline_file", fake_validate_pipeline
    )

    result = CliRunner().invoke(cli, ["pipeline", "check", str(pipeline_file), "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["data"]["valid"] is True
    assert "validator chatter" not in result.output


def test_pipeline_check_missing_file_is_actionable(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        cli,
        ["pipeline", "check", "domains/weather/ingest/missing.py"],
    )

    assert result.exit_code == 1
    assert "Error: pipeline file not found" in result.output
    assert "Missing: domains/weather/ingest/missing.py" in result.output
    assert "Run: phlo pipeline create" in result.output


def test_pipeline_check_missing_pandera_dependency_is_actionable(tmp_path, monkeypatch) -> None:
    """Reports the optional validator dependency without a traceback."""
    pipeline_file = tmp_path / "domains" / "weather" / "ingest" / "observations.py"
    schema_file = tmp_path / "domains" / "weather" / "schemas.py"
    pipeline_file.parent.mkdir(parents=True, exist_ok=True)
    schema_file.parent.mkdir(parents=True, exist_ok=True)
    pipeline_file.write_text("import phlo\n")
    schema_file.write_text("class WeatherSchema: pass\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.pipeline.discover_capabilities", lambda: None)
    monkeypatch.setattr("phlo.cli.commands.pipeline._validate_pipeline_file", _valid_check)
    from phlo.capabilities import clear_capabilities

    clear_capabilities("pipeline_validation")
    try:
        result = CliRunner().invoke(cli, ["pipeline", "check", str(pipeline_file)])

        assert result.exit_code == 1
        assert "pipeline_validation capability is unavailable" in result.output
        assert "Install a provider that supplies pipeline validation." in result.output
        assert "Run: uv add phlo-pandera" in result.output
        assert "Traceback" not in result.output
    finally:
        clear_capabilities("pipeline_validation")


def test_pipeline_check_rejects_files_without_ingestion_pipeline(tmp_path, monkeypatch) -> None:
    """Fails strict checks when a file has no Phlo ingestion asset."""
    pipeline_file = tmp_path / "domains" / "weather" / "ingest" / "notes.py"
    schema_file = tmp_path / "domains" / "weather" / "schemas.py"
    pipeline_file.parent.mkdir(parents=True, exist_ok=True)
    schema_file.parent.mkdir(parents=True, exist_ok=True)
    pipeline_file.write_text("VALUE = 1\n")
    schema_file.write_text('"""Weather schema."""\n\nclass WeatherSchema: pass\n')
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["pipeline", "check", str(pipeline_file)])

    assert result.exit_code != 0
    assert "defines no ingestion pipeline" in result.output
    assert "phlo run" not in result.output


def test_pipeline_check_rejects_commented_ingestion_decorator(tmp_path, monkeypatch) -> None:
    """Does not treat decorator-looking comments as pipelines."""
    pipeline_file = tmp_path / "domains" / "weather" / "ingest" / "notes.py"
    schema_file = tmp_path / "domains" / "weather" / "schemas.py"
    pipeline_file.parent.mkdir(parents=True, exist_ok=True)
    schema_file.parent.mkdir(parents=True, exist_ok=True)
    pipeline_file.write_text(
        """
DECORATOR_TEXT = "@phlo.ingest.dlt(table_name='notes')"

# @phlo.ingest.dlt(
#     table_name="notes",
#     unique_key="id",
#     validation_schema=None,
#     group="weather",
#     cron="0 */1 * * *",
#     freshness_hours=(26, 48),
# )
def helper(partition_date: str) -> None:
    return None
"""
    )
    schema_file.write_text(
        '"""Weather schema."""\n\nimport pandera as pa\n\nclass WeatherSchema: pass\n'
    )
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ["pipeline", "check", str(pipeline_file)])

    assert result.exit_code != 0
    assert "defines no ingestion pipeline" in result.output
    assert "phlo run" not in result.output


def test_pipeline_check_wraps_schema_validation_failures(monkeypatch, tmp_path) -> None:
    """Reports schema validation errors as Click failures."""
    pipeline_file = tmp_path / "domains" / "weather" / "ingest" / "observations.py"
    schema_file = tmp_path / "domains" / "weather" / "schemas.py"
    pipeline_file.parent.mkdir(parents=True, exist_ok=True)
    schema_file.parent.mkdir(parents=True, exist_ok=True)
    pipeline_file.write_text("import phlo\n")
    schema_file.write_text("not valid python")
    monkeypatch.chdir(tmp_path)

    def fake_validate_pipeline(path: str) -> PipelineCheck:
        return _valid_check(path)

    def fake_validate_schema(path: str) -> None:
        raise ValueError("schema syntax exploded")

    monkeypatch.setattr(
        "phlo.cli.commands.pipeline._validate_pipeline_file", fake_validate_pipeline
    )
    monkeypatch.setattr("phlo.cli.commands.pipeline._validate_schema_file", fake_validate_schema)

    result = CliRunner().invoke(cli, ["pipeline", "check", str(pipeline_file)])

    assert result.exit_code != 0
    assert "Schema validation failed" in result.output
    assert "schema syntax exploded" in result.output
    assert "Traceback" not in result.output


def test_init_with_absolute_path_uses_directory_name_for_project_metadata(tmp_path: Path) -> None:
    """Uses directory basename, not full absolute path, for project name."""
    project_dir = tmp_path / "my-lakehouse"

    runner = CliRunner()
    result = runner.invoke(cli, ["init", str(project_dir), "--template", "minimal"])

    assert result.exit_code == 0
    pyproject_content = (project_dir / "pyproject.toml").read_text()
    assert f'name = "{project_dir.name}"' in pyproject_content
    assert f'name = "{project_dir}"' not in pyproject_content
    assert (project_dir / "contracts" / ".gitkeep").exists()
    assert (project_dir / "data" / ".gitkeep").exists()
    assert (project_dir / "plugins" / ".gitkeep").exists()
    assert "capabilities:" in (project_dir / "phlo.yaml").read_text()


def test_pipeline_create_says_which_provider_to_choose(monkeypatch, tmp_path) -> None:
    """A provider choice error names its own fix instead of a bare failure."""
    from phlo.pipeline_authoring import PipelineProviderChoiceError

    def ambiguous(**_kwargs):
        raise PipelineProviderChoiceError("Multiple pipeline authoring providers are available.")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("phlo.cli.commands.pipeline.create_pipeline_with_provider", ambiguous)
    result = CliRunner().invoke(
        cli, ["pipeline", "create", "--domain", "w", "--table", "t", "--unique-key", "id"]
    )

    assert result.exit_code == 1
    assert "Multiple pipeline authoring providers are available." in result.output + result.stderr


_CREATE = ("pipeline", "create", "--provider", "dlt", "--domain", "w", "--table", "t")


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        (["--field", "bad"], "Invalid field spec 'bad'"),
        (["--field", "age:number"], "Invalid field type 'number'"),
        (["--cron", "nope"], "'nope' is not a cron schedule"),
    ],
)
def test_pipeline_create_says_what_is_wrong_with_a_value(
    monkeypatch, tmp_path, options, reason
) -> None:
    """A bad value is named, and no file is written for it."""
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, [*_CREATE, "--unique-key", "id", *options])

    assert result.exit_code == 1
    assert reason in result.output
    assert not (tmp_path / "domains").exists()


def test_pipeline_create_refuses_a_base_url_no_template_uses(monkeypatch, tmp_path) -> None:
    """The SQL template has no base URL, so one given is refused, not dropped."""
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        cli,
        [*_CREATE, "--unique-key", "id", "--source-kind", "partitioned-sql"]
        + ["--api-base-url", "https://api.example.com"],
    )

    assert result.exit_code == 2
    assert "--api-base-url applies to --source-kind rest-api." in result.output
    assert not (tmp_path / "domains").exists()
