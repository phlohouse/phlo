"""What ``phlo metrics`` prints, compared whole, and the numbers in its own units."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from phlo.cli.commands import metrics as cli
from phlo.metrics import AssetMetrics, RunMetrics, SummaryMetrics


def shown(monkeypatch: pytest.MonkeyPatch, found: Any, *arguments: str) -> str:
    """The output without the blanks that a table's title ends in."""
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setattr(cli, "_root", Path)
    monkeypatch.setattr(cli, "collect_summary", lambda _root, **_: found)
    monkeypatch.setattr(cli, "collect_asset", lambda _root, _name, **_: found)
    result = CliRunner().invoke(cli.metrics_group, list(arguments))
    assert result.exit_code == 0, result.output
    return "\n".join(line.rstrip() for line in result.output.splitlines())


def test_a_summary_is_printed_whole(monkeypatch) -> None:
    found = SummaryMetrics(
        period_hours=48,
        recorded_since="9999-01-01",
        runs=8,
        runs_ok=4,
        runs_failed=2,
        runs_cancelled=1,
        runs_running=1,
        asset_writes=1500,
        asset_writes_with_rows=1500,
        asset_writes_with_bytes=1200,
        rows_written=12_000,
        bytes_written=3_000_000,
        p50_duration_seconds=1,
        p95_duration_seconds=2.345,
        assets=9,
        assets_ok=5,
        assets_warning=3,
        assets_failed=1,
    )
    assert (
        shown(monkeypatch, found, "summary", "--period", "2d")
        == """\
                            Runs in the last 2 days
┌──────────────────────┬───────────────────────────────────────────────────────┐
│ Runs                 │ 8                                                     │
│   ok                 │ 4 (50%)                                               │
│   failed             │ 2 (25%)                                               │
│   cancelled          │ 1 (12%)                                               │
│   running            │ 1 (12%)                                               │
├──────────────────────┼───────────────────────────────────────────────────────┤
│ Rows written         │ 12,000                                                │
│ Data written         │ 2.86 MB (from 1,200 of 1,500 asset writes; the rest   │
│                      │ reported none)                                        │
├──────────────────────┼───────────────────────────────────────────────────────┤
│ Run duration p50     │ 1.00s                                                 │
│ Run duration p95     │ 2.35s                                                 │
│ Run duration p99     │ not recorded                                          │
├──────────────────────┼───────────────────────────────────────────────────────┤
│ Assets run           │ 9                                                     │
│   last run ok        │ 5                                                     │
│   ok, a check failed │ 3                                                     │
│   last run failed    │ 1                                                     │
└──────────────────────┴───────────────────────────────────────────────────────┘
The period starts before the first recorded day, 9999-01-01."""
    )


def test_what_did_not_happen_has_no_line_of_its_own(monkeypatch) -> None:
    found = SummaryMetrics(period_hours=24, runs=1, runs_ok=1)
    lines = shown(monkeypatch, found, "summary").splitlines()
    assert [line.split("│")[1].strip() for line in lines if line.startswith("│")][:4] == [
        "Runs",
        "ok",
        "failed",
        "Rows written",
    ]


def test_no_runs_are_said_in_words(monkeypatch) -> None:
    found = SummaryMetrics(period_hours=24, recorded_since="9999-01-01")
    assert (
        shown(monkeypatch, found, "summary")
        == """\
No runs recorded in the last 24 hours.
Runs appear here once something is materialized.
The period starts before the first recorded day, 9999-01-01."""
    )


def test_an_asset_is_printed_whole(monkeypatch) -> None:
    found = AssetMetrics(
        asset_name="orders",
        runs=[
            RunMetrics("0123456789abcdef", "2026", "ok", 1.5, 1200, 2048),
            RunMetrics("f" * 16, "2026", "failed"),
        ],
        average_duration_seconds=1.25,
        failure_rate=0.5,
        average_rows_per_run=1200.4,
        table_bytes=5000,
    )
    assert (
        shown(monkeypatch, found, "asset", "orders")
        == """\
                 orders
┌────────────────────────────┬─────────┐
│ Last run                   │ ok      │
│ Last duration              │ 1.50s   │
│ Average duration           │ 1.25s   │
│ Failure rate               │ 50.0%   │
│ Average rows per run       │ 1,200   │
│ Table size after last load │ 4.88 KB │
└────────────────────────────┴─────────┘

                         Last 2 runs
┏━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┓
┃ Run      ┃ Status ┃ Duration ┃ Rows written ┃ Data written ┃
┡━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━┩
│ 01234567 │ ok     │    1.50s │        1,200 │      2.00 KB │
│ ffffffff │ failed │        - │            - │            - │
└──────────┴────────┴──────────┴──────────────┴──────────────┘"""
    )


def test_an_asset_says_what_was_not_recorded(monkeypatch) -> None:
    found = AssetMetrics("orders", runs=[RunMetrics("f" * 16, "2026", "running")])
    assert (
        shown(monkeypatch, found, "asset", "orders")
        == """\
                   orders
┌────────────────────────────┬──────────────┐
│ Last run                   │ running      │
│ Last duration              │ not recorded │
│ Average duration           │ not recorded │
│ Failure rate               │ not recorded │
│ Average rows per run       │ not recorded │
│ Table size after last load │ not recorded │
└────────────────────────────┴──────────────┘

                           Last run
┏━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┓
┃ Run      ┃ Status  ┃ Duration ┃ Rows written ┃ Data written ┃
┡━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━┩
│ ffffffff │ running │        - │            - │            - │
└──────────┴─────────┴──────────┴──────────────┴──────────────┘"""
    )


@pytest.mark.parametrize(
    ("size", "said"),
    [
        (1023, "1023 B"),
        (1536, "1.50 KB"),
        (3 * 1024**3, "3.00 GB"),
        (1024**4, "1.00 TB"),
        (2 * 1024**5, "2.00 PB"),
    ],
)
def test_a_size_is_said_in_its_unit(size: int, said: str) -> None:
    assert cli._format_bytes(size) == said


@pytest.mark.parametrize(
    ("period", "hours"),
    [("1h", 1), (" 24h ", 24), ("7d", 168), ("2w", 336), ("3660d", 87_840)],
)
def test_a_period_is_a_number_of_hours(period: str, hours: int) -> None:
    assert cli._hours(None, None, period) == hours  # type: ignore[arg-type]  # reason: unused


@pytest.mark.parametrize("period", ["0h", "3661d", "1", "h", "-1h", "1m"])
def test_another_period_is_refused(period: str) -> None:
    result = CliRunner().invoke(cli.metrics_group, ["summary", "--period", period])
    assert result.exit_code == 2
    assert "is not a period; use hours, days or weeks: 24h, 7d, 2w." in result.output


@pytest.mark.parametrize(
    ("hours", "said"),
    [(1, "1 hour"), (24, "24 hours"), (25, "25 hours"), (48, "2 days")],
)
def test_a_period_is_said_as_people_do(hours: int, said: str) -> None:
    assert cli._period_text(hours) == said
