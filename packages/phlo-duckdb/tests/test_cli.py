"""``phlo duckdb query`` prints rows, and says in one line what DuckDB refused."""

from __future__ import annotations

from click.testing import CliRunner
from phlo.capabilities.interfaces import EngineAttachment

from phlo_duckdb.cli import duckdb_group


def test_query_prints_rows(attachment: EngineAttachment) -> None:
    result = CliRunner().invoke(
        duckdb_group, ["query", "SELECT id, name FROM raw.events WHERE id < 3 ORDER BY id"]
    )
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == ["id\tname", "1\ta", "2\tb"]


def test_a_query_duckdb_refuses_is_a_plain_error(attachment: EngineAttachment) -> None:
    result = CliRunner().invoke(duckdb_group, ["query", "SELECT * FROM raw.nothing"])
    assert result.exit_code == 1
    assert "DuckDB could not run the query" in result.output
    assert isinstance(result.exception, SystemExit)
