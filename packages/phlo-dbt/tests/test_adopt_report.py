"""What ``phlo dbt adopt`` prints, compared whole."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from phlo.sql_portability import PortabilityIssue

from phlo_dbt.adopt import AdoptReport
from phlo_dbt.cli_adopt import _print_report

if TYPE_CHECKING:
    import pytest


def test_everything_that_adopting_did_is_printed(capsys: pytest.CaptureFixture[str]) -> None:
    report = AdoptReport(
        source=Path("/old/shop"),
        destination=Path("/lake/domains/dbt"),
        read="snowflake",
        write="trino",
        files=7,
        ported=["models/a.sql", "models/b.sql"],
        portable=3,
        hand_port=[
            PortabilityIssue("models/c.sql", 2, "QUALIFY is unknown", "SELECT 1"),
            PortabilityIssue("models/d.sql", 1, "no such function"),
        ],
        edits=["dbt_project.yml: profile set to phlo"],
        sources=["raw.orders"],
        notes=["Take care."],
    )

    _print_report(report, Path("/lake"))

    assert (
        shown(capsys.readouterr().out)
        == """\
Adopted /old/shop into domains/dbt (Snowflake SQL, run on Trino).
  Copied 7 file(s); left out target/, dbt_packages/, logs/ and profiles.
  dbt_project.yml: profile set to phlo
  Rewrote 2 SQL file(s) for Trino:
    models/a.sql
    models/b.sql
  3 SQL file(s) already run unchanged.
Port by hand (2 statement(s)):
  models/c.sql: statement 2: QUALIFY is unknown
      Trino form: SELECT 1
  models/d.sql: statement 1: no such function
Notes:
  Take care.
The project reads these source tables; load each into the lakehouse under the same schema (with an ingestion asset, for example Sling or dlt), and the models run after the load:
  raw.orders
Next: phlo dbt compile, then phlo dbt portability --compiled, then phlo run."""
    )


def test_a_dry_run_outside_the_lakehouse_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    report = AdoptReport(Path("/old"), Path("/elsewhere"), "duckdb", "duckdb", dry_run=True)

    _print_report(report, Path("/lake"))

    assert (
        shown(capsys.readouterr().out)
        == """\
Would adopt /old into /elsewhere (DuckDB SQL, run on DuckDB).
  Copied 0 file(s); left out target/, dbt_packages/, logs/ and profiles.
  0 SQL file(s) already run unchanged.
Next: phlo dbt compile, then phlo dbt portability --compiled, then phlo run."""
    )


def shown(text: str) -> str:
    return text.rstrip("\n")
