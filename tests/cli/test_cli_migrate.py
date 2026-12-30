"""Regression tests for data migration CLI commands.

Drives validate/run/list/status against temporary specs and history tables,
including dry-run overrides, clean errors for bad YAML and a missing codemod
dependency, and decorators-2026-05 codemod check/write behavior.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from click.testing import CliRunner

from phlo.cli.commands import migrate as migrate_commands
from phlo.cli.main import cli

if TYPE_CHECKING:
    import pytest


def _write_csv(path: Path) -> None:
    path.write_text("id,email_addr\n1,a@example.com\n2,b@example.com\n", encoding="utf-8")


def _write_spec(path: Path, *, dry_run: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(
            [
                "name: initial_load_customers",
                'version: "1.0"',
                "description: migrate customers",
                "source:",
                "  type: csv",
                "  path: ./customers.csv",
                "destination:",
                "  table: warehouse.customers",
                "  write_mode: append",
                "options:",
                "  chunk_size: 1",
                f"  dry_run: {'true' if dry_run else 'false'}",
                "column_mapping:",
                "  email_addr: email",
                "",
            ]
        ),
        encoding="utf-8",
    )


def test_migrate_validate_passes_for_dry_run_csv(tmp_path: Path) -> None:
    """Validate command accepts minimal dry-run CSV spec."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        _write_csv(Path("customers.csv"))
        _write_spec(Path("migrations/customers.yaml"), dry_run=True)

        result = runner.invoke(cli, ["migrate", "validate", "migrations/customers.yaml"])

        assert result.exit_code == 0
        assert "Migration spec is valid" in result.output


def test_migrate_validate_bad_yaml_is_clean_error(tmp_path: Path) -> None:
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        spec_path = Path("migrations/bad.yaml")
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        spec_path.write_text("name: [unterminated\n", encoding="utf-8")

        result = runner.invoke(cli, ["migrate", "validate", str(spec_path)])

        assert result.exit_code == 1
        assert "Could not parse migration spec YAML" in result.output
        assert "Traceback" not in result.output


def test_migrate_validate_uses_dry_run_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Validate command always validates as dry-run to avoid table-store requirements."""

    class FakeExecutor:
        seen_override: bool | None = None

        def validate(self, spec, *, dry_run_override=None):  # type: ignore[no-untyped-def]
            FakeExecutor.seen_override = dry_run_override
            return []

    monkeypatch.setattr(migrate_commands, "MigrationExecutor", lambda: FakeExecutor())

    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        _write_csv(Path("customers.csv"))
        _write_spec(Path("migrations/customers.yaml"), dry_run=False)

        result = runner.invoke(cli, ["migrate", "validate", "migrations/customers.yaml"])

        assert result.exit_code == 0
        assert FakeExecutor.seen_override is True


def test_migrate_run_dry_run_writes_history(tmp_path: Path) -> None:
    """Run command executes dry-run migration and records history."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        _write_csv(Path("customers.csv"))
        _write_spec(Path("migrations/customers.yaml"), dry_run=True)

        result = runner.invoke(
            cli,
            ["migrate", "run", "migrations/customers.yaml", "--json"],
        )
        assert result.exit_code == 0

        payload = json.loads(result.output)["data"]
        assert payload["status"] == "dry_run"
        assert payload["rows_read"] == 2
        assert payload["rows_written"] == 0

        history_path = Path(".phlo/migrations/history.jsonl")
        assert history_path.exists()
        entries = [
            json.loads(line) for line in history_path.read_text(encoding="utf-8").splitlines()
        ]
        assert entries[-1]["name"] == "initial_load_customers"


def test_migrate_list_reads_default_directories(tmp_path: Path) -> None:
    """List command returns migration YAML files from default directories."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        Path("migrations").mkdir(parents=True, exist_ok=True)
        Path("domains/migrations").mkdir(parents=True, exist_ok=True)
        Path("migrations/a.yaml").write_text("name: a\n", encoding="utf-8")
        Path("domains/migrations/b.yml").write_text("name: b\n", encoding="utf-8")

        result = runner.invoke(cli, ["migrate", "list"])

        assert result.exit_code == 0
        assert "migrations/a.yaml" in result.output
        assert "domains/migrations/b.yml" in result.output


def test_migrate_status_reads_history_table(tmp_path: Path) -> None:
    """Status command renders recent migration history."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        Path(".phlo/migrations").mkdir(parents=True, exist_ok=True)
        Path(".phlo/migrations/history.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "name": "initial_load_customers",
                            "status": "dry_run",
                            "rows_read": 2,
                            "rows_written": 0,
                            "rows_rejected": 0,
                            "chunks_processed": 2,
                            "duration_seconds": 0.12,
                            "validation_passed": None,
                            "metadata": {"timestamp": "2026-03-01T00:00:00+00:00"},
                        }
                    )
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        result = runner.invoke(cli, ["migrate", "status", "--limit", "5", "--json"])

        assert result.exit_code == 0
        payload = json.loads(result.output)["data"]
        assert payload[0]["name"] == "initial_load_customers"
        assert payload[0]["status"] == "dry_run"


def test_migrate_decorators_2026_05_check_reports_needed_changes(tmp_path: Path) -> None:
    """Decorators 2026-05 check mode should report legacy provider-coupled API usage."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        pipeline_path = Path("domains/events.py")
        pipeline_path.parent.mkdir(parents=True, exist_ok=True)
        pipeline_path.write_text(
            "\n".join(
                [
                    "from phlo_dlt import phlo_ingestion",
                    "",
                    "",
                    '@phlo_ingestion(table_name="events")',
                    "def events():",
                    "    pass",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        result = runner.invoke(cli, ["migrate", "decorators-2026-05", "domains", "--check"])

        assert result.exit_code == 1
        assert "Decorators 2026-05 migration needed" in result.output
        assert "domains/events.py" in result.output
        assert "from phlo_dlt import phlo_ingestion" in pipeline_path.read_text(encoding="utf-8")


def test_migrate_decorators_2026_05_write_updates_files(tmp_path: Path) -> None:
    """Decorators 2026-05 write mode should update legacy imports and decorator calls."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        pipeline_path = Path("events.py")
        pipeline_path.write_text(
            "\n".join(
                [
                    "from phlo_dlt import phlo_ingestion",
                    "",
                    "",
                    '@phlo_ingestion(table_name="events")',
                    "def events():",
                    "    pass",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        result = runner.invoke(cli, ["migrate", "decorators-2026-05", "events.py", "--write"])

        assert result.exit_code == 0
        assert "Updated 1 file" in result.output
        assert "@phlo.ingest.dlt" in pipeline_path.read_text(encoding="utf-8")


def test_migrate_decorators_2026_05_check_passes_when_no_changes_needed(tmp_path: Path) -> None:
    """Decorators 2026-05 check mode should pass when files already use the neutral API."""
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        pipeline_path = Path("events.py")
        pipeline_path.write_text(
            "\n".join(
                [
                    "import phlo",
                    "",
                    "",
                    '@phlo.ingest.dlt(table_name="events")',
                    "def events():",
                    "    pass",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        result = runner.invoke(cli, ["migrate", "decorators-2026-05", "events.py", "--check"])

        assert result.exit_code == 0
        assert "No decorators 2026-05 migrations needed" in result.output


def test_migrate_decorators_missing_codemod_dependency_is_clean_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    runner = CliRunner()
    with contextlib.chdir(tmp_path):
        pipeline_path = Path("events.py")
        pipeline_path.write_text(
            'from phlo_dlt import phlo_ingestion\n\n@phlo_ingestion(table_name="events")\ndef events():\n    pass\n',
            encoding="utf-8",
        )
        monkeypatch.setattr(
            migrate_commands,
            "migrate_decorators_2026_05_source",
            lambda source: (_ for _ in ()).throw(
                RuntimeError("Decorator codemods require the codemods extra.")
            ),
        )

        result = runner.invoke(cli, ["migrate", "decorators-2026-05", str(pipeline_path)])

        assert result.exit_code == 1
        assert "Decorator codemods require the codemods extra." in result.output
        assert "Traceback" not in result.output


def test_migrate_database_status_exits_one_only_when_a_migration_is_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`phlo migrate database status` lists each component and fails when behind."""
    import phlo.upgrade.engine as engine

    status = {
        "state": "migration-required",
        "components": [
            {"component": "phlo.run-evidence", "current": 5, "head": 5, "pending": []},
            {
                "component": "phlo-api",
                "current": 4,
                "head": 5,
                "pending": [5],
                "offline_pending": [5],
            },
        ],
    }
    monkeypatch.setattr(engine, "metadata_schema_status", lambda ctx: status)

    result = CliRunner().invoke(cli, ["migrate", "database", "status"])

    assert result.exit_code == 1
    assert "phlo.run-evidence: 5/5  current" in result.output
    assert "phlo-api: 4/5  pending 5 (writers stopped)" in result.output

    status["state"] = "pending"
    status["components"][1]["offline_pending"] = []
    result = CliRunner().invoke(cli, ["migrate", "database", "status"])

    assert result.exit_code == 0
    assert "each store applies its own when it first starts" in result.output


def test_migrate_database_status_reports_an_unreachable_docker_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import phlo.upgrade.engine as engine
    from phlo.infrastructure.container_backend import ContainerRuntimeUnavailable

    def unreachable(ctx):
        raise ContainerRuntimeUnavailable("Docker isn't reachable")

    monkeypatch.setattr(engine, "metadata_schema_status", unreachable)

    result = CliRunner().invoke(cli, ["migrate", "database", "status"])

    assert result.exit_code == 1
    assert "Error: Docker isn't reachable" in result.output
    assert not isinstance(result.exception, ContainerRuntimeUnavailable)


def test_migrate_decorators_changes_nothing_when_one_file_cannot_be_read(tmp_path: Path) -> None:
    old = "import phlo\n\n\n@phlo_ingestion(table_name='a')\ndef a():\n    return []\n"
    (tmp_path / "a.py").write_text(old, encoding="utf-8")
    (tmp_path / "b.py").write_text("def broken(:\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ["migrate", "decorators-2026-05", str(tmp_path), "--write"])

    assert result.exit_code == 1
    assert "b.py is not Python that can be read, so no file was changed" in result.output
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == old
