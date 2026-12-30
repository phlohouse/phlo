"""Metrics runtime tests.

Covers the summary and per-asset numbers read from a run journal, how asset
results say what they wrote, and the core telemetry hook provider.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.specs import MaterializeResult
from phlo.hooks import TelemetryEvent
from phlo.hooks.telemetry import CoreTelemetryHookProvider
from phlo.metrics import collect_asset, collect_summary, known_assets, render_prometheus
from phlo.runs.journal import PRIVATE_RUN_EVENT
from phlo.telemetry import rows_written

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class Journal:
    """Writes runs the way an orchestrator's processes do."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def event(
        self,
        run: str,
        name: str,
        at: datetime,
        *,
        asset: str | None = None,
        outcome: str = "success",
        duration_ms: float | None = None,
        attributes: dict[str, Any] | None = None,
        process: int = 1,
    ) -> None:
        moment = at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        day = self.root / f"{at:%Y-%m-%d}"
        day.mkdir(parents=True, exist_ok=True)
        with (day / f"run-host-{process}.jsonl").open("a") as handle:
            handle.write(
                json.dumps(
                    {
                        "event": name,
                        "outcome": outcome,
                        "started_at": moment,
                        "observed_at": moment,
                        "duration_ms": duration_ms,
                        "attributes": attributes or {},
                        "correlation": {"run_id": run, "asset_key": asset},
                    }
                )
                + "\n"
            )

    def run(
        self,
        run: str,
        at: datetime,
        *,
        seconds: float = 2.0,
        asset: str = "dlt_events",
        outcome: str = "success",
        rows: int | None = None,
        size: int | None = None,
        check: bool | None = None,
    ) -> None:
        """One finished run of one asset."""
        self.event(run, "work.started", at, asset=asset)
        if size is not None:
            self.event(
                run,
                "table.commit",
                at,
                asset=asset,
                attributes={"bytes_written": size, "table_bytes": size * 10},
            )
        if check is not None:
            self.event(run, "quality.check", at, asset=asset, attributes={"passed": check})
        self.event(
            run,
            "pipeline.step",
            at,
            asset=asset,
            outcome=outcome,
            duration_ms=seconds * 500,
            attributes={"dagster_op": asset},
        )
        if outcome == "success":
            attributes = {"rows_out": rows} if rows is not None else {}
            self.event(run, "asset.materialize", at, asset=asset, attributes=attributes)
        self.event(run, "pipeline.run", at, outcome=outcome, duration_ms=seconds * 1000)


@pytest.fixture
def journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "journal")


def _ago(**period: float) -> datetime:
    return NOW - timedelta(**period)


def test_runs_on_a_private_copy_are_left_out(journal: Journal) -> None:
    journal.run("live", _ago(hours=2), rows=10)
    journal.run("try", _ago(hours=1), rows=500)
    journal.event("try", PRIVATE_RUN_EVENT, _ago(hours=1))

    summary = collect_summary(journal.root, now=NOW)
    asset = collect_asset(journal.root, "dlt_events")

    assert (summary.runs, summary.rows_written) == (1, 10)
    assert asset is not None
    assert [run.rows_written for run in asset.runs] == [10]


def test_assets_built_by_one_step_are_told_apart(journal: Journal) -> None:
    from phlo.orchestrators.results import group_step_attributes

    at = _ago(hours=1)
    attributes = group_step_attributes(
        ["orders", "refunds", "later"],
        built=["orders"],
        failed={"refunds": "no refunds"},
        outcomes={"orders": [MaterializeResult(metadata={"transform_duration_ms": 40})]},
    )
    journal.event(
        "g", "pipeline.step", at, outcome="failure", duration_ms=9000, attributes=attributes
    )
    journal.event("g", "asset.materialize", at, asset="orders", attributes={"rows_out": 3})
    journal.event("g", "pipeline.run", at, outcome="failure", duration_ms=9000)

    summary = collect_summary(journal.root, now=NOW)
    orders = collect_asset(journal.root, "orders")
    refunds = collect_asset(journal.root, "refunds")

    assert (summary.assets, summary.assets_ok, summary.assets_failed) == (2, 1, 1)
    assert summary.rows_written == 3
    assert orders is not None and refunds is not None
    assert collect_asset(journal.root, "later") is None
    assert (orders.runs[0].status, orders.runs[0].duration_seconds) == ("ok", 0.04)
    # The step took nine seconds; nothing says how much of that was this asset's.
    assert (refunds.runs[0].status, refunds.runs[0].duration_seconds) == ("failed", None)


def _group_step(journal: Journal, run: str, *, error: bool = True, **about: Any) -> None:
    from phlo.orchestrators.results import group_step_attributes

    outcome = "failure" if error else "success"
    attributes = group_step_attributes(["orders", "refunds", "later"], **about)
    at = _ago(hours=1)
    journal.event(
        run, "pipeline.step", at, outcome=outcome, duration_ms=9000, attributes=attributes
    )
    journal.event(run, "pipeline.run", at, outcome=outcome, duration_ms=9000)


def test_an_asset_its_group_left_out_has_no_run(journal: Journal) -> None:
    journal.event("g", "pipeline.step", _ago(hours=1), asset="orders", duration_ms=40)
    _group_step(journal, "g", built=["orders"], failed={"refunds": "no refunds"})

    summary = collect_summary(journal.root, now=NOW)
    orders = collect_asset(journal.root, "orders")
    refunds = collect_asset(journal.root, "refunds")

    assert (summary.assets, summary.assets_ok, summary.assets_failed) == (2, 1, 1)
    assert orders is not None and refunds is not None
    assert (orders.runs[0].status, orders.runs[0].duration_seconds) == ("ok", 0.04)
    # The step took nine seconds; nothing says how much of that was this asset's.
    assert (refunds.runs[0].status, refunds.runs[0].duration_seconds) == ("failed", None)
    assert collect_asset(journal.root, "later") is None


def test_a_group_that_failed_as_a_whole_fails_each_asset(journal: Journal) -> None:
    _group_step(journal, "g")
    summary = collect_summary(journal.root, now=NOW)
    assert (summary.assets, summary.assets_failed) == (3, 3)


def test_a_step_cut_off_by_a_cancel_did_not_fail(journal: Journal) -> None:
    at = _ago(hours=1)
    stopped = {"step": "materialize", "stopped": True}
    journal.event("c", "pipeline.step", at, asset="orders", outcome="failure", attributes=stopped)
    journal.event("c", "pipeline.run", at, outcome="cancelled")

    orders = collect_asset(journal.root, "orders")

    assert orders is not None and orders.runs[0].status == "cancelled"
    assert collect_summary(journal.root, now=NOW).assets_failed == 0


def test_a_check_with_its_own_step_adds_no_build_time(journal: Journal) -> None:
    at = _ago(hours=1)
    for spent, attributes in ((2000, {"step": "materialize"}), (500, {"check": "sane"})):
        journal.event(
            "k", "pipeline.step", at, asset="orders", duration_ms=spent, attributes=attributes
        )

    orders = collect_asset(journal.root, "orders")

    assert orders is not None and orders.runs[0].duration_seconds == 2.0


def test_summary_counts_runs_rows_bytes_and_durations(journal: Journal) -> None:
    journal.run("a", _ago(hours=3), seconds=1, rows=10, size=100)
    journal.run("b", _ago(hours=2), seconds=3, rows=5, size=50)
    journal.run("c", _ago(hours=1), seconds=2, asset="dlt_broken", outcome="failure")

    summary = collect_summary(journal.root, now=NOW)

    assert (summary.runs, summary.runs_ok, summary.runs_failed) == (3, 2, 1)
    assert (summary.rows_written, summary.bytes_written) == (15, 150)
    assert summary.asset_writes == 2
    assert summary.p50_duration_seconds == 2.0
    assert summary.p95_duration_seconds == pytest.approx(2.9)
    assert (summary.assets, summary.assets_ok, summary.assets_failed) == (2, 1, 1)


def test_summary_only_covers_runs_started_in_the_period(journal: Journal) -> None:
    journal.run("old", _ago(hours=25), rows=1000)
    journal.run("new", _ago(hours=23), rows=1)

    assert collect_summary(journal.root, now=NOW).rows_written == 1
    assert collect_summary(journal.root, period_hours=48, now=NOW).rows_written == 1001


def test_numbers_nothing_recorded_are_unknown_not_zero(journal: Journal) -> None:
    journal.run("a", _ago(hours=1), rows=0)
    journal.run("b", _ago(hours=1), asset="view")

    summary = collect_summary(journal.root, now=NOW)

    assert summary.rows_written == 0
    assert (summary.asset_writes, summary.asset_writes_with_rows) == (2, 1)
    assert summary.bytes_written is None


def test_summary_without_runs(journal: Journal) -> None:
    summary = collect_summary(journal.root, now=NOW)
    assert summary.runs == 0
    assert summary.rows_written is None
    assert summary.p50_duration_seconds is None
    assert summary.recorded_since is None


def test_asset_status_is_its_last_finished_run(journal: Journal) -> None:
    journal.run("a", _ago(hours=5), outcome="failure")
    journal.run("b", _ago(hours=4), check=False)
    journal.event("c", "work.started", _ago(minutes=1), asset="dlt_events")

    summary = collect_summary(journal.root, now=NOW)

    assert summary.runs_running == 1
    assert (summary.assets_ok, summary.assets_warning, summary.assets_failed) == (0, 1, 0)


def test_step_that_passed_on_a_retry_did_not_fail(journal: Journal) -> None:
    # The two tries are written by different processes, the later one to the
    # file that sorts first.
    step = {"dagster_op": "dlt_events"}
    journal.event(
        "a",
        "pipeline.step",
        _ago(minutes=9),
        asset="dlt_events",
        outcome="failure",
        duration_ms=1000,
        attributes=step,
        process=2,
    )
    journal.event(
        "a",
        "pipeline.step",
        _ago(minutes=8),
        asset="dlt_events",
        duration_ms=2000,
        attributes=step,
        process=1,
    )
    journal.event("a", "pipeline.run", _ago(minutes=7), duration_ms=5000)

    metrics = collect_asset(journal.root, "dlt_events")

    assert metrics is not None
    assert metrics.runs[0].status == "ok"
    assert metrics.runs[0].duration_seconds == 3.0


def test_run_reported_twice_keeps_its_own_duration(journal: Journal) -> None:
    journal.run("a", _ago(hours=1), seconds=2)
    # The later report is in the file that is read first.
    journal.event("a", "pipeline.run", _ago(minutes=30), duration_ms=90_000, process=0)

    assert collect_summary(journal.root, now=NOW).p99_duration_seconds == 2.0


def test_asset_metrics_average_its_recent_runs(journal: Journal) -> None:
    journal.run("a", _ago(days=3), rows=10, size=100, seconds=2)
    journal.run("b", _ago(days=2), outcome="failure", seconds=4)
    journal.run("c", _ago(days=1), rows=20, size=300, seconds=6)
    journal.run("other", _ago(hours=1), asset="dlt_other", rows=999)

    metrics = collect_asset(journal.root, "dlt_events")

    assert metrics is not None
    assert [run.run_id for run in metrics.runs] == ["c", "b", "a"]
    assert [run.rows_written for run in metrics.runs] == [20, None, 10]
    assert metrics.average_rows_per_run == 15
    assert metrics.average_duration_seconds == 2.0
    assert metrics.failure_rate == pytest.approx(1 / 3)
    assert metrics.table_bytes == 3000

    last = collect_asset(journal.root, "dlt_events", runs=1)
    assert last is not None and [run.run_id for run in last.runs] == ["c"]


def test_table_size_is_not_taken_from_an_older_write(journal: Journal) -> None:
    journal.run("a", _ago(days=2), size=100)
    journal.run("b", _ago(days=1), rows=1)
    journal.run("c", _ago(hours=1), outcome="failure")

    metrics = collect_asset(journal.root, "dlt_events")

    assert metrics is not None and metrics.table_bytes is None


def test_asset_without_runs_is_not_an_empty_answer(journal: Journal) -> None:
    journal.run("a", _ago(hours=1))
    assert collect_asset(journal.root, "nope") is None
    assert known_assets(journal.root) == ["dlt_events"]


def test_prometheus_text_leaves_out_unknown_numbers(journal: Journal) -> None:
    journal.run("a", _ago(hours=1), rows=7)
    text = render_prometheus(collect_summary(journal.root, now=NOW))
    assert 'phlo_runs{period_hours="24",status="ok"} 1' in text
    assert 'phlo_rows_written{period_hours="24"} 7' in text
    assert "phlo_bytes_written" not in text


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"rows_inserted": 3, "rows_deleted": 1}, 3),
        ({"rows_inserted": 3, "rows_updated": 2, "rows_unchanged": 9}, 5),
        # A table's total is not what the run wrote.
        ({"rows_inserted": 3, "dagster/row_count": 1000}, 3),
        ({"rows_loaded": 0, "status": "no_data"}, 0),
        ({"rows_merged": 4}, 4),
        ({"rows_out": 6}, 6),
        ({"dagster/row_count": 8, "row_count": 8}, None),
        ({"rows_inserted": None}, None),
        ({"rows_out": True}, None),
        ({}, None),
    ],
)
def test_rows_written_reads_what_each_engine_reports(
    metadata: dict[str, Any], expected: int | None
) -> None:
    assert rows_written(metadata) == expected


def test_core_telemetry_hook_provider_records_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = CoreTelemetryHookProvider()
    sink = tmp_path / "telemetry.jsonl"
    monkeypatch.setattr(provider._recorder, "path", sink)

    provider._handle_telemetry(
        TelemetryEvent(
            event_type="telemetry.metric",
            name="test.metric",
            value=1,
        )
    )

    records = [json.loads(line) for line in sink.read_text().splitlines()]
    assert [record["name"] for record in records] == ["test.metric"]


def test_core_telemetry_hook_provider_ignores_non_telemetry_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = CoreTelemetryHookProvider()
    sink = tmp_path / "telemetry.jsonl"
    monkeypatch.setattr(provider._recorder, "path", sink)

    provider._handle_telemetry({"event_type": "telemetry.log"})

    assert not sink.exists()
