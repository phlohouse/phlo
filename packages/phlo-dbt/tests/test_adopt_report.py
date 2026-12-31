"""What ``phlo dbt adopt`` prints, compared whole."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.sql_portability import PortabilityIssue

from phlo_dbt.adopt import AdoptReport
from phlo_dbt.cli_adopt import _print_report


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
        == "Changed\n  dbt_project.yml: profile set to phlo\n\nRewritten for Trino\n  models/a.sql\n  models/b.sql\n\n2 statements to rewrite by hand\n  models/c.sql: statement 2: QUALIFY is unknown\n      Trino form: SELECT 1\n  models/d.sql: statement 1: no such function\n\nSource tables that the models read\n  raw.orders\nLoad each into the lakehouse under the same schema, for example with Sling or dlt. The models run after the load.\n\n✓ Adopted /old/shop\n\n  Folder        domains/dbt\n  SQL           written for Snowflake, run on Trino\n  Files         7 copied, without target/, dbt_packages/, logs/ and profiles\n  As they are   3 SQL files\n  Notes         Take care.\n\n  phlo dbt compile                  see that dbt reads the project\n  phlo dbt portability --compiled   check the SQL that dbt makes\n  phlo run                          build the models"
    )


def test_a_dry_run_outside_the_lakehouse_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    report = AdoptReport(Path("/old"), Path("/elsewhere"), "duckdb", "duckdb", dry_run=True)

    _print_report(report, Path("/lake"))

    assert (
        shown(capsys.readouterr().out)
        == "✓ Nothing has changed yet. This would adopt /old\n\n  Folder        /elsewhere\n  SQL           written for DuckDB, run on DuckDB\n  Files         0 copied, without target/, dbt_packages/, logs/ and profiles\n  As they are   0 SQL files\n\n  phlo dbt compile                  see that dbt reads the project\n  phlo dbt portability --compiled   check the SQL that dbt makes\n  phlo run                          build the models"
    )


def shown(text: str) -> str:
    return text.rstrip("\n")
