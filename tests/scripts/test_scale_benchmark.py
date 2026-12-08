"""Check the scale benchmark's envelope, generated workload and budget verdicts."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "scale_envelope", ROOT / "scripts/benchmarks/scale_envelope.py"
)
assert SPEC is not None and SPEC.loader is not None
bench = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bench
SPEC.loader.exec_module(bench)

SMALL = bench.Workload(
    rows_per_partition=250_000,
    ingestion_assets=12,
    rows_per_small_asset=5,
    dbt_models=25,
    dbt_table_every=10,
)


def test_committed_envelope_loads_and_budgets_every_step() -> None:
    envelope = bench.load_envelope(bench.DEFAULT_ENVELOPE)

    assert envelope.workload.expected_assets == (
        1 + envelope.workload.ingestion_assets + envelope.workload.dbt_models
    )
    assert set(envelope.budgets) == {
        "definitions_load_seconds",
        "definitions_peak_rss_mib",
        "ingest_seconds",
        "reingest_seconds",
        "small_assets_seconds",
        "dbt_build_seconds",
        "aggregate_query_seconds",
    }


def test_envelope_doc_states_the_committed_numbers() -> None:
    envelope = bench.load_envelope(bench.DEFAULT_ENVELOPE)
    doc = (ROOT / "docs/reference/scale-envelope.md").read_text(encoding="utf-8")

    for value in (
        envelope.workload.rows_per_partition,
        envelope.workload.ingestion_assets,
        envelope.workload.dbt_models,
        envelope.workload.expected_assets,
    ):
        assert f"{value:,}" in doc
    for name, budget in envelope.budgets.items():
        assert f"| `{name}` | {budget:g} |" in doc


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema_version": 2}, "schema_version"),
        ({"budgets": {}}, "budgets must not be empty"),
        ({"budgets": {"ingest_seconds": 0}}, "positive number"),
        ({"budgets": {"ingest_seconds": True}}, "positive number"),
    ],
)
def test_invalid_envelope_is_refused(tmp_path, change, message) -> None:
    data = json.loads(bench.DEFAULT_ENVELOPE.read_text(encoding="utf-8"))
    data.update(change)
    path = tmp_path / "envelope.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        bench.load_envelope(path)


@pytest.mark.parametrize(
    "change",
    [{"dbt_models": 0}, {"rows_per_partition": -1}, {"ingestion_assets": 1.5}],
)
def test_invalid_workload_is_refused(change) -> None:
    fields = {**SMALL.__dict__, **change}
    with pytest.raises(ValueError):
        bench.Workload(**fields)


def test_scaled_workload_keeps_its_shape() -> None:
    smoke = bench.scaled(SMALL, 0.1)

    assert smoke.rows_per_partition == 25_000
    assert smoke.ingestion_assets == 1
    assert smoke.dbt_models == 2
    with pytest.raises(ValueError):
        bench.scaled(SMALL, 0)


def test_generated_project_declares_the_expected_workload(tmp_path) -> None:
    bench.write_workload(tmp_path, SMALL)
    workflows = tmp_path / "workflows"

    assets = sorted((workflows / "ingestion" / "scale").glob("scale_*.py"))
    models = sorted((workflows / "transforms" / "dbt" / "models" / "scale").glob("*.sql"))
    assert len(assets) == 1 + SMALL.ingestion_assets
    assert len(models) == SMALL.dbt_models
    for path in [*assets, workflows / "schemas" / "scale.py", tmp_path / bench.PROBE_PATH]:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    tables = [p for p in models if "materialized='table'" in p.read_text(encoding="utf-8")]
    assert len(tables) == SMALL.dbt_tables == 3
    assert all(f"'group': '{bench.DBT_GROUP}'" in p.read_text(encoding="utf-8") for p in models)
    sources = (models[0].parent / "sources.yml").read_text(encoding="utf-8")
    assert "name: raw_scale" in sources
    assert sources.count("      - name: ") == 1 + SMALL.ingestion_assets


def test_generated_events_are_deterministic_and_unique_per_partition(tmp_path) -> None:
    pytest.importorskip("dlt")
    module = tmp_path / "events.py"
    source = bench.events_module(SMALL)
    # Only the row generator is exercised; decorator registration needs a project.
    module.write_text(source.split("@phlo.ingest.dlt")[0], encoding="utf-8")
    spec = importlib.util.spec_from_file_location("scale_events_fixture", module)
    assert spec is not None and spec.loader is not None
    events = importlib.util.module_from_spec(spec)
    sys.modules["workflows.schemas.scale"] = type(sys)("workflows.schemas.scale")
    sys.modules["workflows.schemas.scale"].ScaleEventSchema = object  # type: ignore[attr-defined]
    try:
        spec.loader.exec_module(events)
    finally:
        sys.modules.pop("workflows.schemas.scale")

    day = list(events._batches("2026-12-07"))
    replay = list(events._batches("2026-12-07"))
    next_day = list(events._batches("2026-12-08"))
    ids = [i for batch in day for i in batch.column("event_id").to_pylist()]

    assert len(ids) == len(set(ids)) == SMALL.rows_per_partition
    assert [b.to_pylist() for b in day] == [b.to_pylist() for b in replay]
    assert max(ids) < min(next_day[0].column("event_id").to_pylist())
    assert set(day[0].column("category").to_pylist()) == set(bench.CATEGORIES)


def test_report_fails_over_budget_and_on_unmeasured_steps() -> None:
    envelope = bench.Envelope(
        stack="lakehouse",
        host={},
        workload=SMALL,
        budgets={"ingest_seconds": 10.0, "dbt_build_seconds": 20.0},
    )
    report = bench.Report(envelope)
    report.record("ingest_seconds", 9.5)
    report.record("ingest_rows_per_second", 1000.0, unit="rows/s")

    assert report.missing == ["dbt_build_seconds"]
    assert not report.passed

    report.record("dbt_build_seconds", 21.0)
    assert [m.name for m in report.violations] == ["dbt_build_seconds"]
    result = report.to_json()
    assert result["status"] == "fail"
    assert "| dbt_build_seconds | 21 s | 20 s | over |" in report.to_markdown()

    report.measurements[-1].value = 19.0
    assert report.passed
    assert report.to_json()["status"] == "pass"


def test_error_fails_the_report() -> None:
    envelope = bench.Envelope(stack="lakehouse", host={}, workload=SMALL, budgets={})
    report = bench.Report(envelope)
    report.error = "ScaleBenchmarkError: dbt built 3 relations"

    assert not report.passed
    assert "Error: ScaleBenchmarkError" in report.to_markdown()


def test_probe_output_is_found_among_logs() -> None:
    output = 'log line\nSCALE_PROBE {"rows": [[7]], "seconds": 0.1}\ntrailing log\n'

    assert bench.scalar(bench.parse_probe(output)) == 7
    with pytest.raises(bench.ScaleBenchmarkError):
        bench.parse_probe("no result")
    with pytest.raises(bench.ScaleBenchmarkError):
        bench.scalar({"rows": [[1], [2]]})


def test_failed_steps_report_the_errors_in_the_project_logs(tmp_path) -> None:
    logs = tmp_path / ".phlo" / "logs"
    logs.mkdir(parents=True)
    events = [
        {"event": "dagster_materialize_command_started", "level": "info"},
        {
            "event": "iceberg_table_merge_failed",
            "level": "error",
            "exception": "Traceback (most recent call last):\n  ...\nValueError: Incompatible type",
        },
        {"event": "dagster_materialize_command_failed", "level": "error"},
    ]
    (logs / "20261208.log").write_text(
        "not json\n" + "\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8"
    )

    assert bench.recent_errors(tmp_path) == [
        "iceberg_table_merge_failed: ValueError: Incompatible type",
        "dagster_materialize_command_failed",
    ]
    assert bench.recent_errors(tmp_path, limit=1) == ["dagster_materialize_command_failed"]
    assert bench.recent_errors(tmp_path / "missing") == []


class FakeStack:
    """Answers the benchmark's probes like a healthy stack running ``workload``."""

    def __init__(self, workload, *, rows_after_replay=None, built=None) -> None:
        self.workload = workload
        self.rows_after_replay = rows_after_replay
        self.built = workload.dbt_models if built is None else built
        self.materialized: list[list[str]] = []

    def probe(self, *args: str) -> dict:
        assert args == ("definitions",)
        return {
            "seconds": 1.0,
            "assets": self.workload.expected_assets,
            "checks": 2,
            "peak_rss_mib": 300,
        }

    def query(self, sql: str) -> dict:
        rows = self.workload.rows_per_partition
        if "information_schema" in sql:
            return {"seconds": 0.1, "rows": [[self.built]]}
        if "group by" in sql:
            per = rows // len(bench.CATEGORIES)
            counts = [per] * len(bench.CATEGORIES)
            counts[0] += rows - per * len(bench.CATEGORIES)
            return {
                "seconds": 0.2,
                "rows": [[c, n, 1.0] for c, n in zip(bench.CATEGORIES, counts, strict=True)],
            }
        if len(self.materialized) > 1 and self.rows_after_replay is not None:
            rows = self.rows_after_replay
        return {"seconds": 0.1, "rows": [[rows]]}

    def materialize(self, args, *, timeout: int) -> float:
        self.materialized.append(list(args))
        return 2.0


def test_measure_records_every_budgeted_step() -> None:
    envelope = bench.load_envelope(bench.DEFAULT_ENVELOPE)
    report = bench.Report(envelope)
    stack = FakeStack(envelope.workload)

    bench.measure(stack, report, "2026-12-07", repeats=3)

    assert report.passed, report.to_markdown()
    assert report.facts == {"assets": 301, "checks": 2}
    assert stack.materialized[0] == ["dlt_scale_events", "--partition", "2026-12-07"]
    assert stack.materialized[1] == stack.materialized[0]
    assert stack.materialized[2][1].count(",") == envelope.workload.ingestion_assets - 1
    assert stack.materialized[3][:2] == ["--select", f"group:{bench.DBT_GROUP}"]
    rate = next(m for m in report.measurements if m.name == "ingest_rows_per_second")
    assert rate.value == envelope.workload.rows_per_partition / 2.0


@pytest.mark.parametrize(
    ("stack_options", "message"),
    [
        ({"rows_after_replay": 2_000_000}, "merge appended"),
        ({"built": 199}, "dbt built 199 relations"),
    ],
)
def test_measure_fails_on_wrong_output(stack_options, message) -> None:
    envelope = bench.load_envelope(bench.DEFAULT_ENVELOPE)
    stack = FakeStack(envelope.workload, **stack_options)

    with pytest.raises(bench.ScaleBenchmarkError, match=message):
        bench.measure(stack, bench.Report(envelope), "2026-12-07", repeats=1)


def test_measure_fails_when_definitions_miss_assets() -> None:
    envelope = bench.load_envelope(bench.DEFAULT_ENVELOPE)
    stack = FakeStack(bench.scaled(envelope.workload, 0.5))

    with pytest.raises(bench.ScaleBenchmarkError, match="expected 301"):
        bench.measure(stack, bench.Report(envelope), "2026-12-07", repeats=1)


def test_main_writes_the_result_and_summary(tmp_path, monkeypatch) -> None:
    envelope = bench.load_envelope(bench.DEFAULT_ENVELOPE)
    workload = bench.scaled(envelope.workload, 0.1)
    stopped: list[object] = []
    run = object()
    monkeypatch.setattr(bench, "start_stack", lambda *_a, **_k: run)
    monkeypatch.setattr(bench, "stop_stack", stopped.append)
    monkeypatch.setattr(bench, "Stack", lambda _run: FakeStack(workload))
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    output = tmp_path / "out" / "result.json"

    assert bench.main(["--scale", "0.1", "--output", str(output), "--repeats", "1"]) == 0

    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == "pass"
    assert result["workload"]["dbt_models"] == workload.dbt_models
    assert stopped == [run]
    assert "## Scale envelope: pass" in summary.read_text(encoding="utf-8")


def test_main_fails_when_the_stack_does_not_start(tmp_path, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise bench.ScaleBenchmarkError("host preflight failed")

    monkeypatch.setattr(bench, "start_stack", broken)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    output = tmp_path / "result.json"

    assert bench.main(["--output", str(output)]) == 1
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == "fail"
    assert result["error"] == "ScaleBenchmarkError: host preflight failed"
    assert result["missing"]
