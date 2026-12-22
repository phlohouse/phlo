"""Check the crash recovery test's generated workload, data checks and verdicts."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
import time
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


# ---------------------------------------------------------------------------
# Scenario logic against a scripted stack


HASH = "a" * 16


class FakeStack:
    """A stack whose WAP runs step through scripted report states."""

    def __init__(self, rows: int = ROWS, runs: list[list[dict]] | None = None) -> None:
        self.rows = rows
        self.data: dict[tuple[str, str], tuple[int, int, int, int]] = {}
        self.runs = list(runs or [])
        self.states: dict[str, list[dict]] = {}
        self.tables: dict[str, tuple[str, str]] = {}
        self.current: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.hashes = {"main": HASH}
        self.published: dict[str, str] = {}
        self.pending: list[dict] = []

    def complete(self, table: str, partition: str) -> None:
        low, high = crash.expected_range(partition, self.rows)
        self.data[(table, partition)] = (self.rows, self.rows, low, high)

    def ingest(self, table, partition, *, crash=None, marker=(), delay=1.0):
        self.calls.append(("ingest", table, partition, crash is not None, tuple(marker)))
        if crash is not None:
            crash()
            return 137, "1s after 'marker'"
        self.complete(table, partition)
        return 0, ""

    def observe(self, table, partition):
        return self.data.get((table, partition), (0, 0, -1, -1))

    def kill(self, *services):
        self.calls.append(("kill", services))

    def freeze_and_kill(self, service):
        self.calls.append(("freeze", service))

    def restart(self, *services):
        self.calls.append(("restart", services))

    def launch_wap(self, table, partition):
        logical = f"run-{len(self.states)}"
        self.states[logical] = self.runs.pop(0)
        self.tables[logical] = (table, partition)
        self.current[logical] = {}
        return logical, f"wap/{logical}"

    def wait_ref_moves(self, branch):
        self.calls.append(("moves", branch))

    def report(self, logical):
        return self.current[logical]

    def wait_report(self, logical, done, *, what, timeout=0, poll=0):
        while True:
            report = self.current[logical]
            if report.get("status") == "promoted":
                self.complete(*self.tables[logical])
            if done(report):
                return report
            if not self.states[logical]:
                raise crash.CrashRecoveryError(f"never reached {what}")
            self.current[logical] = self.states[logical].pop(0)

    def ref_hash(self, ref):
        return self.hashes.get(ref)

    def published_source(self, ref):
        return self.published.get(ref, self.hashes.get(ref))

    def phlo(self, args, **_kwargs):
        self.calls.append(("phlo", tuple(args)))
        if list(args[:2]) == ["wap", "list"]:
            return SimpleNamespace(stdout=json.dumps({"data": {"items": self.pending}}))
        return SimpleNamespace(stdout="")


def _runner(stack: FakeStack) -> object:
    return crash.Scenarios(stack, ROWS, crash.date(2026, 12, 7))


def _publish_states(**extra) -> list[dict]:
    return [
        {"status": "running"},
        {"status": "running", "merge_state": "merge_started", "source_hash": HASH},
        {"status": "promoted", "merge_state": "merged", "source_hash": HASH, **extra},
    ]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch) -> None:
    clock = SimpleNamespace(sleep=lambda _seconds: None, monotonic=time.monotonic)
    monkeypatch.setattr(crash, "time", clock)


def test_partitions_count_down_from_the_first_day() -> None:
    runner = _runner(FakeStack())
    assert [runner.partition(), runner.partition()] == ["2026-12-07", "2026-12-06"]


@pytest.mark.parametrize("replay", [False, True])
def test_ingest_crash_records_an_unchanged_partition_and_a_complete_rerun(replay) -> None:
    stack = FakeStack()
    outcome = crash.Outcome("ingest: catalog", "ingest", list(crash.CATALOG))
    _runner(stack).ingest_crash(outcome, replay=replay)
    assert outcome.passed
    assert outcome.after_crash == "unchanged"
    assert outcome.crash_point == "1s after 'marker'; run exited 137"
    assert ("kill", crash.CATALOG) in stack.calls and ("restart", crash.CATALOG) in stack.calls


def test_query_engine_crash_aims_at_the_first_step() -> None:
    stack = FakeStack()
    outcome = crash.Outcome("ingest: query engine", "ingest", list(crash.QUERY_ENGINE))
    _runner(stack).ingest_crash(outcome)
    assert [c[4] for c in stack.calls if c[0] == "ingest" and c[3]] == [("STEP_START",)]


def test_ingest_crash_fails_on_a_partial_partition() -> None:
    stack = FakeStack()

    def partial() -> None:
        stack.data[(crash.TABLE, "2026-12-07")] = (10, 10, 0, 9)

    stack.kill = lambda *_s: partial()
    with pytest.raises(crash.CrashRecoveryError):
        _runner(stack).ingest_crash(crash.Outcome("x", "ingest", ["nessie"]))


def test_interrupted_wap_write_that_recovers_publishes_once() -> None:
    stack = FakeStack(runs=[[{"status": "running"}, {"status": "promoted"}]])
    outcome = crash.Outcome("WAP write: orchestrator", "wap-write", ["dagster-code"])
    _runner(stack).wap_write_crash(outcome)
    assert outcome.passed
    assert outcome.resumed == "original run: promoted"
    assert ("moves", "wap/run-0") in stack.calls


def test_failed_wap_write_is_relaunched() -> None:
    stack = FakeStack(runs=[[{"status": "failed"}], [{"status": "promoted"}]])
    outcome = crash.Outcome("WAP write: object store", "wap-write", ["minio"])
    _runner(stack).wap_write_crash(outcome)
    assert outcome.resumed == "original run failed; relaunch: promoted"
    assert outcome.after_crash == "unchanged"


def test_wap_write_that_reaches_main_without_publication_fails() -> None:
    stack = FakeStack(runs=[[{"status": "running"}]])
    stack.kill = lambda *_s: stack.complete(crash.TABLE, "2026-12-07")
    with pytest.raises(crash.CrashRecoveryError, match="without being promoted"):
        _runner(stack).wap_write_crash(crash.Outcome("x", "wap-write", ["minio"]))


def test_failed_wap_write_that_still_published_fails() -> None:
    stack = FakeStack(runs=[[{"status": "failed"}]])
    original = stack.wait_report

    def wait(logical, done, **kwargs):
        report = original(logical, done, **kwargs)
        stack.data[(crash.TABLE, "2026-12-07")] = (10, 10, 0, 9)
        return report

    stack.wait_report = wait
    with pytest.raises(crash.CrashRecoveryError):
        _runner(stack).wap_write_crash(crash.Outcome("x", "wap-write", ["minio"]))


@pytest.mark.parametrize("killed", [["dagster-code"], ["nessie"]])
def test_wap_publish_crash_finishes_the_audited_candidate(killed) -> None:
    stack = FakeStack(runs=[_publish_states()])
    outcome = crash.Outcome("WAP publish", "wap-publish", killed)
    _runner(stack).wap_publish_crash(outcome)
    assert outcome.passed
    assert outcome.crash_point == "publication merge_started"
    assert outcome.resumed == "sensor: promoted once"
    frozen = ("freeze", "dagster-code") in stack.calls
    assert frozen == (killed == ["dagster-code"])


def test_wap_publish_of_another_candidate_fails() -> None:
    states = _publish_states()
    states[-1]["source_hash"] = "b" * 16
    stack = FakeStack(runs=[states])
    with pytest.raises(crash.CrashRecoveryError, match="not the audited candidate"):
        _runner(stack).wap_publish_crash(crash.Outcome("x", "wap-publish", ["minio"]))


def test_wap_publish_fails_when_main_is_not_the_candidate() -> None:
    stack = FakeStack(runs=[_publish_states()])
    stack.hashes["main"] = "c" * 16
    with pytest.raises(crash.CrashRecoveryError, match="not the published candidate"):
        _runner(stack).wap_publish_crash(crash.Outcome("x", "wap-publish", ["trino"]))


def test_wap_publish_accepts_a_publication_commit_of_the_candidate() -> None:
    stack = FakeStack(runs=[_publish_states()])
    stack.hashes["main"] = "d" * 16
    stack.published["main"] = HASH
    outcome = crash.Outcome("x", "wap-publish", ["trino"])
    _runner(stack).wap_publish_crash(outcome)
    assert outcome.passed


def _held() -> dict:
    return {
        "status": "promotion_blocked",
        "failure_reason": "approval_required",
        "approval": {"state": "awaiting", "candidate": "cand-1"},
    }


def test_approval_hold_survives_a_full_restart_and_publishes_once() -> None:
    pytest.importorskip("phlo.wap_approval")
    approval = {"state": "approved", "candidate": "cand-1", "decided_by": "ci"}
    stack = FakeStack(runs=[[_held(), *_publish_states(approval=approval)]])
    stack.pending = [{"run_id": "run-0", "candidate": "cand-1"}]
    outcome = crash.Outcome("approval", "approval", list(crash.ALL_SERVICES))
    _runner(stack).approval_crash(outcome)
    assert outcome.passed
    assert outcome.killed == [*crash.ALL_SERVICES, "then dagster-code"]
    assert outcome.after_crash.startswith("held, candidate intact")
    approve = next(c[1] for c in stack.calls if c[0] == "phlo" and c[1][1] == "approve")
    assert approve[:5] == ("wap", "approve", "run-0", "--candidate", "cand-1")


def test_approval_hold_that_lost_its_candidate_fails() -> None:
    pytest.importorskip("phlo.wap_approval")
    stack = FakeStack(runs=[[_held()]])
    stack.pending = [{"run_id": "run-0", "candidate": "other"}]
    with pytest.raises(crash.CrashRecoveryError, match="not intact"):
        _runner(stack).approval_crash(crash.Outcome("x", "approval", []))


def test_published_run_without_approval_evidence_fails() -> None:
    pytest.importorskip("phlo.wap_approval")
    stack = FakeStack(runs=[[_held(), *_publish_states()]])
    stack.pending = [{"run_id": "run-0", "candidate": "cand-1"}]
    with pytest.raises(crash.CrashRecoveryError, match="no approval evidence"):
        _runner(stack).approval_crash(crash.Outcome("x", "approval", []))


def test_run_scenarios_enables_wap_once_and_keeps_going_after_a_failure(monkeypatch) -> None:
    stack = FakeStack(runs=[[{"status": "promoted"}]])
    enabled: list[object] = []
    monkeypatch.setattr(crash, "enable_wap", enabled.append)
    report = crash.Report(rows=ROWS)
    scenarios = [
        ("replay", "ingest", ("dagster",), "ingest_replay"),
        ("broken", "wap-publish", ("nessie",), "no_such_method"),
        ("write", "wap-write", ("minio",), "wap_write_crash"),
    ]
    crash.run_scenarios(stack, report, scenarios, crash.date(2026, 12, 7))
    assert enabled == [stack]
    assert [o.passed for o in report.outcomes] == [True, False, True]
    assert report.outcomes[1].error.startswith("AttributeError")


def test_enable_wap_appends_the_config_once(tmp_path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    stack = FakeStack()
    stack.project_dir = tmp_path
    crash.enable_wap(stack)
    crash.enable_wap(stack)
    assert (tmp_path / "phlo.yaml").read_text(encoding="utf-8").count("\nwap:\n") == 1
    assert stack.calls.count(("restart", ("dagster-daemon",))) == 2


# ---------------------------------------------------------------------------
# Stack plumbing with Docker and phlo stubbed out


def _stack(tmp_path, **run) -> object:
    return crash.Stack(SimpleNamespace(project_dir=tmp_path / "lakeproj", **run))


def _completed(stdout: str = "", returncode: int = 0, stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def test_container_requires_exactly_one_match(tmp_path, monkeypatch) -> None:
    outputs = iter(["abc\n", "", "a\nb\n"])
    monkeypatch.setattr(crash.subprocess, "run", lambda *_a, **_k: _completed(next(outputs)))
    stack = _stack(tmp_path)
    assert stack.container("nessie") == "abc"
    for _ in range(2):
        with pytest.raises(crash.CrashRecoveryError):
            stack.container("nessie")


def test_kill_freeze_and_restart_wait_for_health(tmp_path, monkeypatch) -> None:
    commands: list[list[str]] = []
    health = iter(["running starting", "running healthy", "running"])

    def run(argv, **_kwargs):
        commands.append(argv)
        if argv[1] == "ps":
            return _completed("cid\n")
        if argv[1] == "inspect":
            return _completed(next(health))
        return _completed()

    monkeypatch.setattr(crash.subprocess, "run", run)
    stack = _stack(tmp_path)
    stack.kill("nessie")
    stack.freeze_and_kill("dagster-code")
    stack.restart("nessie", "trino")
    verbs = [c[1] for c in commands if c[1] != "ps"]
    assert verbs == ["kill", "pause", "kill", "unpause", "start", "start", *["inspect"] * 3]


def test_restart_gives_up_on_an_unhealthy_service(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        crash.subprocess,
        "run",
        lambda argv, **_k: _completed("cid" if argv[1] == "ps" else "exited"),
    )
    clock = iter([0.0, 1000.0])
    monkeypatch.setattr(crash, "_now", lambda: next(clock))
    with pytest.raises(crash.CrashRecoveryError, match="did not become healthy"):
        _stack(tmp_path).restart("nessie", timeout=10)


def test_phlo_failure_carries_output_and_recent_errors(tmp_path, monkeypatch) -> None:
    result = _completed("out", 1, "err")
    stack = _stack(tmp_path, phlo=lambda *_a, **_k: result)
    monkeypatch.setattr(crash.envelope, "recent_errors", lambda _p: ["boom"])
    with pytest.raises(crash.CrashRecoveryError, match="boom"):
        stack.phlo(["materialize"])
    ok = _stack(tmp_path, phlo=lambda *_a, **_k: _completed("fine"))
    assert ok.phlo(["status"]).stdout == "fine"


def test_observe_reads_the_probe_and_treats_a_missing_table_as_empty(tmp_path, monkeypatch) -> None:
    stack = _stack(tmp_path)
    answers = iter(
        [
            crash.CrashRecoveryError("Schema 'raw' does not exist"),
            crash.CrashRecoveryError("transient"),
            _completed("probe"),
        ]
    )

    def phlo(_args, **_kwargs):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    stack.phlo = phlo
    monkeypatch.setattr(crash.envelope, "parse_probe", lambda _t: {"rows": [["4", "4", "1", "4"]]})
    assert stack.observe(crash.TABLE, PARTITION) == (0, 0, -1, -1)
    assert stack.observe(crash.TABLE, PARTITION) == (4, 4, 1, 4)


def test_ingest_argv_turns_on_file_rotation(tmp_path) -> None:
    stack = _stack(tmp_path)
    argv = ["docker", "exec", "cid", "python", "-m", "x"]
    stack.phlo = lambda *_a, **_k: _completed(json.dumps({"data": {"argv": argv}}))
    assert stack.ingest_argv(crash.TABLE, PARTITION) == [
        "docker",
        "exec",
        "-e",
        f"DATA_WRITER__FILE_MAX_ITEMS={crash.FILE_MAX_ITEMS}",
        "cid",
        "python",
        "-m",
        "x",
    ]


class _Process:
    def __init__(self, lines: list[str], code: int) -> None:
        self.stdout = iter(lines)
        self.code = code

    def wait(self, timeout=None) -> int:
        return self.code


def test_ingest_fires_the_crash_once_after_the_marker(tmp_path, monkeypatch) -> None:
    stack = _stack(tmp_path)
    stack.ingest_argv = lambda *_a: ["true"]
    lines = ["start\n", "STEP_START\n", "STEP_START again\n"]
    monkeypatch.setattr(crash.subprocess, "Popen", lambda *_a, **_k: _Process(lines, 137))
    fired: list[int] = []
    code, point = stack.ingest(
        crash.TABLE, PARTITION, crash=lambda: fired.append(1), marker=("STEP_START",), delay=0
    )
    assert (code, point) == (137, "0s after 'STEP_START'")
    for _ in range(100):
        if fired:
            break
        crash.threading.Event().wait(0.01)
    assert fired == [1]


def test_ingest_reports_failures_and_missed_markers(tmp_path, monkeypatch) -> None:
    stack = _stack(tmp_path)
    stack.ingest_argv = lambda *_a: ["true"]
    monkeypatch.setattr(crash.subprocess, "Popen", lambda *_a, **_k: _Process(["x\n"], 1))
    with pytest.raises(crash.CrashRecoveryError, match="ingest failed"):
        stack.ingest(crash.TABLE, PARTITION)
    with pytest.raises(crash.CrashRecoveryError, match="never reached"):
        stack.ingest(crash.TABLE, PARTITION, crash=lambda: None)


def test_launch_wap_runs_as_the_runtime_user(tmp_path, monkeypatch) -> None:
    commands: list[list[str]] = []

    def run(argv, **_kwargs):
        commands.append(argv)
        if argv[1] == "ps":
            return _completed("cid\n")
        if argv[1] == "inspect":
            return _completed("PHLO_RUNTIME_UID=1000\nPHLO_RUNTIME_GID=1001\nPATH=/bin\n")
        data = {"data": {"logical_run_id": "run-9", "branch": "wap/run-9"}}
        return _completed("log line\n" + json.dumps(data))

    monkeypatch.setattr(crash.subprocess, "run", run)
    assert _stack(tmp_path).launch_wap(crash.TABLE, PARTITION) == ("run-9", "wap/run-9")
    assert commands[-1][4:6] == ["--user", "1000:1001"]


def test_launch_wap_failure_shows_the_output(tmp_path, monkeypatch) -> None:
    def run(argv, **_kwargs):
        return _completed("cid\n" if argv[1] == "ps" else "", 1, "denied")

    monkeypatch.setattr(crash.subprocess, "run", run)
    with pytest.raises(crash.CrashRecoveryError, match="denied"):
        _stack(tmp_path).launch_wap(crash.TABLE, PARTITION)


def test_wait_report_returns_fails_or_times_out(tmp_path) -> None:
    stack = _stack(tmp_path)
    reports = stack.project_dir / ".phlo" / "wap-reports"
    reports.mkdir(parents=True)
    assert stack.report("run-1") == {}
    (reports / "run-1.json").write_text(json.dumps({"status": "promoted"}), encoding="utf-8")
    assert stack.wait_report("run-1", crash.promoted, what="x")["status"] == "promoted"
    (reports / "run-2.json").write_text(json.dumps({"status": "rejected"}), encoding="utf-8")
    with pytest.raises(crash.CrashRecoveryError, match="failed waiting"):
        stack.wait_report("run-2", crash.promoted, what="x")
    with pytest.raises(crash.CrashRecoveryError, match="never reached"):
        stack.wait_report("run-3", crash.promoted, what="x", timeout=0)


def test_ref_hash_and_waiting_for_the_first_commit(tmp_path, monkeypatch) -> None:
    stack = _stack(tmp_path, reload_env=lambda: {"NESSIE_PORT": "1"})
    heads = iter([{"reference": {"hash": "h1"}}, {"reference": {"hash": "h1"}}, {}])
    monkeypatch.setattr(stack, "nessie", lambda _path: next(heads))
    assert stack.ref_hash("main") == "h1"
    assert stack.ref_hash("main") == "h1"
    assert stack.ref_hash("gone") is None
    moves = iter([None, "h1", "h1", "h2"])
    monkeypatch.setattr(stack, "ref_hash", lambda _ref: next(moves))
    stack.wait_ref_moves("wap/x")
    monkeypatch.setattr(stack, "ref_hash", lambda _ref: "h1")
    with pytest.raises(crash.CrashRecoveryError, match="never received a commit"):
        stack.wait_ref_moves("wap/x", timeout=0)


def test_publication_predicates() -> None:
    assert crash.publication_started({"merge_state": "merge_started"})
    assert not crash.publication_started({"merge_state": None})
    assert crash.promoted({"status": "promoted"})
    assert crash.awaiting_approval(_held())
    assert not crash.awaiting_approval({"status": "promoted"})


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        (
            {
                "hash": "m" * 16,
                "parentCommitHashes": ["t" * 16, HASH],
                "allProperties": {"phlo.published_source_hash": [HASH]},
            },
            HASH,
        ),
        ({"hash": "m" * 16, "parentCommitHashes": ["t" * 16]}, "m" * 16),
        (
            {
                "hash": "m" * 16,
                "parentCommitHashes": ["t" * 16, "x" * 16],
                "allProperties": {"phlo.published_source_hash": [HASH]},
            },
            "m" * 16,
        ),
    ],
)
def test_published_source_reads_the_publication_commit(meta, expected) -> None:
    stack = object.__new__(crash.Stack)
    stack.ref_hash = lambda ref: "m" * 16
    stack.nessie = lambda path: {"logEntries": [{"commitMeta": meta}]}
    assert stack.published_source("main") == expected


def test_published_source_falls_back_to_the_head_without_history() -> None:
    stack = object.__new__(crash.Stack)
    stack.ref_hash = lambda ref: "h" * 16

    def unreachable(path):
        raise OSError("down")

    stack.nessie = unreachable
    assert stack.published_source("main") == "h" * 16


def test_object_store_scenarios_kill_the_chosen_store() -> None:
    """With --object-store seaweedfs, every scenario that killed MinIO kills SeaweedFS."""
    swapped = crash.with_object_store(crash.SCENARIOS, ("seaweedfs",))
    assert [s[0] for s in swapped] == [s[0] for s in crash.SCENARIOS]
    killed = {name: services for name, _, services, _ in swapped}
    assert killed["ingest: object store"] == ("seaweedfs",)
    assert "minio" not in killed["approval: everything, then orchestrator"]
    assert "seaweedfs" in killed["approval: everything, then orchestrator"]
    assert killed["ingest: orchestrator"] == ("dagster",)


def test_use_object_store_restarts_the_chosen_store(monkeypatch) -> None:
    monkeypatch.setattr(crash, "ALL_SERVICES", crash.ALL_SERVICES)
    crash._use_object_store(("seaweedfs",))
    assert "seaweedfs" in crash.ALL_SERVICES
    assert "minio" not in crash.ALL_SERVICES


def test_object_store_option_defaults_to_minio() -> None:
    assert crash.parse_args([]).object_store == "minio"
    assert crash.parse_args(["--object-store", "seaweedfs"]).object_store == "seaweedfs"


def test_swap_object_store_moves_a_fresh_project_off_minio(tmp_path, monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(crash.subprocess, "run", lambda cmd, **_: calls.append(cmd))
    (tmp_path / "phlo.yaml").write_text("name: p\n", encoding="utf-8")
    phlo_calls: list[list[str]] = []
    run = SimpleNamespace(
        project_dir=tmp_path,
        project_python=tmp_path / ".venv/bin/python",
        phlo_source=ROOT,
        phlo=lambda cmd, timeout: phlo_calls.append(cmd),
        reload_env=dict,
    )
    sys.path.insert(0, str(ROOT / "scripts"))
    import run_golden_path as golden

    crash._swap_object_store(run, golden, "seaweedfs")
    assert run.object_store == "seaweedfs"
    assert str(ROOT / "packages/phlo-seaweedfs") in calls[0]
    config = (tmp_path / "phlo.yaml").read_text(encoding="utf-8")
    assert "enabled: [seaweedfs]" in config and "disabled: [minio]" in config
    assert phlo_calls[0][:2] == ["services", "init"]
    assert golden._core_services(run) == ["postgres", "seaweedfs", "nessie", "trino", "dagster"]
