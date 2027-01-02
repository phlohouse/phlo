"""Commands that change something are in the audit log, and in an evidence pack."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from phlo.audit.operations import append_operation, operations_log, read_operations
from phlo.cli.authorization_wrappers import (
    enforce_surface_mutation_authorization,
    require_mutation_authorization,
)
from phlo.cli.commands.evidence_database import DatabaseUnreadableError
from phlo.cli.main import cli
from phlo.compliance.evidence.database import nothing


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_EVIDENCE_HMAC_KEY", "a-key-for-this-test")
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    return tmp_path


@click.command()
@click.argument("name")
@click.argument("value", required=False)
@click.option("--dry-run", is_flag=True)
@require_mutation_authorization("thing.set", when=lambda given: not given["dry_run"])
def change(name: str, value: str | None, dry_run: bool) -> None:
    if name == "broken":
        raise click.ClickException("no")


@click.command()
@click.argument("table")
def sweep(table: str) -> None:
    enforce_surface_mutation_authorization("thing.sweep", lambda: None)


def records(root: Path) -> list[dict]:
    return read_operations(operations_log(root))


def test_a_command_is_recorded_with_who_ran_it_and_how_it_ended(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.cli.command_log.local_user", lambda: "sam")
    run = CliRunner().invoke
    run(change, ["PASSWORD", "hunter2"])
    run(change, ["broken"])
    run(change, ["PASSWORD", "--dry-run"])
    run(sweep, ["raw.orders"])

    found = records(project)
    assert [(r["operation"], r["target"], r["result"]["status"]) for r in found] == [
        ("thing.set", "PASSWORD", "succeeded"),
        ("thing.set", "broken", "failed"),
        ("thing.sweep", "raw.orders", "succeeded"),
    ]
    assert {r["subject"] for r in found} == {"sam"}
    assert "hunter2" not in operations_log(project).read_text()


def test_nothing_is_written_outside_a_project(project: Path) -> None:
    (project / "phlo.yaml").unlink()
    CliRunner().invoke(change, ["a"])
    assert not (project / ".phlo").exists()


def test_a_log_that_cannot_be_written_does_not_fail_the_command(project: Path) -> None:
    (project / ".phlo").write_text("a file where the folder should be")
    assert CliRunner().invoke(change, ["a"]).exit_code == 0


def test_audit_query_reads_the_rotated_files_and_says_when_there_is_nothing(project: Path) -> None:
    empty = CliRunner().invoke(cli, ["audit", "query"])
    assert empty.stdout == ""
    assert "No records found" in empty.stderr

    log = operations_log(project)
    append_operation(log, {"operation": "new"})
    log.with_name("operations.jsonl.1").write_text('{"operation": "older"}\n')
    log.with_name("operations.jsonl.10").write_text('{"operation": "oldest"}\nbroken\n')
    assert [r.get("operation") for r in records(project)] == ["oldest", None, "older", "new"]


def test_an_evidence_pack_holds_the_project_without_further_options(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signed = [{"signature_id": "s1", "signer_subject": "kim"}]
    monkeypatch.setattr(
        "phlo.cli.commands.compliance.read_project_database",
        lambda project_id: {**nothing(), "signatures": signed},
    )
    CliRunner().invoke(change, ["a"])

    result = CliRunner().invoke(
        cli, ["compliance", "export-evidence", "--output", "evidence.zip", "--created-by", "kim"]
    )

    assert result.exit_code == 0, result.output
    with zipfile.ZipFile("evidence.zip") as pack:
        assert json.loads(pack.read("audit_records.jsonl"))["operation"] == "thing.set"
        assert json.loads(pack.read("signatures.jsonl")) == signed[0]
        assert json.loads(pack.read("system_manifest.json"))["packages"]["phlo"]


def test_a_database_that_cannot_be_read_stops_the_export(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(project_id: str | None) -> None:
        raise DatabaseUnreadableError("connection refused")

    monkeypatch.setattr("phlo.cli.commands.compliance.read_project_database", unavailable)
    asked = ["compliance", "export-evidence", "--output", "evidence.zip", "--created-by", "kim"]

    refused = CliRunner().invoke(cli, asked)
    assert refused.exit_code == 1
    assert "--without-database" in refused.output
    assert not Path("evidence.zip").exists()

    assert CliRunner().invoke(cli, [*asked, "--without-database"]).exit_code == 0


@pytest.mark.parametrize("set_up", [True, False])
def test_a_refusal_does_not_make_a_project_look_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, set_up: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    if set_up:
        (tmp_path / ".phlo").mkdir()
    result = CliRunner().invoke(cli, ["services", "add", "nobody", "--no-start"])
    assert result.exit_code == 1
    assert (tmp_path / ".phlo").exists() is set_up
    assert operations_log(tmp_path).exists() is set_up
