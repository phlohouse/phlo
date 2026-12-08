#!/usr/bin/env python3
"""Run Phlo at its documented scale envelope on a live stack and enforce its budgets.

The benchmark scaffolds a fresh ``phlo init`` project, writes a generated
workload into it (one large daily ingestion asset, many small ingestion
assets and a large dbt project over them), starts the project's own stack
and measures what the support boundary promises: definition load time and
memory for that many assets, rows per daily partition, re-ingestion of the
same partition, a batch of small assets in one run, a build of every dbt
model and an aggregate query. Every step also checks its output (asset and
check counts, exact row counts after a merge replay, built relations), so a
fast wrong answer fails.

Workload sizes and budgets come from ``scale-envelope.json``. A budget is a
ceiling on the documented host size, so a regression that pushes a step
past it fails the run. Results are written as JSON and, under GitHub
Actions, as a step summary table.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parent
DEFAULT_ENVELOPE = Path(__file__).resolve().with_name("scale-envelope.json")
PROBE_PATH = Path("benchmarks") / "scale_probe.py"
EVENTS_TABLE = "scale_events"
SMALL_GROUP = "scale_refs"
DBT_GROUP = "scale_transform"
CATEGORIES = ("a", "b", "c", "d", "e", "f", "g", "h")


class ScaleBenchmarkError(RuntimeError):
    """A step failed or produced output that contradicts the workload."""


@dataclass(frozen=True)
class Workload:
    """Generated project size: what one envelope run asks the stack to handle."""

    rows_per_partition: int
    ingestion_assets: int
    rows_per_small_asset: int
    dbt_models: int
    dbt_table_every: int

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f"workload.{name} must be a positive integer, got {value!r}")

    @property
    def expected_assets(self) -> int:
        """Return the asset count the generated project declares.

        The large ingestion asset, every small ingestion asset and every dbt
        model. dbt sources resolve to the ingestion assets, not new assets.
        """
        return 1 + self.ingestion_assets + self.dbt_models

    @property
    def dbt_tables(self) -> int:
        """Return how many dbt models are materialized as tables."""
        return len(table_model_indexes(self))


@dataclass(frozen=True)
class Envelope:
    """The documented scale envelope: host, workload and per-metric ceilings."""

    stack: str
    host: dict[str, Any]
    workload: Workload
    budgets: dict[str, float]


@dataclass
class Measurement:
    """One measured metric compared with its budget."""

    name: str
    value: float
    budget: float | None
    unit: str

    @property
    def passed(self) -> bool:
        """Return whether the value is within budget (unbudgeted metrics pass)."""
        return self.budget is None or self.value <= self.budget


@dataclass
class Report:
    """Everything one run measured and checked, serialized as the result file."""

    envelope: Envelope
    measurements: list[Measurement] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def record(self, name: str, value: float, unit: str = "s") -> Measurement:
        """Record a metric against its budget, if the envelope sets one."""
        measurement = Measurement(name, round(value, 3), self.envelope.budgets.get(name), unit)
        self.measurements.append(measurement)
        return measurement

    @property
    def violations(self) -> list[Measurement]:
        """Return the measurements over budget."""
        return [m for m in self.measurements if not m.passed]

    @property
    def missing(self) -> list[str]:
        """Return budgeted metrics this run never measured."""
        measured = {m.name for m in self.measurements}
        return sorted(name for name in self.envelope.budgets if name not in measured)

    @property
    def passed(self) -> bool:
        """Return whether every step ran, checked out and stayed within budget."""
        return self.error is None and not self.violations and not self.missing

    def to_json(self) -> dict[str, Any]:
        """Return the machine-readable result."""
        return {
            "schema_version": 1,
            "status": "pass" if self.passed else "fail",
            "error": self.error,
            "stack": self.envelope.stack,
            "host": self.envelope.host,
            "observed_host": observed_host(),
            "workload": asdict(self.envelope.workload),
            "measurements": [{**asdict(m), "passed": m.passed} for m in self.measurements],
            "missing": self.missing,
            "facts": self.facts,
        }

    def to_markdown(self) -> str:
        """Return a summary table for the CI step summary."""
        workload = self.envelope.workload
        lines = [
            f"## Scale envelope: {'pass' if self.passed else 'FAIL'}",
            "",
            (
                f"{workload.rows_per_partition:,} rows per partition, "
                f"{workload.expected_assets:,} assets "
                f"({workload.ingestion_assets + 1} ingestion, {workload.dbt_models} dbt models), "
                f"{self.envelope.stack} stack."
            ),
            "",
            "| Metric | Value | Budget | Result |",
            "| --- | ---: | ---: | --- |",
        ]
        for m in self.measurements:
            budget = "" if m.budget is None else f"{m.budget:g} {m.unit}"
            lines.append(
                f"| {m.name} | {m.value:g} {m.unit} | {budget} | {'ok' if m.passed else 'over'} |"
            )
        for name in self.missing:
            lines.append(f"| {name} | not measured | {self.envelope.budgets[name]:g} | missing |")
        if self.error:
            lines.extend(["", f"Error: {self.error}"])
        return "\n".join(lines) + "\n"


def load_envelope(path: Path) -> Envelope:
    """Read and validate the envelope file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ValueError(f"{path}: unsupported schema_version {data.get('schema_version')!r}")
    budgets = data.get("budgets") or {}
    if not budgets:
        raise ValueError(f"{path}: budgets must not be empty")
    for name, value in budgets.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{path}: budget {name} must be a positive number, got {value!r}")
    return Envelope(
        stack=str(data["stack"]),
        host=dict(data["host"]),
        workload=Workload(**data["workload"]),
        budgets={name: float(value) for name, value in budgets.items()},
    )


def scaled(workload: Workload, factor: float) -> Workload:
    """Return a smaller or larger workload with the same shape, for smoke runs."""
    if factor <= 0:
        raise ValueError("scale factor must be positive")

    def size(value: int) -> int:
        return max(1, round(value * factor))

    return Workload(
        rows_per_partition=size(workload.rows_per_partition),
        ingestion_assets=size(workload.ingestion_assets),
        rows_per_small_asset=workload.rows_per_small_asset,
        dbt_models=size(workload.dbt_models),
        dbt_table_every=workload.dbt_table_every,
    )


def observed_host() -> dict[str, Any]:
    """Describe the machine this run used, so results are read against the right host."""
    memory_gib: float | None = None
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                memory_gib = round(int(line.split()[1]) / 1024 / 1024, 1)
                break
    except OSError:
        pass
    return {
        "vcpus": os.cpu_count(),
        "memory_gib": memory_gib,
        "platform": platform.platform(),
        "runner": os.environ.get("RUNNER_NAME"),
        "commit": os.environ.get("GITHUB_SHA"),
    }


# ---------------------------------------------------------------------------
# Generated workload


def small_asset_name(index: int) -> str:
    """Return the table name of one small ingestion asset."""
    return f"scale_ref_{index:04d}"


def dbt_model_name(index: int) -> str:
    """Return the name of one generated dbt model."""
    return f"scale_model_{index:04d}"


def table_model_indexes(workload: Workload) -> list[int]:
    """Return the indexes of models built as tables; the rest are views."""
    return [i for i in range(workload.dbt_models) if i % workload.dbt_table_every == 0]


def schema_module() -> str:
    """Return the Pandera contracts for the generated ingestion assets."""
    categories = ", ".join(repr(c) for c in CATEGORIES)
    return f'''"""Contracts for the scale benchmark's generated ingestion assets."""

from __future__ import annotations

from datetime import datetime

import pandera.pandas as pa
from pandera.typing import Series


class ScaleEventSchema(pa.DataFrameModel):
    """One generated event; ``event_id`` is unique within and across partitions."""

    event_id: Series[int] = pa.Field(ge=0)
    account_id: Series[int] = pa.Field(ge=0)
    category: Series[str] = pa.Field(isin=[{categories}])
    amount: Series[float] = pa.Field(ge=0.0, le=1000.0)
    event_ts: Series[datetime]

    class Config:
        strict = False
        coerce = True


class ScaleReferenceSchema(pa.DataFrameModel):
    """One row of a small reference table."""

    id: Series[int] = pa.Field(ge=0)
    label: Series[str]

    class Config:
        strict = False
        coerce = True
'''


def events_module(workload: Workload) -> str:
    """Return the large daily ingestion asset.

    Rows are generated in Arrow batches from the partition date, so a replay
    of the same partition produces identical keys and must merge, not append.
    """
    return f'''"""Large daily ingestion asset generated by the scale benchmark."""

from __future__ import annotations

from datetime import datetime, timezone

import dlt
import numpy as np
import phlo
import pyarrow as pa

from workflows.schemas.scale import ScaleEventSchema

ROWS_PER_PARTITION = {workload.rows_per_partition}
BATCH_ROWS = 100_000
CATEGORIES = np.array({list(CATEGORIES)!r})


def _batches(partition_date: str):
    day = datetime.fromisoformat(partition_date).replace(tzinfo=timezone.utc)
    base = (day - datetime(2000, 1, 1, tzinfo=timezone.utc)).days * ROWS_PER_PARTITION
    start_ms = int(day.timestamp() * 1000)
    for offset in range(0, ROWS_PER_PARTITION, BATCH_ROWS):
        index = np.arange(offset, min(offset + BATCH_ROWS, ROWS_PER_PARTITION), dtype=np.int64)
        yield pa.table(
            {{
                "event_id": base + index,
                "account_id": index % 10_007,
                "category": CATEGORIES[index % len(CATEGORIES)],
                "amount": (index * 7_919 % 100_000) / 100.0,
                "event_ts": pa.array(
                    start_ms + index * 86_400_000 // ROWS_PER_PARTITION, pa.timestamp("ms", "UTC")
                ),
            }}
        )


@phlo.ingest.dlt(
    table_name="{EVENTS_TABLE}",
    unique_key="event_id",
    validation_schema=ScaleEventSchema,
    group="scale",
    merge_strategy="merge",
    max_runtime_seconds=1800,
    max_retries=0,
)
def {EVENTS_TABLE}(partition_date: str) -> object:
    """Generate one day of events."""
    return dlt.resource(_batches(partition_date), name="{EVENTS_TABLE}")
'''


def small_asset_module(index: int, workload: Workload) -> str:
    """Return one small reference ingestion asset, as a project keeps one per file."""
    name = small_asset_name(index)
    return f'''"""Small reference ingestion asset {index} generated by the scale benchmark."""

from __future__ import annotations

import dlt
import phlo

from workflows.schemas.scale import ScaleReferenceSchema


@phlo.ingest.dlt(
    table_name="{name}",
    unique_key="id",
    validation_schema=ScaleReferenceSchema,
    group="{SMALL_GROUP}",
    max_retries=0,
)
def {name}(partition_date: str) -> object:
    """Generate a small reference table."""
    rows = [{{"id": i, "label": f"{name}-{{i}}"}} for i in range({workload.rows_per_small_asset})]
    return dlt.resource(rows, name="{name}")
'''


def dbt_sources(workload: Workload) -> str:
    """Return the dbt sources over every generated ingestion table."""
    tables = [EVENTS_TABLE, *(small_asset_name(i) for i in range(workload.ingestion_assets))]
    lines = [
        "version: 2",
        "",
        "sources:",
        "  - name: raw_scale",
        "    schema: raw",
        "    tables:",
    ]
    lines.extend(f"      - name: {table}" for table in tables)
    return "\n".join(lines) + "\n"


def dbt_model(index: int, workload: Workload) -> str:
    """Return one generated dbt model.

    Table models aggregate the large events table; view models select from a
    small reference table, so the project has both heavy and wide parts.
    """
    if index % workload.dbt_table_every == 0:
        bucket = (index // workload.dbt_table_every) % len(CATEGORIES)
        return (
            f"{{{{ config(materialized='table', meta={{'group': '{DBT_GROUP}'}}) }}}}\n"
            "select category, account_id % 100 as account_bucket,\n"
            "       count(*) as events, sum(amount) as amount\n"
            f"from {{{{ source('raw_scale', '{EVENTS_TABLE}') }}}}\n"
            f"where category <> '{CATEGORIES[bucket]}'\n"
            "group by 1, 2\n"
        )
    reference = small_asset_name(index % workload.ingestion_assets)
    return (
        f"{{{{ config(materialized='view', meta={{'group': '{DBT_GROUP}'}}) }}}}\n"
        f"select id, label, {index} as model_index\n"
        f"from {{{{ source('raw_scale', '{reference}') }}}}\n"
    )


PROBE = '''"""Measure Phlo inside the project's orchestration container.

Written by the scale benchmark. Prints one JSON object.
"""

from __future__ import annotations

import json
import resource
import sys
import time


def definitions() -> dict:
    started = time.perf_counter()
    from phlo_dagster.framework.definitions import defs

    graph = defs.resolve_asset_graph()
    elapsed = time.perf_counter() - started
    assets = [key for key in graph.get_all_asset_keys() if graph.get(key).is_materializable]
    checks = list(graph.asset_check_keys)
    return {
        "seconds": elapsed,
        "assets": len(assets),
        "checks": len(checks),
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
    }


def _rows(result) -> list:
    for attr in ("fetchall", "rows"):
        value = getattr(result, attr, None)
        if callable(value):
            return [list(row) for row in value()]
        if value is not None:
            return [list(row.values()) if isinstance(row, dict) else list(row) for row in value]
    return [list(row) for row in result]


def query(sql: str) -> dict:
    from phlo.application.discovery import discover_capabilities
    from phlo.helpers.io import resolve_query_engine

    discover_capabilities()
    engine = resolve_query_engine()
    started = time.perf_counter()
    rows = _rows(engine.execute(sql))
    return {"seconds": time.perf_counter() - started, "rows": rows}


if __name__ == "__main__":
    command = sys.argv[1]
    result = definitions() if command == "definitions" else query(sys.argv[2])
    print("SCALE_PROBE " + json.dumps(result, default=str))
'''


def write_workload(project_dir: Path, workload: Workload) -> None:
    """Write the schemas, ingestion assets, dbt project files and probe into a project."""
    workflows = project_dir / "workflows"
    write = _write_text
    write(workflows / "schemas" / "scale.py", schema_module())
    package = workflows / "ingestion" / "scale"
    write(package / "__init__.py", '"""Scale benchmark ingestion assets."""\n')
    write(package / f"{EVENTS_TABLE}.py", events_module(workload))
    for index in range(workload.ingestion_assets):
        write(package / f"{small_asset_name(index)}.py", small_asset_module(index, workload))
    models = workflows / "transforms" / "dbt" / "models" / "scale"
    write(models / "sources.yml", dbt_sources(workload))
    for index in range(workload.dbt_models):
        write(models / f"{dbt_model_name(index)}.sql", dbt_model(index, workload))
    write(project_dir / PROBE_PATH, PROBE)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# Live stack


def parse_probe(output: str) -> dict[str, Any]:
    """Return the probe's JSON result from command output that may contain logs."""
    for line in reversed(output.splitlines()):
        if line.startswith("SCALE_PROBE "):
            return json.loads(line.removeprefix("SCALE_PROBE "))
    raise ScaleBenchmarkError(f"probe printed no result:\n{output[-2000:]}")


def recent_errors(project_dir: Path, limit: int = 5) -> list[str]:
    """Return the last error events from the project's structured logs.

    ``phlo materialize`` keeps the run's output in these logs and prints only
    a short hint, so a failed step is reported with the errors behind it.
    """
    errors: list[str] = []
    for path in sorted((project_dir / ".phlo" / "logs").glob("*.log")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("level") not in {"error", "critical"}:
                continue
            exception = str(event.get("exception") or "").strip().splitlines()
            detail = exception[-1] if exception else event.get("error") or ""
            errors.append(f"{event.get('event')}: {detail}".rstrip(": "))
    return errors[-limit:]


def scalar(result: Mapping[str, Any]) -> Any:
    """Return the single value of a one-row, one-column probe query."""
    rows = result["rows"]
    if len(rows) != 1 or len(rows[0]) != 1:
        raise ScaleBenchmarkError(f"expected one value, got {rows!r}")
    return rows[0][0]


class Stack:
    """A golden-path project under test, driven through the phlo CLI."""

    def __init__(self, run: Any) -> None:
        self.run = run

    def phlo(self, args: Sequence[str], *, timeout: int) -> subprocess.CompletedProcess[str]:
        """Run a phlo command in the project, raising on failure."""
        result = self.run.phlo(list(args), timeout=timeout, check=False, stream_output=False)
        if result.returncode != 0:
            errors = "\n".join(recent_errors(Path(self.run.project_dir)))
            raise ScaleBenchmarkError(
                f"phlo {' '.join(args)} failed ({result.returncode}):\n"
                f"{(result.stdout or '')[-3000:]}\n{(result.stderr or '')[-3000:]}"
                + (f"\nRecent errors in the project logs:\n{errors}" if errors else "")
            )
        return result

    def probe(self, *args: str, timeout: int = 600) -> dict[str, Any]:
        """Run the probe in the orchestration container."""
        result = self.phlo(
            ["services", "exec", "dagster-code", "--", "python", f"/app/{PROBE_PATH}", *args],
            timeout=timeout,
        )
        return parse_probe((result.stdout or "") + "\n" + (result.stderr or ""))

    def query(self, sql: str) -> dict[str, Any]:
        """Run SQL through the project's configured query engine."""
        return self.probe("query", sql)

    def materialize(self, args: Sequence[str], *, timeout: int) -> float:
        """Materialize a selection and return its wall time."""
        started = time.perf_counter()
        self.phlo(["materialize", *args], timeout=timeout)
        return time.perf_counter() - started


def timed(step: Callable[[], Any]) -> tuple[float, Any]:
    """Return a step's wall time and result."""
    started = time.perf_counter()
    result = step()
    return time.perf_counter() - started, result


def measure(stack: Stack, report: Report, partition: str, repeats: int) -> None:
    """Run every envelope step on a started stack, recording and checking each."""
    workload = report.envelope.workload
    loads = [stack.probe("definitions") for _ in range(repeats)]
    first = loads[0]
    report.facts.update(assets=first["assets"], checks=first["checks"])
    if first["assets"] != workload.expected_assets:
        raise ScaleBenchmarkError(
            f"definitions declare {first['assets']} assets, expected {workload.expected_assets}"
        )
    report.record("definitions_load_seconds", sorted(d["seconds"] for d in loads)[len(loads) // 2])
    report.record("definitions_peak_rss_mib", max(d["peak_rss_mib"] for d in loads), unit="MiB")

    events = f"dlt_{EVENTS_TABLE}"
    seconds = stack.materialize([events, "--partition", partition], timeout=3600)
    report.record("ingest_seconds", seconds)
    rows = int(scalar(stack.query(f"select count(*) from raw.{EVENTS_TABLE}")))
    if rows != workload.rows_per_partition:
        raise ScaleBenchmarkError(
            f"{EVENTS_TABLE} holds {rows} rows, expected {workload.rows_per_partition}"
        )
    report.record("ingest_rows_per_second", rows / seconds, unit="rows/s")

    seconds = stack.materialize([events, "--partition", partition], timeout=3600)
    report.record("reingest_seconds", seconds)
    rows = int(scalar(stack.query(f"select count(*) from raw.{EVENTS_TABLE}")))
    if rows != workload.rows_per_partition:
        raise ScaleBenchmarkError(
            f"re-ingesting the same partition left {rows} rows, expected "
            f"{workload.rows_per_partition}: the merge appended instead of replacing"
        )

    selection = ",".join(f"dlt_{small_asset_name(i)}" for i in range(workload.ingestion_assets))
    seconds = stack.materialize(["--select", selection, "--partition", partition], timeout=3600)
    report.record("small_assets_seconds", seconds)

    seconds = stack.materialize(
        ["--select", f"group:{DBT_GROUP}", "--partition", partition], timeout=3600
    )
    report.record("dbt_build_seconds", seconds)
    built = int(
        scalar(
            stack.query(
                "select count(*) from information_schema.tables "
                f"where table_name like '{dbt_model_name(0)[:-4]}%'"
            )
        )
    )
    if built != workload.dbt_models:
        raise ScaleBenchmarkError(f"dbt built {built} relations, expected {workload.dbt_models}")

    result = stack.query(
        f"select category, count(*), sum(amount) from raw.{EVENTS_TABLE} group by category"
    )
    report.record("aggregate_query_seconds", result["seconds"])
    total = sum(int(row[1]) for row in result["rows"])
    if len(result["rows"]) != len(CATEGORIES) or total != workload.rows_per_partition:
        raise ScaleBenchmarkError(f"aggregate query returned {result['rows']!r}")


def start_stack(project_dir: Path, workload: Workload, *, skip_preflight: bool) -> Any:
    """Scaffold a fresh project, write the workload into it and start its core stack."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import run_golden_path as golden

    argv = ["--mode", "dev", "--project-dir", str(project_dir), "--auto-cleanup"]
    if skip_preflight:
        argv.append("--skip-preflight")
    run = golden._new_run(golden.parse_args(argv))
    os.environ["PHLO_PROJECT_PATH"] = str(run.project_dir)
    if not golden._prepare_host(run):
        raise ScaleBenchmarkError("host preflight failed")
    golden._init_project(run)
    golden._resolve_ports(run)
    write_workload(run.project_dir, workload)
    golden._start_core_services(run)
    return run


def stop_stack(run: Any) -> None:
    """Stop the project's stack and remove its volumes."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import run_golden_path as golden

    golden._cleanup(run)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--envelope", type=Path, default=DEFAULT_ENVELOPE)
    parser.add_argument(
        "--project-dir",
        type=Path,
        default=Path.home() / "tmp" / "phlo-scale-envelope",
        help="Disposable project directory (replaced if it exists).",
    )
    parser.add_argument("--output", type=Path, help="Write the JSON result here.")
    parser.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="Multiply workload sizes for a smoke run. Budgets apply only at 1.0.",
    )
    parser.add_argument("--repeats", type=int, default=3, help="Definition load samples.")
    parser.add_argument("--keep-running", action="store_true")
    parser.add_argument("--skip-preflight", action="store_true")
    parser.add_argument(
        "--partition",
        default=(datetime.now(UTC).date() - timedelta(days=1)).isoformat(),
        help="Daily partition to ingest (default: yesterday).",
    )
    args = parser.parse_args(argv)
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    """Run the benchmark and return 0 only when every step passed within budget."""
    args = parse_args(argv)
    envelope = load_envelope(args.envelope)
    if args.scale != 1.0:
        envelope = Envelope(
            stack=envelope.stack,
            host=envelope.host,
            workload=scaled(envelope.workload, args.scale),
            budgets={},
        )
    report = Report(envelope)
    run = None
    try:
        report.facts["setup_seconds"], run = timed(
            lambda: start_stack(
                args.project_dir.expanduser(),
                envelope.workload,
                skip_preflight=args.skip_preflight,
            )
        )
        measure(Stack(run), report, args.partition, args.repeats)
    except Exception as exc:  # noqa: BLE001 - every failure is reported in the result
        report.error = f"{type(exc).__name__}: {exc}"
    finally:
        if run is not None and not args.keep_running:
            stop_stack(run)

    result = report.to_json()
    text = json.dumps(result, indent=2)
    print(text)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(report.to_markdown())
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
