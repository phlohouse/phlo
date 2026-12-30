"""Metrics CLI tests: what each command prints, exports and refuses."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands.metrics import _format_bytes, metrics_group

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    return tmp_path


@pytest.fixture
def recorded(project: Path) -> Path:
    """A project whose last hour holds one run of ``dlt_events`` that wrote 1,234 rows."""
    at = datetime.now(UTC) - timedelta(minutes=5)
    moment = at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    day = project / ".phlo" / "runs" / "journal" / f"{at:%Y-%m-%d}"
    day.mkdir(parents=True)
    events = [
        ("pipeline.step", 1500, "dlt_events", {"dagster_op": "dlt_events"}),
        ("asset.materialize", 0, "dlt_events", {"rows_out": 1234}),
        ("pipeline.run", 2000, None, {}),
    ]
    (day / "run-host-1.jsonl").write_text(
        "".join(
            json.dumps(
                {
                    "event": name,
                    "outcome": "success",
                    "started_at": moment,
                    "observed_at": moment,
                    "duration_ms": duration,
                    "attributes": attributes,
                    "correlation": {"run_id": "4e09d3ba-1", "asset_key": asset},
                }
            )
            + "\n"
            for name, duration, asset, attributes in events
        )
    )
    return project


def _run(*args: str) -> Result:
    return CliRunner().invoke(metrics_group, list(args))


def test_format_bytes() -> None:
    assert _format_bytes(0) == "0 B"
    assert _format_bytes(1024) == "1.00 KB"
    assert _format_bytes(1024 * 1024) == "1.00 MB"


def test_summary_prints_recorded_runs(recorded: Path) -> None:
    result = _run("summary")
    assert result.exit_code == 0, result.output
    assert "1,234" in result.output
    assert "2.00s" in result.output
    # Nothing recorded a size, which is not the same as zero bytes.
    assert "not recorded" in result.output


def test_summary_of_only_failed_runs_prints_no_recorded_zero(recorded: Path) -> None:
    (journal,) = (recorded / ".phlo" / "runs" / "journal").glob("*/*.jsonl")
    failed = [
        json.loads(line) | {"outcome": "failure"}
        for line in journal.read_text().splitlines()
        if "asset.materialize" not in line
    ]
    journal.write_text("".join(json.dumps(event) + "\n" for event in failed))

    lines = _run("summary").output.splitlines()

    for label in ("Rows written", "Data written"):
        (line,) = [line for line in lines if label in line]
        assert "not recorded" in line


def test_summary_says_when_nothing_ran(project: Path) -> None:
    result = _run("summary")
    assert result.exit_code == 0, result.output
    assert "No runs recorded in the last 24 hours." in result.output


def test_summary_json(recorded: Path) -> None:
    result = _run("summary", "--period", "2d", "--json")
    data = json.loads(result.output)["data"]
    assert data["period_hours"] == 48
    assert (data["runs"], data["runs_ok"], data["rows_written"]) == (1, 1, 1234)
    assert data["bytes_written"] is None


@pytest.mark.parametrize("period", ["bogus", "0h", "-3h", "24", "99999999w"])
def test_unreadable_period_is_refused(recorded: Path, period: str) -> None:
    result = _run("summary", f"--period={period}")
    assert result.exit_code == 2
    assert "is not a period" in result.output


def test_asset_prints_its_runs(recorded: Path) -> None:
    result = _run("asset", "dlt_events")
    assert result.exit_code == 0, result.output
    assert "4e09d3ba" in result.output
    assert "1,234" in result.output


def test_asset_needs_a_run_to_show(recorded: Path) -> None:
    assert _run("asset", "dlt_events", "--runs", "0").exit_code == 2


def test_unknown_asset_is_an_error_with_a_suggestion(recorded: Path) -> None:
    result = _run("asset", "dlt_event")
    assert result.exit_code == 1
    assert "Did you mean: dlt_events?" in result.output


def test_export_formats(recorded: Path, tmp_path: Path) -> None:
    out = tmp_path / "metrics.out"
    assert _run("export", "--output", str(out)).exit_code == 0
    exported = json.loads(out.read_text(encoding="utf-8"))
    assert exported["rows_written"] == 1234
    assert "exported_at" in exported

    assert _run("export", "--format", "csv", "--output", str(out)).exit_code == 0
    with out.open(newline="", encoding="utf-8") as handle:
        (row,) = csv.DictReader(handle)
    assert (row["runs"], row["bytes_written"]) == ("1", "")

    assert _run("export", "--format", "prometheus", "--output", str(out)).exit_code == 0
    text = out.read_text(encoding="utf-8")
    assert 'phlo_rows_written{period_hours="24"} 1234' in text
    assert "phlo_iceberg_maintenance" in text


def test_outside_a_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    result = _run("summary")
    assert result.exit_code == 1
    assert "not a phlo project" in result.output
