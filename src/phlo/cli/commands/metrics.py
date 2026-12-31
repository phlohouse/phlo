"""Core metrics CLI commands.

Prints how recent runs went, for the whole project or one asset, and exports
the same numbers to JSON, CSV or Prometheus text. The numbers come from the
project's run journal (see :mod:`phlo.metrics`), so no service has to be up.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import csv
import difflib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import click

from phlo.cli import show
from phlo.cli.output import json_envelope, user_error
from phlo.metrics import (
    AssetMetrics,
    SummaryMetrics,
    collect_asset,
    collect_summary,
    known_assets,
    render_prometheus,
)
from phlo.runs import journal

_PERIOD = re.compile(r"(\d+)([hdw])")
_HOURS = {"h": 1, "d": 24, "w": 24 * 7}
_UNKNOWN = "not recorded"


def _hours(_ctx: click.Context, _param: click.Parameter, value: str) -> int:
    """The hours a period such as ``24h``, ``7d`` or ``2w`` stands for; refuse anything else."""
    match = _PERIOD.fullmatch(value.strip())
    hours = int(match[1]) * _HOURS[match[2]] if match else 0
    # Ten years: far past any journal, and short of dates before year 1.
    if not 0 < hours <= 10 * 366 * 24:
        raise click.BadParameter(
            f"'{value}' is not a period; use hours, days or weeks: 24h, 7d, 2w."
        )
    return hours


_period_option = click.option(
    "--period",
    type=str,
    callback=_hours,
    default="24h",
    show_default=True,
    help="How far back to look (e.g., 24h, 7d, 2w).",
)


def _root() -> Path:
    root = journal.journal_root()
    if root is None:
        raise user_error(
            "this directory is not a phlo project",
            details=["Run the command from the project folder (the one holding .phlo)."],
        )
    return root


@click.group(name="metrics")
def metrics_group() -> None:
    """How recent runs went: counts, durations, and data written."""


@metrics_group.command(name="summary")
@_period_option
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def metrics_summary(period: int, output_json: bool) -> None:
    """Show runs, durations, and data written across the project."""
    metrics = collect_summary(_root(), period_hours=period)
    if output_json:
        show.raw(json_envelope(data=metrics.to_dict()))
        return
    if not metrics.runs:
        show.line(f"No run in the last {_period_text(period)}.")
        _note_history(metrics)
        return
    runs = ", ".join(
        f"{count:,} {label} ({count / metrics.runs:.0%})"
        for label, count in (
            ("ok", metrics.runs_ok),
            ("failed", metrics.runs_failed),
            ("cancelled", metrics.runs_cancelled),
            ("running", metrics.runs_running),
        )
        if count or label in {"ok", "failed"}
    )
    durations = [
        f"{label} {_seconds(value)}"
        for label, value in (
            ("p50", metrics.p50_duration_seconds),
            ("p95", metrics.p95_duration_seconds),
            ("p99", metrics.p99_duration_seconds),
        )
        if value is not None
    ]
    show.heading(f"{show.count(metrics.runs, 'run')} in the last {_period_text(period)}")
    show.line()
    show.facts(
        [
            ("Runs", runs),
            (
                "Rows written",
                _written(
                    f"{metrics.rows_written:,}" if metrics.rows_written is not None else None,
                    metrics.asset_writes_with_rows,
                    metrics.asset_writes,
                ),
            ),
            (
                "Data written",
                _written(
                    _format_bytes(metrics.bytes_written)
                    if metrics.bytes_written is not None
                    else None,
                    metrics.asset_writes_with_bytes,
                    metrics.asset_writes,
                ),
            ),
            ("Duration", ", ".join(durations) or _UNKNOWN),
            (
                "Assets",
                ", ".join(
                    f"{number:,} {how}"
                    for number, how in (
                        (metrics.assets_ok, "ok"),
                        (metrics.assets_warning, "ok with a failed check"),
                        (metrics.assets_failed, "failed"),
                    )
                    if number
                )
                + " in the last run of each"
                if metrics.assets
                else "none ran",
            ),
        ]
    )
    _note_history(metrics)


@metrics_group.command(name="asset")
@click.argument("asset_name")
@click.option("--runs", type=int, default=10, help="Number of past runs to display")
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def metrics_asset(asset_name: str, runs: int, output_json: bool) -> None:
    """Show an asset's recent runs."""
    if runs < 1:
        raise click.BadParameter("show at least 1 run.", param_hint="'--runs'")
    root = _root()
    metrics = collect_asset(root, asset_name, runs=runs)
    if metrics is None:
        close = difflib.get_close_matches(asset_name, known_assets(root), n=3)
        details = ["Runs are kept in .phlo/runs for 14 days unless PHLO_RUN_JOURNAL_DAYS is set."]
        if close:
            details.insert(0, f"Did you mean: {', '.join(close)}?")
        raise user_error(
            f"no recorded run of an asset called '{asset_name}'",
            details=details,
            run="phlo logs --runs",
        )
    if output_json:
        show.raw(json_envelope(data=metrics.to_dict()))
        return
    _print_asset(metrics)


def _print_asset(metrics: AssetMetrics) -> None:
    last = metrics.runs[0]
    rate, rows = metrics.failure_rate, metrics.average_rows_per_run
    size = metrics.table_bytes
    show.heading(metrics.asset_name)
    show.line()
    show.facts(
        [
            ("Last run", f"{last.status}, {_seconds(last.duration_seconds)}"),
            ("Average duration", _seconds(metrics.average_duration_seconds)),
            ("Average rows", f"{rows:,.0f}" if rows is not None else _UNKNOWN),
            ("Failure rate", f"{rate:.1%}" if rate is not None else _UNKNOWN),
            ("Table size", _format_bytes(size) if size is not None else _UNKNOWN),
        ]
    )
    show.line()
    show.table(
        ("Run", "Result", "Duration", "Rows written", "Data written"),
        [
            (
                journal.short_run_id(run.run_id),
                run.status,
                _seconds(run.duration_seconds, unknown="-"),
                run.rows_written,
                _format_bytes(run.bytes_written) if run.bytes_written is not None else None,
            )
            for run in metrics.runs
        ],
    )


@metrics_group.command(name="export")
@click.option(
    "--format",
    "export_format",
    type=click.Choice(["json", "csv", "prometheus"]),
    default="json",
    help="Export format",
)
@click.option("--output", type=Path, required=True, help="Output file path")
@_period_option
@click.option("--json", "output_json", is_flag=True, help="Emit machine-readable JSON.")
def metrics_export(export_format: str, output: Path, period: int, output_json: bool) -> None:
    """Export the summary to JSON, CSV, or Prometheus text.

    Prometheus text also holds the table maintenance metrics.
    """
    metrics = collect_summary(_root(), period_hours=period)
    try:
        _write_export(metrics, export_format, output)
    except OSError as exc:
        raise user_error(f"could not write {output}: {exc.strerror or exc}") from exc
    if output_json:
        show.raw(
            json_envelope(
                data={
                    "format": export_format,
                    "output": str(output),
                    "period_hours": period,
                    "exported": True,
                }
            )
        )
        return
    show.done("Wrote the metrics", [("File", output)])


def _write_export(metrics: SummaryMetrics, export_format: str, output: Path) -> None:
    if export_format == "json":
        output.write_text(json.dumps(_export_row(metrics), indent=2), encoding="utf-8")
    elif export_format == "csv":
        row = _export_row(metrics)
        with output.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=row.keys())
            writer.writeheader()
            writer.writerow(row)
    else:
        from phlo.capabilities.maintenance import render_maintenance_prometheus

        output.write_text(
            render_prometheus(metrics) + render_maintenance_prometheus(), encoding="utf-8"
        )


def _export_row(metrics: SummaryMetrics) -> dict[str, object]:
    return {**metrics.to_dict(), "exported_at": datetime.now(UTC).isoformat()}


def _note_history(metrics: SummaryMetrics) -> None:
    """Say when the journal does not reach back over the whole period."""
    first = metrics.recorded_since
    start = datetime.now(UTC).timestamp() - metrics.period_hours * 3600
    if first and datetime.fromtimestamp(start, UTC).strftime("%Y-%m-%d") < first:
        show.line()
        show.note(f"The period starts before the first recorded day, {first}.")


def _period_text(hours: int) -> str:
    if hours % 24 or hours == 24:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{hours // 24} days"


def _written(amount: str | None, reported: int, writes: int) -> str:
    """An amount, saying so when only some of the writes reported one."""
    if amount is None:
        return _UNKNOWN
    if reported == writes:
        return amount
    return f"{amount} (from {reported:,} of {writes:,} asset writes; the rest reported none)"


def _seconds(value: float | None, *, unknown: str = _UNKNOWN) -> str:
    return f"{value:.2f}s" if value is not None else unknown


def _format_bytes(count: int) -> str:
    if count < 1024:
        return f"{count} B"
    value = float(count)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024:
            return f"{value:.2f} {unit}"
    return f"{value / 1024:.2f} PB"
