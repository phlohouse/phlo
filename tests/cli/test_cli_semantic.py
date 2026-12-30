"""``phlo semantic``: validate, list, compile and publish from the project's domains."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo.cli.commands import _query_client as query_client
from phlo.cli.commands import semantic as semantic_cli
from phlo.semantic.sinks import SemanticPublishReport, SemanticSinkUnavailable

if TYPE_CHECKING:
    from pathlib import Path

LAYER = """
semantic_models:
  - name: orders
    table: marts.orders
    dimensions:
      - {name: status}
    measures:
      - {name: order_total, agg: sum, expr: amount}
metrics:
  - {name: revenue, type: simple, measure: order_total, description: Money in}
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (tmp_path / "domains/shop/metrics" / "shop.yml").write_text(LAYER)
    return tmp_path


def _run(*args: str):
    return CliRunner().invoke(semantic_cli.semantic_group, list(args))


def test_validate_and_list(project: Path) -> None:
    result = _run("validate")
    assert result.exit_code == 0, result.output
    assert "1 model(s), 1 metric(s)" in result.output
    listed = _run("list", "--json")
    data = json.loads(listed.output)["data"]
    assert data["dimensions"] == ["status"]
    assert data["metrics"][0]["name"] == "revenue"


def test_compile_writes_the_named_dialect(project: Path) -> None:
    result = _run("compile", "--dialect", "trino", "-m", "revenue", "-b", "status", "--limit", "3")
    assert result.exit_code == 0, result.output
    assert 'SUM("orders".amount)' in result.output and "LIMIT 3" in result.output
    sql = _run(
        "compile", "--dialect", "duckdb", "--sql", "SELECT status, revenue FROM semantic.metrics"
    )
    assert sql.exit_code == 0 and "GROUP BY 1" in sql.output


def test_errors_fail_with_a_reason(project: Path, tmp_path: Path) -> None:
    unknown = _run("compile", "--dialect", "trino", "-m", "nope", "--json")
    assert unknown.exit_code == 1
    assert json.loads(unknown.output)["reason_code"] == "invalid_query"
    (tmp_path / "domains/shop/metrics" / "shop.yml").unlink()
    missing = _run("validate")
    assert missing.exit_code == 1 and "no semantic layer" in missing.output


def test_publish_goes_to_every_installed_sink(project: Path, monkeypatch) -> None:
    class Sink:
        display_name = "Example"

        def publish(self, layer, *, dry_run=False):
            return SemanticPublishReport(sink="example", created=["orders"], dry_run=dry_run)

    class Down:
        display_name = "Down"

        def publish(self, layer, *, dry_run=False):
            raise SemanticSinkUnavailable("unreachable")

    monkeypatch.setattr("phlo.semantic.sinks.semantic_sinks", lambda: {"example": Sink()})
    result = _run("publish", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "would publish 1 new" in result.output
    monkeypatch.setattr("phlo.semantic.sinks.semantic_sinks", lambda: {"down": Down()})
    failed = _run("publish")
    assert failed.exit_code == 1 and "down: unreachable" in failed.output
    monkeypatch.setattr("phlo.semantic.sinks.semantic_sinks", dict)
    none = _run("publish")
    assert none.exit_code == 1 and "No installed BI tool" in none.output


def test_query_runs_in_the_rendered_query_engine_client(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from phlo.plugins.discovery import services

    phlo_dir = project / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  api: {}\n  orchestrator: {}\n")
    found = {
        "api": SimpleNamespace(client_of=["query_engine"]),
        "orchestrator": SimpleNamespace(client_of=["telemetry"]),
        "notebook": SimpleNamespace(client_of=["query_engine"]),
    }
    monkeypatch.setattr(services.ServiceDiscovery, "discover", lambda self: found)

    assert query_client.query_client_service(phlo_dir) == "api"

    (phlo_dir / "docker-compose.yml").write_text("services:\n  orchestrator: {}\n")
    assert query_client.query_client_service(phlo_dir) is None


def test_sql_and_options_together_are_refused(project: Path) -> None:
    sql = "SELECT revenue FROM semantic.metrics"
    for more in (["--limit", "1"], ["-w", "status = 'x'"], ["--limit", "0"]):
        result = _run("compile", "--dialect", "duckdb", "--sql", sql, *more)
        assert result.exit_code == 2 and "either --sql" in result.output
