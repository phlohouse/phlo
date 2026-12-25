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
from rich.console import Console
from rich.table import Table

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

console = Console()

_PERIOD = re.compile(r"(\d+)([hdw])")
_HOURS = {"h": 1, "d": 24, "w": 24 * 7}
_STATUS_COLOURS = {"ok": "green", "failed": "red", "running": "cyan", "cancelled": "yellow"}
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
        click.echo(json_envelope(data=metrics.to_dict()))
        return
    if not metrics.runs:
        console.print(f"No runs recorded in the last {_period_text(period)}.")
        console.print("Runs appear here once something is materialized.")
        _note_history(metrics)
        return
    table = Table(title=f"Runs in the last {_period_text(period)}", show_header=False)
    table.add_column("Metric", style="cyan")
    table.add_column("Value")
    table.add_row("Runs", f"{metrics.runs:,}")
    for label, count in (
        ("  ok", metrics.runs_ok),
        ("  failed", metrics.runs_failed),
        ("  cancelled", metrics.runs_cancelled),
        ("  running", metrics.runs_running),
    ):
        if count or label.strip() in {"ok", "failed"}:
            table.add_row(label, f"{count:,} ({count / metrics.runs:.0%})")
    table.add_section()
    table.add_row(
        "Rows written",
        _written(
            f"{metrics.rows_written:,}" if metrics.rows_written is not None else None,
            metrics.asset_writes_with_rows,
            metrics.asset_writes,
        ),
    )
    table.add_row(
        "Data written",
        _written(
            _format_bytes(metrics.bytes_written) if metrics.bytes_written is not None else None,
            metrics.asset_writes_with_bytes,
            metrics.asset_writes,
        ),
    )
    table.add_section()
    table.add_row("Run duration p50", _seconds(metrics.p50_duration_seconds))
    table.add_row("Run duration p95", _seconds(metrics.p95_duration_seconds))
    table.add_row("Run duration p99", _seconds(metrics.p99_duration_seconds))
    table.add_section()
    table.add_row("Assets run", f"{metrics.assets:,}")
    table.add_row("  last run ok", f"{metrics.assets_ok:,}")
    table.add_row("  ok, a check failed", f"{metrics.assets_warning:,}")
    table.add_row("  last run failed", f"{metrics.assets_failed:,}")
    console.print(table)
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
        click.echo(json_envelope(data=metrics.to_dict()))
        return
    _print_asset(metrics)


def _print_asset(metrics: AssetMetrics) -> None:
    last = metrics.runs[0]
    table = Table(title=metrics.asset_name, show_header=False)
    table.add_column("Metric", style="cyan")
    table.add_column("Value")
    table.add_row("Last run", _status(last.status))
    table.add_row("Last duration", _seconds(last.duration_seconds))
    table.add_row("Average duration", _seconds(metrics.average_duration_seconds))
    table.add_row(
        "Failure rate",
        f"{metrics.failure_rate:.1%}" if metrics.failure_rate is not None else _UNKNOWN,
    )
    table.add_row(
        "Average rows per run",
        f"{metrics.average_rows_per_run:,.0f}"
        if metrics.average_rows_per_run is not None
        else _UNKNOWN,
    )
    table.add_row(
        "Table size after last load",
        _format_bytes(metrics.table_bytes) if metrics.table_bytes is not None else _UNKNOWN,
    )
    console.print(table)
    console.print()

    count = len(metrics.runs)
    runs = Table(title=f"Last {count} runs" if count > 1 else "Last run")
    runs.add_column("Run", style="cyan")
    runs.add_column("Status")
    runs.add_column("Duration", justify="right")
    runs.add_column("Rows written", justify="right")
    runs.add_column("Data written", justify="right")
    for run in metrics.runs:
        runs.add_row(
            journal.short_run_id(run.run_id),
            _status(run.status),
            _seconds(run.duration_seconds, unknown="-"),
            f"{run.rows_written:,}" if run.rows_written is not None else "-",
            _format_bytes(run.bytes_written) if run.bytes_written is not None else "-",
        )
    console.print(runs)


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
        click.echo(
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
    console.print(f"[green]✓[/green] Metrics exported to {output}")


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
        console.print(f"The period starts before the first recorded day, {first}.")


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


def _status(status: str) -> str:
    colour = _STATUS_COLOURS[status]
    return f"[{colour}]{status}[/{colour}]"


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
