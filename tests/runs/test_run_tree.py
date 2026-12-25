"""The run journal, the tree built from it, and how it prints."""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.runs import capture, journal
from phlo.runs.code_version import CodeVersion
from phlo.runs.live import LiveRunView, run_result_lines
from phlo.runs.render import duration, render_runs, render_tree
from phlo.runs.tree import build_run_tree

RUN = "df48896a-1b53-4e38-9227-7d2b75435221"


def _event(
    name: str,
    *,
    at: str,
    span: str | None = None,
    parent: str | None = None,
    run_id: str | None = RUN,
    duration_ms: float | None = None,
    outcome: str = "success",
    severity: str = "info",
    attributes: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
    retry: int | None = None,
    asset: str | None = "dlt_orders",
) -> dict[str, Any]:
    return {
        "event_id": f"{at}-{name}-{span}",
        "event": name,
        "outcome": outcome,
        "severity": severity,
        "started_at": f"2026-12-10T14:40:{at}Z",
        "observed_at": f"2026-12-10T14:40:{at}Z",
        "duration_ms": duration_ms,
        "attributes": attributes or {},
        "error": error,
        "correlation": {
            "run_id": run_id,
            "span_id": span,
            "parent_span_id": parent,
            "asset_key": asset,
            "partition_key": "2026-12-09",
            "extra": {} if retry is None else {"retry_number": retry},
        },
    }


def _failed_attempt(second: int, retry: int) -> list[dict[str, Any]]:
    step, stage = f"step{retry}", f"stage{retry}"
    message = "vendor API refused the connection: HTTP 503"
    return [
        _event(
            "application.log",
            at=f"{second}.100",
            span=stage,
            attributes={"message": "calling the vendor", "level": "INFO", "origin": "user"},
        ),
        _event(
            "application.log",
            at=f"{second}.150",
            span=step,
            severity="warn",
            attributes={"message": "auth_dev_mode_active", "level": "WARNING", "standing": True},
        ),
        _event(
            "pipeline.stage",
            at=f"{second}.050",
            span=stage,
            parent=step,
            duration_ms=120,
            outcome="failure",
            attributes={"stage": "extract", "plan": ["extract", "validate", "write"]},
            error={"message": message, "exception_type": "ConnectionError"},
        ),
        _event(
            "pipeline.step",
            at=f"{second}.000",
            span=step,
            duration_ms=250,
            outcome="failure",
            retry=retry,
            attributes={
                "error_file": "workflows/ingestion/orders.py",
                "error_line": 22,
                "error_function": "orders",
                "error_type": "ConnectionError",
            },
            error={"message": message, "code": "CONNECTIONERROR"},
        ),
    ]


def _successful_run() -> list[dict[str, Any]]:
    return [
        _event(
            "pipeline.stage",
            at="18.100",
            span="ex",
            parent="st",
            duration_ms=200,
            attributes={"stage": "extract"},
        ),
        _event(
            "pipeline.stage",
            at="18.400",
            span="wr",
            parent="st",
            duration_ms=700,
            attributes={"stage": "write", "detail": "merge into raw.orders"},
        ),
        _event(
            "iceberg.commit",
            at="18.500",
            span="co",
            parent="wr",
            duration_ms=599,
            attributes={
                "table": "raw.orders",
                "branch": "main",
                "rows_added": 1200,
                "rows_removed": 3,
                "snapshot_id_after": "42",
            },
        ),
        _event(
            "trino.query",
            at="18.450",
            span="q1",
            parent="wr",
            duration_ms=80,
            attributes={"query_class": "select", "row_count": 4, "query_id": "20261210_1"},
        ),
        _event(
            "quality.check",
            at="19.300",
            span="st",
            attributes={"check_name": "pandera_contract", "passed": True},
        ),
        _event("phlo.lineage", at="19.310", span="st"),
        _event("pipeline.step", at="18.000", span="st", duration_ms=1500, retry=0),
        _event("asset.materialize", at="19.400", span="mat", duration_ms=0),
        _event("pipeline.run", at="19.500", duration_ms=7000, asset=None),
    ]


def test_work_is_filed_under_the_stage_that_did_it() -> None:
    tree = build_run_tree(RUN, _successful_run())

    assert tree.status == "ok"
    assert tree.duration_ms == 7000
    step = tree.steps[0]
    assert step.key == "dlt_orders"
    assert [a.number for a in step.attempts] == [1]
    stages = [c for c in step.last.node.children if c.kind == "stage"]
    assert [s.label for s in stages] == ["extract", "write"]
    assert [c.kind for c in stages[1].children] == ["query", "commit"]
    # An operation with no enclosing step still lands under its asset.
    assert "materialize" in [c.kind for c in step.last.node.children]

    text = "\n".join(render_tree(tree))
    assert "dlt_orders  ok  1.5s" in text
    assert "commit  raw.orders  on main  +1,200 -3 rows  snapshot 42  ok  599ms" in text
    assert "query  select  4 rows  20261210_1" in text
    assert "check  pandera_contract passed" in text
    assert "phlo.lineage" not in text
    assert "phlo.lineage" in "\n".join(render_tree(tree, verbose=True))


def test_a_failed_run_names_the_cause_and_every_attempt() -> None:
    events = [e for retry in range(3) for e in _failed_attempt(30 + retry, retry)]
    tree = build_run_tree(RUN, events)

    assert tree.status == "failed"
    assert [a.number for a in tree.steps[0].attempts] == [1, 2, 3]
    cause = tree.cause()
    assert cause is not None
    assert cause.stage == "extract"
    assert cause.error_type == "ConnectionError"
    assert (cause.file, cause.line, cause.function) == (
        "workflows/ingestion/orders.py",
        22,
        "orders",
    )
    assert cause.same_error_attempts == cause.attempts == 3
    assert cause.not_run == ["validate", "write"]

    lines = render_tree(tree)
    text = "\n".join(lines)
    assert "attempt 1 of 3  failed" in text
    # Only the last attempt is opened, so the user line appears once.
    assert text.count("calling the vendor") == 1
    assert "auth_dev_mode_active" not in text
    assert "Cause  ConnectionError: vendor API refused the connection: HTTP 503" in text
    assert "raised at workflows/ingestion/orders.py:22 in orders during extract" in text
    assert "the same error on all 3 attempts" in text
    assert "did not run: validate, write" in text

    first = "\n".join(render_tree(tree, attempt=1))
    assert first.count("calling the vendor") == 1
    assert json.dumps(tree.to_dict())


def test_level_hides_your_own_lines_below_it() -> None:
    tree = build_run_tree(RUN, _failed_attempt(30, 0))

    assert "calling the vendor" in "\n".join(render_tree(tree))
    assert "calling the vendor" not in "\n".join(render_tree(tree, level="warn"))
    assert "vendor API refused" in "\n".join(render_tree(tree, level="error"))


def test_a_run_with_no_readable_start_time_is_still_listed() -> None:
    runs = [
        journal.RunSummary(run_id="a" * 32),
        journal.RunSummary(run_id="b" * 32, started_at="?"),
    ]

    lines = render_runs(runs)

    assert [line[:8] for line in lines] == ["a" * 8, "b" * 8]


def test_a_step_that_passes_on_retry_did_not_fail() -> None:
    events = _failed_attempt(30, 0) + [
        _event("pipeline.step", at="40.000", span="ok", duration_ms=100, retry=1)
    ]
    tree = build_run_tree(RUN, events)
    assert tree.status == "ok"
    assert tree.cause() is None


def test_duration_reads_at_a_glance() -> None:
    assert [duration(v) for v in (None, 240, 1500, 109_000, 3_780_000)] == [
        "",
        "240ms",
        "1.5s",
        "1m 49s",
        "1h 03m",
    ]


def _drain_event(payload: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(payload=json.dumps(payload).encode())


def test_journal_round_trip_and_lookup(tmp_path: Path) -> None:
    (tmp_path / ".phlo").mkdir()
    root = journal.journal_root(tmp_path)
    assert root == tmp_path / ".phlo" / "runs" / "journal"
    assert journal.journal_root(tmp_path / "elsewhere") is None

    drain = journal.RunJournalDrain(root, session="cli123")
    drain.emit_batch([_drain_event(e) for e in _failed_attempt(30, 0)])
    drain.emit_raw([json.dumps(e).encode() for e in _successful_run_other()])
    drain.emit_raw([b"not json\n"])
    drain.close()

    files = list(root.rglob("*.jsonl"))
    assert len(files) == 1 and files[0].name.startswith("cli123-")
    assert len(journal.run_events(root, RUN)) == 4

    runs = journal.list_runs(root)
    assert [(r.run_id[:4], r.status) for r in runs] == [("aaaa", "ok"), ("df48", "failed")]
    assert journal.resolve_run(root, "last").run_id.startswith("aaaa")
    assert journal.resolve_run(root, "last-failed").run_id == RUN
    assert journal.resolve_run(root, "df48").run_id == RUN
    assert journal.resolve_run(root, "zzzz") is None
    assert "dlt_orders" in render_runs(runs)[1]


def test_ids_that_only_correlate_events_are_not_runs(tmp_path: Path) -> None:
    """WAP logical runs and housekeeping ticks never list as runs that never end (1610)."""
    (tmp_path / ".phlo").mkdir()
    root = journal.journal_root(tmp_path)
    drain = journal.RunJournalDrain(root, session="cli")
    drain.emit_raw([json.dumps(e).encode() for e in _successful_run_other()])
    drain.emit_raw(
        [
            json.dumps(_event("metric.summary", at="52.000", run_id="logical-1")).encode(),
            json.dumps(_event("wap.promote", at="53.000", run_id="batch-1")).encode(),
            json.dumps(_event("application.log", at="54.000", run_id="scheduled__x")).encode(),
        ]
    )
    drain.close()

    assert [r.run_id[:4] for r in journal.list_runs(root)] == ["aaaa"]


def _successful_run_other() -> list[dict[str, Any]]:
    other = "aaaa0000-0000-0000-0000-000000000000"
    return [
        _event("pipeline.step", at="50.000", span="s9", duration_ms=10, run_id=other, retry=0),
        _event("pipeline.run", at="51.000", run_id=other, asset=None),
    ]


def test_old_journal_days_are_deleted(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, tzinfo=UTC)
    for days in (0, 3, 20):
        (tmp_path / (now - timedelta(days=days)).strftime("%Y-%m-%d")).mkdir()
    assert journal.prune(tmp_path, keep_days=14, now=now) == ["2026-11-20"]
    assert len(list(tmp_path.iterdir())) == 2


def test_an_unwritable_journal_never_fails_the_run(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    drain = journal.RunJournalDrain(blocker / "journal")
    drain.emit_batch([_drain_event({"event": "x"})])
    drain.flush()
    drain.close()


def test_a_full_disk_costs_only_the_events_written_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drain = journal.RunJournalDrain(tmp_path / "journal")
    drain.emit_batch([_drain_event({"event": "before"})])
    with monkeypatch.context() as full:

        def no_space() -> None:
            raise OSError(28, "No space left on device")

        full.setattr(drain, "_handle", no_space)
        drain.emit_batch([_drain_event({"event": "lost"})])
    drain.emit_batch([_drain_event({"event": "after"})])
    drain.close()
    assert [e["event"] for e in journal.iter_events(tmp_path / "journal")] == ["before", "after"]


@pytest.mark.parametrize("outcome", ["success", "failure"])
def test_a_run_goes_on_until_all_its_assets_are_done(tmp_path: Path, outcome: str) -> None:
    def moment(ago: timedelta) -> str:
        return journal.stamp(datetime.now(UTC) - ago)

    def event(name: str, asset: str, ago: timedelta, outcome: str = "success") -> dict[str, Any]:
        times = {"started_at": moment(ago), "observed_at": moment(ago)}
        made = _event(name, at="00", span=asset, asset=asset, outcome=outcome)
        return {**made, **times, "event_id": f"{name}{asset}"}

    def statuses(events: list[dict[str, Any]]) -> tuple[str, str]:
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        drain = journal.RunJournalDrain(root)
        drain.emit_batch([_drain_event(each) for each in events])
        drain.close()
        (run,) = journal.list_runs(root)
        return run.status, build_run_tree(RUN, events).status

    def one_done(ago: timedelta) -> list[dict[str, Any]]:
        return [
            event("work.started", "orders", ago),
            event("work.started", "users", ago),
            event("pipeline.step", "orders", ago, outcome),
        ]

    over = "failed" if outcome == "failure" else "ok"
    assert statuses(one_done(timedelta(minutes=5))) == ("running", "running")
    both = [*one_done(timedelta(minutes=5)), event("pipeline.step", "users", timedelta(seconds=1))]
    assert statuses(both) == ("running", "running"), "the next asset may be about to start"
    long_ago = timedelta(hours=1)
    both = [*one_done(long_ago), event("pipeline.step", "users", long_ago)]
    assert statuses(both) == (over, over)
    verdict = {**event("pipeline.run", "orders", timedelta(0), outcome), "duration_ms": 5}
    assert statuses([*one_done(timedelta(minutes=5)), verdict]) == (over, over)


def test_journal_settings_come_from_the_process_environment() -> None:
    from phlo.config.telemetry import TelemetryProcessSettings

    off = TelemetryProcessSettings.from_environment({})
    assert (off.run_journal, off.run_journal_days, off.run_session) == (False, 14, None)
    on = TelemetryProcessSettings.from_environment(
        {"PHLO_RUN_JOURNAL": " True ", "PHLO_RUN_JOURNAL_DAYS": "3", "PHLO_RUN_SESSION": "cli1"}
    )
    assert (on.run_journal, on.run_journal_days, on.run_session) == (True, 3, "cli1")
    assert not TelemetryProcessSettings.from_environment({"PHLO_RUN_JOURNAL": "false"}).run_journal


def test_live_view_follows_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".phlo").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    root = journal.journal_root()
    assert root is not None
    view = LiveRunView("clilive")
    view.start()
    other = journal.RunJournalDrain(root, session="other")
    other.emit_raw([json.dumps(e).encode() for e in _successful_run_other()])
    other.close()
    drain = journal.RunJournalDrain(root, session="clilive")
    drain.emit_raw([json.dumps(e).encode() for e in _failed_attempt(30, 0)])
    drain.close()
    trees = view.finish()

    assert [t.run_id for t in trees] == [RUN]
    out = capsys.readouterr().out
    assert "calling the vendor" in out
    assert "extract  failed" in out
    assert "dlt_orders  failed" in out
    assert "auth_dev_mode_active" not in out
    assert "phlo logs --run df48896a" in run_result_lines(trees)[0]


def test_user_error_location_points_into_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = tmp_path / "workflows" / "orders.py"
    module.parent.mkdir()
    module.write_text("def orders():\n    raise ConnectionError('refused')\n")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    namespace: dict[str, Any] = {}
    # reason: the test needs a function whose code object names a file in the project.
    exec(compile(module.read_text(), str(module), "exec"), namespace)  # noqa: S102
    try:
        try:
            namespace["orders"]()
        except ConnectionError as inner:
            raise RuntimeError("ingestion failed") from inner
    except RuntimeError as error:
        where = capture.user_error_location(error)
    assert where == {
        "error_file": "workflows/orders.py",
        "error_line": 2,
        "error_function": "orders",
        "error_type": "ConnectionError",
    }
    assert capture.user_error_location(ValueError("no traceback")) == {}
    assert not capture.is_user_path(str(tmp_path / ".venv" / "lib" / "x.py"), tmp_path)


@pytest.fixture
def request_tokens() -> Any:
    """Context flags set by a test, restored when it ends."""
    tokens: list[tuple[Any, Any]] = []
    yield tokens
    for flag, token in reversed(tokens):
        flag.reset(token)


def test_user_output_is_captured_inside_a_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request_tokens: Any
) -> None:
    import sys

    import phlo
    from phlo import telemetry

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(telemetry, "enabled", lambda: True)
    monkeypatch.setattr(
        telemetry, "emit", lambda name, **kw: sent.append({"event": name, **kw["attributes"]})
    )
    module_file = tmp_path / "workflows" / "orders.py"
    module_file.parent.mkdir()
    module_file.write_text("")
    module = SimpleNamespace(__file__=str(module_file))
    monkeypatch.setitem(sys.modules, "workflows_orders_test", module)
    user_logger = logging.getLogger("workflows_orders_test")
    library_logger = logging.getLogger("some_library_test")
    record = user_logger.makeRecord(
        user_logger.name, logging.INFO, str(module_file), 7, "fetched %s rows", (500,), None
    )
    # Start from a known state: other tests share this process, its loggers
    # and its context.
    monkeypatch.setattr(capture, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(logging.getLogger(), "handlers", [])
    for flag in (capture._CAPTURING, capture._EMITTING):
        token = flag.set(False)
        request_tokens.append((flag, token))
    monkeypatch.setattr(logging.getLogger(), "level", logging.WARNING)
    monkeypatch.setattr(logging.getLogger("phlo.user"), "level", logging.WARNING)
    monkeypatch.setattr(logging.getLogger(), "disabled", False)
    logging.getLogger().manager._clear_cache()

    with capture.capture_user_output():
        assert user_logger.getEffectiveLevel() == logging.INFO
        assert library_logger.getEffectiveLevel() == logging.WARNING
        user_logger.handle(record)
        print("page 3 done")
        phlo.log("checkpoint", page=3)
        threading.Thread(target=lambda: None).start()
    print("after the step")

    assert user_logger.level == logging.NOTSET
    messages = [(e["message"], e.get("origin"), e.get("stream")) for e in sent]
    assert messages == [
        ("fetched 500 rows", "user", None),
        ("page 3 done", "user", "stdout"),
        ("checkpoint  page=3", "user", None),
    ]
    assert sent[0]["file"] == "workflows/orders.py" and sent[0]["line"] == 7


def test_phlo_logs_run_reads_the_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from click.testing import CliRunner

    from phlo.cli.commands.services.logs import logs_cmd

    (tmp_path / ".phlo").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    runner = CliRunner()

    empty = runner.invoke(logs_cmd, ["--runs"])
    assert empty.exit_code == 0 and "No runs recorded yet" in empty.output

    drain = journal.RunJournalDrain(journal.journal_root(), session="t")
    drain.emit_raw([json.dumps(e).encode() for e in _failed_attempt(30, 0)])
    drain.close()

    listed = runner.invoke(logs_cmd, ["--runs"])
    assert "df48896a  failed" in listed.output
    shown = runner.invoke(logs_cmd, ["--run", "last-failed"])
    assert shown.exit_code == 0, shown.output
    assert "run df48896a  failed" in shown.output
    assert "Cause  ConnectionError" in shown.output
    as_json = json.loads(runner.invoke(logs_cmd, ["--run", "df48", "--json"]).output)
    assert as_json["cause"]["stage"] == "extract"
    missing = runner.invoke(logs_cmd, ["--run", "nope"])
    assert missing.exit_code != 0 and "no run matches 'nope'" in missing.output
    assert runner.invoke(logs_cmd, ["--run", "last", "trino"]).exit_code == 2
    assert runner.invoke(logs_cmd, ["--attempt", "2"]).exit_code == 2


def test_phlo_logs_refuses_what_it_would_ignore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from phlo.cli.commands.services.logs import logs_cmd

    root = tmp_path / ".phlo" / "runs" / "journal"
    root.mkdir(parents=True)
    drain = journal.RunJournalDrain(root)
    drain.emit_batch([_drain_event(_event("pipeline.step", at="10.000", span="a"))])
    drain.close()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    def told(*args: str) -> str:
        result = CliRunner().invoke(logs_cmd, args)
        assert result.exit_code != 0 and isinstance(result.exception, SystemExit)
        return result.output

    assert "take no --follow" in told("--run", "last", "--follow")
    assert "take no --follow" in told("--runs", "--since", "1h")
    assert "has 1 attempt" in told("--run", "last", "--attempt", "9")
    assert CliRunner().invoke(logs_cmd, ["--since", "99999999999d", "--json"]).exit_code == 0


def test_a_run_inside_a_project_is_journaled_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo import telemetry

    (tmp_path / ".phlo").mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_RUN_JOURNAL", "true")
    monkeypatch.setenv("PHLO_RUN_SESSION", "clie2e")
    for name in (
        "OBSERVE_HTTP_ENDPOINT",
        "OBSERVE_DRAINS",
        "PHLO_OBSERVE_PRETTY",
        "PHLO_OBSERVE_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    telemetry.reset_for_tests()
    try:
        assert telemetry.requested()
        assert telemetry.work_stamp() == {}
        with (
            telemetry.bind_context(run_id="run-e2e", asset_key="dlt_orders"),
            pytest.raises(ConnectionError),
            telemetry.observe("pipeline.step", category="pipeline"),
            telemetry.stage("extract", plan=["extract", "write"]),
        ):
            stamp = telemetry.work_stamp()
            raise ConnectionError("refused by postgres://me:s3cret@db/x")
        telemetry.flush()
    finally:
        runtime = __import__("observe_core.runtime").runtime
        runtime.shutdown(2.0)
        telemetry.reset_for_tests()

    assert stamp["run_id"] == "run-e2e" and stamp["asset"] == "dlt_orders" and stamp["span_id"]
    root = journal.journal_root(tmp_path)
    assert [p.name[:7] for p in root.rglob("*.jsonl")] == ["clie2e-"]
    tree = build_run_tree("run-e2e", journal.run_events(root, "run-e2e"))
    cause = tree.cause()
    assert cause is not None
    assert (cause.stage, cause.message, cause.not_run) == (
        "extract",
        "refused by postgres://db/x",
        ["write"],
    )
    assert "s3cret" not in next(root.rglob("*.jsonl")).read_text()


def test_no_journal_means_telemetry_stays_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo import telemetry

    (tmp_path / ".phlo").mkdir()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for name in (
        "OBSERVE_HTTP_ENDPOINT",
        "OBSERVE_DRAINS",
        "PHLO_OBSERVE_PRETTY",
        "PHLO_OBSERVE_ENABLED",
        "PHLO_RUN_JOURNAL",
    ):
        monkeypatch.delenv(name, raising=False)
    telemetry.reset_for_tests()
    assert not telemetry.requested()
    monkeypatch.setenv("PHLO_RUN_JOURNAL", "true")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path / "not-a-project"))
    assert not telemetry.requested()


def test_new_journal_directories_take_the_project_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A root service must not lock the host user out of the journal."""
    import os

    changed: list[tuple[str, int, int]] = []
    monkeypatch.setattr(
        os, "chown", lambda path, uid, gid: changed.append((Path(path).name, uid, gid))
    )
    owner = tmp_path.stat()
    drain = journal.RunJournalDrain(tmp_path / "runs" / "journal")
    drain.emit_raw([b"{}"])
    drain.close()

    assert [name for name, _, _ in changed][:2] == ["runs", "journal"]
    assert len(changed) == 3  # plus the day directory
    assert {(uid, gid) for _, uid, gid in changed} == {(owner.st_uid, owner.st_gid)}


def test_an_error_message_that_names_its_type_is_not_doubled() -> None:
    from phlo.runs.tree import Node, _error_text

    node = Node(
        kind="step",
        event="pipeline.step",
        label="broken",
        error={
            "exception_type": "RuntimeError",
            "message": "RuntimeError: worker crashed (not retried: ...)",
        },
    )

    assert _error_text(node) == ("RuntimeError", "worker crashed (not retried: ...)")


def test_a_table_receipt_is_not_an_asset_of_the_run(tmp_path: Path) -> None:
    drain = journal.RunJournalDrain(tmp_path, session="cli123")
    drain.emit_raw(
        [
            json.dumps(e).encode()
            for e in (
                _event("pipeline.step", at="50.000", span="s1", duration_ms=10),
                _event("phlo.observation", at="50.500", span="s1", asset="raw.orders"),
                _event("pipeline.run", at="51.000", asset=None),
            )
        ]
    )
    drain.close()
    [run] = journal.list_runs(tmp_path)
    assert run.assets == ["dlt_orders"]


def test_a_cancelled_run_reads_as_cancelled_not_failed(tmp_path: Path) -> None:
    root = tmp_path / "journal"
    drain = journal.RunJournalDrain(root, session="cli123")
    drain.emit_raw(
        [
            json.dumps(event).encode()
            for event in [
                _event(
                    "pipeline.step", at="10.000", span="s1", outcome="failure", severity="error"
                ),
                _event("pipeline.run", at="12.000", outcome="cancelled", asset=None),
            ]
        ]
    )
    drain.close()

    [run] = journal.list_runs(root)
    tree = build_run_tree(RUN, journal.run_events(root, RUN))

    assert run.status == tree.status == "cancelled"
    assert "cancelled" in render_runs([run])[0]
    assert render_tree(tree)[0].startswith(f"run {journal.short_run_id(RUN)}  cancelled")


def test_a_run_stopped_mid_step_says_where_it_ended() -> None:
    tree = build_run_tree(
        RUN,
        [
            _event(
                "work.started",
                at="10.000",
                span="s1",
                attributes={"kind": "step", "name": "dlt_orders"},
            ),
            _event(
                "work.started",
                at="10.500",
                span="s2",
                parent="s1",
                attributes={"kind": "stage", "name": "extract"},
            ),
            _event("pipeline.run", at="20.000", outcome="cancelled", asset=None),
        ],
    )

    assert render_tree(tree)[-1] == "No step finished; it ended during dlt_orders > extract."


@pytest.mark.parametrize(
    ("error", "stopped"), [(KeyboardInterrupt(), True), (ValueError("bad row"), None)]
)
def test_a_step_someone_stopped_is_told_from_one_that_failed(
    error: BaseException, stopped: bool | None
) -> None:
    from contextlib import suppress

    from phlo.telemetry import _Announced

    noted: dict[str, Any] = {}

    class Scope:
        def __enter__(self) -> Scope:
            return self

        def __exit__(self, *_raised: Any) -> None:
            return None

        def set(self, **attributes: Any) -> None:
            noted.update(attributes)

    with suppress(type(error)), _Announced(Scope(), "step", "orders"):
        raise error

    assert noted.get("stopped") is stopped


def test_the_orchestrators_failure_wrapper_is_not_named_as_the_error() -> None:
    from phlo.runs.tree import Node, _error_text

    node = Node(
        kind="step",
        event="pipeline.step",
        label="daily_revenue",
        error={"exception_type": "Failure", "message": "Database Error in model daily_revenue"},
    )

    assert _error_text(node) == (None, "Database Error in model daily_revenue")


def test_a_step_records_the_temporary_failure_a_library_wrapped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dlt names a new load id in every wrapper, so attempts looked unrelated."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    try:
        try:
            raise ConnectionError("503 from the shop API")
        except ConnectionError as inner:
            raise RuntimeError("Pipeline execution failed with load id 1766397") from inner
    except RuntimeError as error:
        described = capture.describe_error(error)

    assert described["error_type"] == "ConnectionError"
    assert described["error_message"] == "503 from the shop API"


def test_a_step_records_the_projects_own_error_a_library_wrapped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    source = tmp_path / "orders.py"
    source.write_text("def orders():\n    raise RuntimeError('the file has no rows')\n")
    names: dict[str, Any] = {}
    exec(compile(source.read_text(), str(source), "exec"), names)
    try:
        try:
            names["orders"]()
        except RuntimeError as inner:
            raise RuntimeError("Pipeline execution failed with load id 1766397") from inner
    except RuntimeError as error:
        described = capture.describe_error(error)
    assert (described["error_type"], described["error_message"], described["error_line"]) == (
        "RuntimeError",
        "the file has no rows",
        2,
    )


def test_the_projects_own_error_is_found_where_dlt_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class PipelineStepFailed(Exception):
        exception: Exception

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    source = tmp_path / "orders.py"
    source.write_text("def orders():\n    raise ValueError('the file has no rows')\n")
    names: dict[str, Any] = {}
    exec(compile(source.read_text(), str(source), "exec"), names)
    wrapper = PipelineStepFailed("Pipeline execution failed with load id 1766397")
    try:
        names["orders"]()
    except ValueError as inner:
        wrapper.exception = inner
    described = capture.describe_error(wrapper)
    assert (described["error_type"], described["error_message"]) == (
        "ValueError",
        "the file has no rows",
    )


def test_generated_code_is_not_the_projects_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert not capture.is_user_path("<string>", tmp_path)
    assert not capture.is_user_path("<frozen os>", tmp_path)


def test_a_model_built_in_a_group_shows_its_own_build_time() -> None:
    events = [
        _event(
            "pipeline.step", at="20.000", span="st", duration_ms=10, attributes={"work_ms": 1374}
        )
    ]
    (step,) = build_run_tree(RUN, events).steps
    assert step.last.node.duration_ms == 1374


def test_a_cause_of_several_lines_stays_under_its_heading() -> None:
    from phlo.runs.render import render_answer
    from phlo.runs.why import Answer

    answer = Answer(
        subject="daily_revenue",
        status="failed",
        run_id=RUN,
        headline="daily_revenue failed",
        cause=["Database Error in model daily_revenue\nColumn 'orders' cannot be resolved"],
    )

    lines = "\n".join(render_answer(answer)).splitlines()
    first = next(line for line in lines if "Database Error" in line)
    second = lines[lines.index(first) + 1]
    assert second.index("Column") == first.index("Database")


def _step(asset: str, second: int, *, error: str | None = None, **attributes: Any) -> dict:
    return _event(
        "pipeline.step",
        at=f"{second:02d}.000",
        span=f"{asset}-{second}",
        asset=asset,
        outcome="failure" if error else "success",
        attributes=attributes,
        error={"exception_type": "ValueError", "message": error} if error else None,
    )


def test_a_check_with_a_step_of_its_own_is_not_another_try() -> None:
    result = _event(
        "quality.check",
        at="02.100",
        parent="orders-2",
        asset="orders",
        attributes={"check_name": "sane", "passed": False},
        outcome="failure",
    )
    tree = build_run_tree(
        RUN, [_step("orders", 1), _step("orders", 2, check="sane", error="not sane"), result]
    )
    [step] = tree.steps
    assert len(step.attempts) == 1 and step.failed
    cause = tree.cause()
    assert cause is not None and (cause.stage, cause.message) == ("check sane", "not sane")
    lines = render_tree(tree)
    assert "orders  failed" in lines
    assert "└─ check  sane failed" in lines


def test_every_failed_step_says_why() -> None:
    tree = build_run_tree(
        RUN, [_step("orders", 1, error="no orders"), _step("refunds", 2, error="no refunds")]
    )
    text = "\n".join(render_tree(tree))
    assert "Cause  ValueError: no orders" in text
    assert "error ValueError: no refunds" in text
    assert text.count("no orders") == 1
    cause = tree.cause("refunds")
    assert cause is not None and cause.message == "no refunds"


def _group_step(second: int, *, error: str | None = None, **about: Any) -> dict:
    """A provider's one step for several assets, as the DBOS and Airflow adapters record it."""
    from phlo.orchestrators.results import group_step_attributes

    attributes = group_step_attributes(["orders", "refunds", "later"], **about)
    event = _step("", second, error=error, **attributes)
    event["correlation"]["asset_key"] = None
    return event


def test_why_answers_for_one_asset_of_a_group(tmp_path: Path) -> None:
    from phlo.runs.why import explain, find_subject

    (tmp_path / ".phlo").mkdir()
    root = journal.journal_root(tmp_path)
    assert root is not None
    event = _group_step(
        1, error="the tool ended with 1", built=["orders"], failed={"refunds": "no refunds"}
    )
    drain = journal.RunJournalDrain(root, session="cli123")
    drain.emit_raw([json.dumps(event).encode()])
    drain.close()

    def why(asset: str) -> Any:
        found = find_subject(root, asset)
        assert found is not None
        return explain(root, *found)

    assert why("orders").status == "ok"
    refunds = why("refunds")
    assert refunds.status == "failed" and refunds.cause == ["no refunds"]
    assert why("later").status == "not_run"


def test_a_groups_failure_names_an_asset_only_when_it_is_known_which() -> None:
    [known] = build_run_tree(
        RUN, [_group_step(1, error="broke", built=["orders"], failed={"refunds": "no"})]
    ).steps
    assert known.key == "later, orders, refunds" and known.failed_asset == "refunds"
    whole = build_run_tree(RUN, [_group_step(1, error="broke")])
    assert whole.steps[0].failed_asset is None
    cause = whole.only({"orders"}).cause("orders")
    assert cause is not None and cause.message == "broke"


def test_a_check_of_a_grouped_asset_fails_only_that_asset() -> None:
    group = _group_step(1, built=["orders", "refunds", "later"])
    check = _step("refunds", 2, check="sane", error="not sane")
    tree = build_run_tree(RUN, [group, check])
    assert tree.steps[0].failed_asset == "refunds"
    assert tree.only({"refunds"}).failed and not tree.only({"orders"}).failed


def test_steps_side_by_side_keep_their_own_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextvars
    import sys

    from phlo import telemetry

    sent: list[tuple[str, str]] = []
    who: contextvars.ContextVar[str] = contextvars.ContextVar("who", default="nobody")
    monkeypatch.setattr(telemetry, "enabled", lambda: True)
    monkeypatch.setattr(
        telemetry, "emit", lambda _name, **kw: sent.append((who.get(), kw["attributes"]["message"]))
    )
    stdout, level = sys.stdout, logging.getLogger().level
    both = threading.Barrier(2, timeout=10)

    def step(name: str) -> None:
        who.set(name)
        with capture.capture_user_output():
            both.wait()
            sys.stdout.write(f"{name} begins ")
            both.wait()
            sys.stdout.write("and ends\n")
            both.wait()

    threads = [
        threading.Thread(target=contextvars.Context().run, args=(step, name)) for name in "ab"
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(sent) == [("a", "a begins and ends"), ("b", "b begins and ends")]
    assert sys.stdout is stdout and logging.getLogger().level == level


def test_the_list_of_runs_is_json_with_each_runs_code_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from phlo.cli.commands.services.logs import logs_cmd

    runs = [
        journal.RunSummary("a", finished=True, version=CodeVersion("abc", "v1", modified=True)),
        journal.RunSummary("b"),
    ]
    monkeypatch.setattr(journal, "journal_root", lambda: tmp_path)
    monkeypatch.setattr(journal, "list_runs", lambda *_args, **_options: runs)
    listed = json.loads(CliRunner().invoke(logs_cmd, ["--runs", "--json"]).output)
    assert [(run["status"], run["code_version"], run["code_version_name"]) for run in listed] == [
        ("ok", "abc-modified", "v1"),
        ("running", None, None),
    ]
