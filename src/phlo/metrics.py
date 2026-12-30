"""Numbers about recent runs, read from the project's run journal.

Every orchestrator phlo supports records its runs in the journal under
``.phlo/runs`` (see :mod:`phlo.runs.journal`), so these numbers need no
service and name no orchestrator, query engine or table store.

A number nothing recorded is ``None``, never zero: a transform engine that
does not say how many rows it wrote is not a model that wrote none.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.runs import journal
from phlo.runs.normal import parse_time
from phlo.runs.tree import STEP_EVENT

if TYPE_CHECKING:
    from pathlib import Path

_RUN_EVENT = "pipeline.run"
_WRITE_EVENT = "asset.materialize"
_LEFT_OUT = "left out"
_CHECK_EVENT = "quality.check"


@dataclass
class RunMetrics:
    """One run of one asset."""

    run_id: str
    started_at: str
    status: str
    duration_seconds: float | None = None
    rows_written: int | None = None
    bytes_written: int | None = None


@dataclass
class AssetMetrics:
    """The recent runs of one asset, newest first."""

    asset_name: str
    runs: list[RunMetrics] = field(default_factory=list)
    average_duration_seconds: float | None = None
    failure_rate: float | None = None
    average_rows_per_run: float | None = None
    # The size of the asset's table after its last load. Deletes and rollbacks made
    # outside the asset's own runs are not in it.
    table_bytes: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return asdict(self)


@dataclass
class SummaryMetrics:
    """Every run started in a period."""

    period_hours: int
    # The first day the journal still holds.
    recorded_since: str | None = None
    runs: int = 0
    runs_ok: int = 0
    runs_failed: int = 0
    runs_cancelled: int = 0
    runs_running: int = 0
    # Successful asset writes, and how many of them said how much they wrote.
    asset_writes: int = 0
    asset_writes_with_rows: int = 0
    asset_writes_with_bytes: int = 0
    rows_written: int | None = None
    bytes_written: int | None = None
    p50_duration_seconds: float | None = None
    p95_duration_seconds: float | None = None
    p99_duration_seconds: float | None = None
    # Assets that ran, by how their last run in the period ended. A warning
    # is an asset that was written although one of its checks failed.
    assets: int = 0
    assets_ok: int = 0
    assets_warning: int = 0
    assets_failed: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json`` and exports."""
        return asdict(self)


@dataclass
class _AssetRun:
    """What one run recorded about one asset."""

    run: journal.RunSummary
    # Whether the last try at each step of the asset failed.
    failed_steps: dict[str, bool] = field(default_factory=dict)
    duration_ms: float | None = None
    writes: int = 0
    rows: int | None = None
    bytes: int | None = None
    table_bytes: int | None = None
    failed_check: bool = False
    # A step that built other assets named this one and left it out.
    left_out: bool = False

    @property
    def status(self) -> str:
        if self.failed_steps:
            return "failed" if any(self.failed_steps.values()) else "ok"
        # The asset started and never reported: its run's fate is its own.
        return self.run.status


def _whole(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(value) if value >= 0 else None


def _plus(total: int | None, value: int | None) -> int | None:
    return total if value is None else (total or 0) + value


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _note(found: _AssetRun, event: Mapping[str, Any]) -> None:
    """Fold one event of an asset into what its run did."""
    name = event.get("event")
    attributes = _mapping(event.get("attributes"))
    if name == STEP_EVENT:
        found.left_out = event.get("outcome") == _LEFT_OUT
        if found.left_out:
            return
        if found.run.cancelled and attributes.get("stopped") is True:
            return  # Interrupted by the cancel, so it neither passed nor failed.
        step = str(attributes.get("step") or attributes.get("dagster_op") or "")
        found.failed_steps[step] = event.get("outcome") == "failure"
        # A model built together with others reports its own build time.
        spent = attributes.get("work_ms") or event.get("duration_ms")
        # A check that ran as a step of its own is not time spent building.
        if isinstance(spent, int | float) and not attributes.get("check"):
            found.duration_ms = (found.duration_ms or 0.0) + float(spent)
    elif name == _WRITE_EVENT:
        found.writes += 1
        found.rows = _plus(found.rows, _whole(attributes.get("rows_out")))
    elif name == _CHECK_EVENT:
        found.failed_check |= event.get("outcome") == "failure" or attributes.get("passed") is False
    if event.get("outcome") != "failure":
        found.bytes = _plus(found.bytes, _whole(attributes.get("bytes_written")))
        size = _whole(attributes.get("table_bytes"))
        if size is not None:
            found.table_bytes = size


def _by_asset(event: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """The assets an event is about, each with the event as it holds for that asset.

    A step that built several assets together names them all, and says which
    failed, which it left out and how long each took.
    """
    attributes = _mapping(event.get("attributes"))
    together = attributes.get("assets") if event.get("event") == STEP_EVENT else None
    if not isinstance(together, list):
        asset = _mapping(event.get("correlation")).get("asset_key")
        return [(str(asset), event)] if asset else []
    errors = _mapping(attributes.get("asset_errors"))
    took = _mapping(attributes.get("asset_work_ms"))
    left_out = attributes.get("not_built") or []
    found = []
    for asset in map(str, together):
        about = {**event, "duration_ms": took.get(asset)}
        if asset in left_out:
            about["outcome"] = _LEFT_OUT
        elif errors:
            about["outcome"] = "failure" if asset in errors else "success"
        found.append((asset, about))
    return found


def _read(
    root: Path, runs: Iterable[journal.RunSummary], *, since: datetime | None = None
) -> tuple[dict[tuple[str, str], _AssetRun], dict[str, float]]:
    """What each run recorded about each asset, and how long each run took."""
    wanted = {run.run_id: run for run in runs}
    found: dict[tuple[str, str], _AssetRun] = {}
    took: dict[str, float] = {}
    noted: dict[str, str] = {}
    events = []
    for event in journal.iter_events(root, since=since):
        run_id = journal.event_run_id(event)
        if run_id not in wanted:
            continue
        name = event.get("event")
        if name == _RUN_EVENT:
            # The run's own process notes its result first; an orchestrator's
            # sensor may report it again later.
            spent, at = event.get("duration_ms"), str(event.get("observed_at") or "")
            if isinstance(spent, int | float) and at < noted.get(run_id, "~"):
                noted[run_id] = at
                took[run_id] = float(spent) / 1000.0
            continue
        for asset, about in _by_asset(event):
            if asset in wanted[run_id].assets:
                events.append((journal.event_time(event), run_id, asset, about))
    # Steps of one run may be written by several processes, each to its file.
    events.sort(key=lambda entry: entry[0])
    for _at, run_id, asset, event in events:
        _note(found.setdefault((run_id, asset), _AssetRun(run=wanted[run_id])), event)
    for run_id, run in wanted.items():
        start, end = parse_time(run.started_at), parse_time(run.ended_at)
        if run.finished and run_id not in took and start and end:
            took[run_id] = (end - start).total_seconds()
    return found, took


def _percentile(ordered: list[float], share: float) -> float | None:
    """The value below which ``share`` of the sorted values fall, interpolated."""
    if not ordered:
        return None
    position = share * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _first_day(root: Path) -> str | None:
    try:
        return min((day.name for day in root.iterdir() if day.is_dir()), default=None)
    except OSError:
        return None


def collect_summary(
    root: Path, *, period_hours: int = 24, now: datetime | None = None
) -> SummaryMetrics:
    """Summarize the runs started in the last ``period_hours``.

    ``root`` is the project's journal (:func:`phlo.runs.journal.journal_root`).
    """
    since = (now or datetime.now(UTC)) - timedelta(hours=period_hours)
    runs = [
        run
        for run in journal.list_runs(root, since=since)
        if (started := parse_time(run.started_at)) is not None and started >= since
    ]
    summary = SummaryMetrics(period_hours=period_hours, recorded_since=_first_day(root))
    summary.runs = len(runs)
    for run in runs:
        name = f"runs_{run.status}"
        setattr(summary, name, getattr(summary, name) + 1)

    asset_runs, took = _read(root, runs, since=since)
    # Newest first, so the first run seen for an asset is its last.
    last: dict[str, _AssetRun] = {}
    for run in runs:
        for asset in run.assets:
            found = asset_runs.get((run.run_id, asset))
            if found is not None and not found.left_out and found.status in {"ok", "failed"}:
                last.setdefault(asset, found)
    for found in asset_runs.values():
        if not found.writes:
            continue
        summary.asset_writes += 1
        summary.asset_writes_with_rows += found.rows is not None
        summary.asset_writes_with_bytes += found.bytes is not None
        summary.rows_written = _plus(summary.rows_written, found.rows)
        summary.bytes_written = _plus(summary.bytes_written, found.bytes)
    durations = sorted(took.values())
    summary.p50_duration_seconds = _percentile(durations, 0.50)
    summary.p95_duration_seconds = _percentile(durations, 0.95)
    summary.p99_duration_seconds = _percentile(durations, 0.99)
    summary.assets = len(last)
    for found in last.values():
        if found.status == "failed":
            summary.assets_failed += 1
        elif found.failed_check:
            summary.assets_warning += 1
        else:
            summary.assets_ok += 1
    return summary


def collect_asset(root: Path, asset_name: str, *, runs: int = 10) -> AssetMetrics | None:
    """The last ``runs`` runs of an asset, or None when none is recorded."""
    named = [run for run in journal.list_runs(root) if asset_name in run.assets]
    asset_runs, _took = _read(root, named)
    recent = [
        run
        for run in named
        if (found := asset_runs.get((run.run_id, asset_name))) is None or not found.left_out
    ][:runs]
    if not recent:
        return None
    metrics = AssetMetrics(asset_name=asset_name)
    sized = False
    for run in recent:
        found = asset_runs.get((run.run_id, asset_name)) or _AssetRun(run=run)
        metrics.runs.append(
            RunMetrics(
                run_id=run.run_id,
                started_at=run.started_at,
                status=found.status,
                duration_seconds=(
                    found.duration_ms / 1000.0 if found.duration_ms is not None else None
                ),
                rows_written=found.rows,
                bytes_written=found.bytes if found.writes else None,
            )
        )
        if found.writes and not sized:
            # Only the last write says how big the table is now.
            sized = True
            metrics.table_bytes = found.table_bytes
    durations = [r.duration_seconds for r in metrics.runs if r.duration_seconds is not None]
    if durations:
        metrics.average_duration_seconds = sum(durations) / len(durations)
    ended = [r.status for r in metrics.runs if r.status in {"ok", "failed"}]
    if ended:
        metrics.failure_rate = ended.count("failed") / len(ended)
    rows = [r.rows_written for r in metrics.runs if r.rows_written is not None]
    if rows:
        metrics.average_rows_per_run = sum(rows) / len(rows)
    return metrics


def known_assets(root: Path) -> list[str]:
    """Every asset with a recorded run."""
    return sorted({asset for run in journal.list_runs(root) for asset in run.assets})


def render_prometheus(summary: SummaryMetrics) -> str:
    """The summary as Prometheus gauges; numbers nothing recorded are left out."""
    period = f'period_hours="{summary.period_hours}"'
    families: list[tuple[str, str, list[tuple[str, float | None]]]] = [
        (
            "phlo_runs",
            "Runs started in the period, by status.",
            [
                (f'{period},status="{status}"', getattr(summary, f"runs_{status}"))
                for status in ("ok", "failed", "cancelled", "running")
            ],
        ),
        (
            "phlo_run_duration_seconds",
            "How long the period's finished runs took.",
            [
                (f'{period},quantile="{share}"', getattr(summary, f"{name}_duration_seconds"))
                for share, name in (("0.5", "p50"), ("0.95", "p95"), ("0.99", "p99"))
            ],
        ),
        (
            "phlo_rows_written",
            "Rows written by the asset writes that reported a row count.",
            [(period, summary.rows_written)],
        ),
        (
            "phlo_bytes_written",
            "Bytes written by the asset writes that reported a size.",
            [(period, summary.bytes_written)],
        ),
        (
            "phlo_assets",
            "Assets that ran in the period, by how their last run ended.",
            [
                (f'{period},status="{status}"', getattr(summary, f"assets_{status}"))
                for status in ("ok", "warning", "failed")
            ],
        ),
    ]
    lines = []
    for name, about, samples in families:
        known = [(labels, value) for labels, value in samples if value is not None]
        if not known:
            continue
        lines += [f"# HELP {name} {about}", f"# TYPE {name} gauge"]
        lines += [f"{name}{{{labels}}} {value}" for labels, value in known]
    return "\n".join(lines) + "\n"
