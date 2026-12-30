"""``phlo duckdb query`` prints rows, and says in one line what DuckDB refused."""

from __future__ import annotations

import csv
import io
import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo_duckdb.cli import duckdb_group

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import EngineAttachment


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


def test_csv_reads_back_as_the_values(attachment: EngineAttachment) -> None:
    result = CliRunner().invoke(
        duckdb_group,
        ["query", "--format", "csv", "SELECT 'a,b' AS \"x,y\", 'say \"hi\"' AS q, e'1\n2' AS n"],
    )
    assert result.exit_code == 0, result.output
    assert list(csv.reader(io.StringIO(result.output))) == [
        ["x,y", "q", "n"],
        ["a,b", 'say "hi"', "1\n2"],
    ]


@pytest.mark.parametrize(
    ("option", "expected"),
    [(["--format", "csv"], "a\n0.000000000\n"), (["--json"], '[{"a": "0.000000000"}]\n')],
)
def test_a_decimal_zero_reads_as_a_zero(
    attachment: EngineAttachment, option: list[str], expected: str
) -> None:
    result = CliRunner().invoke(duckdb_group, ["query", *option, "SELECT 0::DECIMAL(38, 9) AS a"])
    assert result.output == expected


def test_json_keeps_columns_of_the_same_name(attachment: EngineAttachment) -> None:
    result = CliRunner().invoke(
        duckdb_group, ["query", "--json", "SELECT 1 AS id, 2 AS id, 3 AS id_1, 4 AS id"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == [{"id": 1, "id_2": 2, "id_1": 3, "id_3": 4}]
