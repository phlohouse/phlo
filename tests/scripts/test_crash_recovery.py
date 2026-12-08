"""Check the crash recovery test's generated workload, data checks and verdicts."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "crash_recovery", ROOT / "scripts/benchmarks/crash_recovery.py"
)
assert SPEC is not None and SPEC.loader is not None
crash = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = crash
SPEC.loader.exec_module(crash)

ROWS = 400_000
PARTITION = "2026-12-07"


def _complete(partition: str = PARTITION) -> tuple[int, int, int, int]:
    low, high = crash.expected_range(partition, ROWS)
    return ROWS, ROWS, low, high


def test_generated_project_declares_both_assets(tmp_path) -> None:
    crash.write_workload(tmp_path, ROWS)
    workflows = tmp_path / "workflows"
    module = workflows / "ingestion" / "crash" / f"{crash.TABLE}.py"
    for path in [module, workflows / "schemas" / "crash.py", tmp_path / crash.envelope.PROBE_PATH]:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    source = module.read_text(encoding="utf-8")
    assert f'table_name="{crash.TABLE}"' in source
    assert f'table_name="{crash.APPROVED_TABLE}"' in source
    assert source.count("approve=True") == 1


def test_generated_rows_match_the_expected_key_range(tmp_path) -> None:
    pytest.importorskip("dlt")
    module = tmp_path / "events.py"
    module.write_text(crash.events_module(ROWS).split("@phlo.ingest.dlt")[0], encoding="utf-8")
    spec = importlib.util.spec_from_file_location("crash_events_fixture", module)
    assert spec is not None and spec.loader is not None
    events = importlib.util.module_from_spec(spec)
    sys.modules["workflows.schemas.crash"] = SimpleNamespace(CrashEventSchema=object)
    try:
        spec.loader.exec_module(events)
    finally:
        sys.modules.pop("workflows.schemas.crash")
    ids = [i for batch in events._batches(PARTITION) for i in batch.column("event_id").to_pylist()]
    assert len(ids) == len(set(ids)) == ROWS
    assert (min(ids), max(ids)) == crash.expected_range(PARTITION, ROWS)
    assert max(ids) < crash.expected_range("2026-12-08", ROWS)[0]


def test_classify_accepts_only_the_old_state_or_the_complete_partition() -> None:
    assert crash.classify((0, 0, -1, -1), 0, PARTITION, ROWS) == "unchanged"
    assert crash.classify(_complete(), 0, PARTITION, ROWS) == "complete"
    assert crash.classify(_complete(), ROWS, PARTITION, ROWS) == "unchanged"
    low, _ = crash.expected_range(PARTITION, ROWS)
    with pytest.raises(crash.CrashRecoveryError, match="partial publish: 200000 of 400000"):
        crash.classify((200_000, 200_000, low, low + 199_999), 0, PARTITION, ROWS)
    with pytest.raises(crash.CrashRecoveryError, match="duplicated"):
        crash.classify((ROWS + 5, ROWS, *_complete()[2:]), 0, PARTITION, ROWS)


def test_require_complete_refuses_lost_or_shifted_rows() -> None:
    crash.require_complete(_complete(), PARTITION, ROWS)
    count, distinct, low, high = _complete()
    for observed in [
        (count - 1, distinct - 1, low, high),
        (count, distinct - 1, low, high),
        (count, distinct, low + 1, high + 1),
    ]:
        with pytest.raises(crash.CrashRecoveryError, match="after resuming"):
            crash.require_complete(observed, PARTITION, ROWS)


def test_report_passes_only_when_every_scenario_passed() -> None:
    report = crash.Report(rows=ROWS)
    assert not report.passed
    report.outcomes.append(crash.Outcome("ingest: catalog", "ingest", ["nessie"]))
    assert report.passed
    report.outcomes.append(crash.Outcome("x", "wap-publish", ["minio"], error="partial"))
    assert not report.passed
    result = report.to_json()
    assert result["status"] == "fail"
    assert [s["passed"] for s in result["scenarios"]] == [True, False]
    assert "FAIL: partial" in report.to_markdown()


def test_scenarios_cover_every_service_and_stage() -> None:
    killed = {service for _, _, services, _ in crash.SCENARIOS for service in services}
    assert {"nessie", "minio", "trino", "dagster", "dagster-code"} <= killed
    stages = {stage for _, stage, _, _ in crash.SCENARIOS}
    assert stages == {"ingest", "wap-write", "wap-publish", "approval"}
    names = [name for name, *_ in crash.SCENARIOS]
    assert len(names) == len(set(names))
    assert [name for name, *_ in crash.selected(["wap publish"])] == [
        name for name in names if name.startswith("WAP publish")
    ]


def test_ingest_scenarios_run_before_wap_is_enabled() -> None:
    stages = [stage for _, stage, _, _ in crash.SCENARIOS]
    assert stages.index("wap-write") > max(i for i, s in enumerate(stages) if s == "ingest")


def test_rows_must_span_several_staged_files() -> None:
    with pytest.raises(SystemExit):
        crash.parse_args(["--rows", "1000"])


def test_main_records_a_stack_that_did_not_start(tmp_path, monkeypatch) -> None:
    def broken(*_args, **_kwargs):
        raise crash.CrashRecoveryError("host preflight failed")

    monkeypatch.setattr(crash, "start_stack", broken)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    output = tmp_path / "result.json"

    assert crash.main(["--output", str(output)]) == 1
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == "fail"
    assert result["error"] == "CrashRecoveryError: host preflight failed"
    assert "## Crash recovery: FAIL" in summary.read_text(encoding="utf-8")


def test_main_runs_the_scenarios_and_stops_the_stack(tmp_path, monkeypatch) -> None:
    stopped: list[object] = []
    run = SimpleNamespace(project_dir=tmp_path / "project")
    monkeypatch.setattr(crash, "start_stack", lambda *_a, **_k: run)
    monkeypatch.setattr(crash.envelope, "stop_stack", stopped.append)

    def fake_run(_stack, report, scenarios, _first):
        report.outcomes.extend(
            crash.Outcome(name, stage, list(k)) for name, stage, k, _ in scenarios
        )

    monkeypatch.setattr(crash, "run_scenarios", fake_run)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    output = tmp_path / "result.json"

    assert crash.main(["--only", "ingest", "--output", str(output)]) == 0
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["status"] == "pass"
    assert {s["stage"] for s in result["scenarios"]} == {"ingest"}
    assert stopped == [run]
