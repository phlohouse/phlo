"""Tests for debug detail that is held while a step runs and kept only if it fails."""

from __future__ import annotations

import logging
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo import telemetry
from phlo.config.telemetry import TelemetryProcessSettings
from phlo.runs import capture, journal
from phlo.runs.live import _live_line
from phlo.runs.render import kept_detail, plain, render_tree
from phlo.runs.tree import build_run_tree

if TYPE_CHECKING:
    from pathlib import Path

RUN = "run-one"
ASSET = "dlt_events"


class _Collect(logging.Handler):
    """A handler with no level of its own that keeps what reaches it."""

    def __init__(self, seen: list[logging.LogRecord]) -> None:
        super().__init__()
        self._seen = seen

    def emit(self, record: logging.LogRecord) -> None:
        self._seen.append(record)


@pytest.fixture
def step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A process set up as a step is: a journal, a run in flight, WARNING logging."""
    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="t")
    module_file = tmp_path / "domains" / "orders.py"
    module_file.parent.mkdir()
    module_file.write_text("")
    monkeypatch.setitem(
        sys.modules, "pipelines_held_test", SimpleNamespace(__file__=str(module_file))
    )
    correlation = {"run_id": RUN, "asset_key": ASSET, "span_id": "stage-span"}
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_RUN_KEEP_DEBUG", raising=False)
    monkeypatch.setattr(telemetry, "enabled", lambda: True)
    monkeypatch.setattr(telemetry, "emit", lambda name, **kw: None)
    monkeypatch.setattr(telemetry, "_journal_drain", drain)
    monkeypatch.setattr(
        telemetry, "_import_optional", lambda module, attr=None: lambda: dict(correlation)
    )
    monkeypatch.setattr(capture, "_project_root", lambda: tmp_path)
    root_logger = logging.getLogger()
    seen: list[logging.LogRecord] = []
    console = _Collect(seen)
    monkeypatch.setattr(root_logger, "handlers", [console])
    monkeypatch.setattr(root_logger, "level", logging.WARNING)
    monkeypatch.setattr(root_logger, "disabled", False)
    for name in ("phlo", "phlo.held_test", "phlo_dlt", "pipelines_held_test", "botocore_held"):
        monkeypatch.setattr(logging.getLogger(name), "level", logging.NOTSET)
        monkeypatch.setattr(logging.getLogger(name), "disabled", False)
    tokens = [(flag, flag.set(False)) for flag in (capture._CAPTURING, capture._EMITTING)]
    root_logger.manager._clear_cache()
    yield SimpleNamespace(
        root=root,
        drain=drain,
        console=seen,
        user=logging.getLogger("pipelines_held_test"),
        user_file=str(module_file),
        correlation=correlation,
    )
    for flag, token in reversed(tokens):
        flag.reset(token)
    drain.close()
    root_logger.manager._clear_cache()


def _user_record(step: Any, level: int, message: str) -> logging.LogRecord:
    return step.user.makeRecord(step.user.name, level, step.user_file, 12, message, (), None)


def _kept(step: Any) -> list[dict[str, Any]]:
    step.drain.flush()
    return list(journal.iter_events(step.root))


def _work(step: Any) -> None:
    logging.getLogger("phlo.held_test").debug("resolved %s partitions", 3)
    logging.getLogger("phlo_dlt").info("pipeline state loaded")
    logging.getLogger("botocore_held").debug("a library's own chatter")
    step.user.handle(_user_record(step, logging.DEBUG, "page 2 of 13 took 4.2s"))
    step.user.handle(_user_record(step, logging.INFO, "fetched 500 rows"))
    logging.getLogger("phlo.held_test").warning("vendor answered slowly")


def test_a_step_that_succeeds_keeps_no_debug_detail(step: Any) -> None:
    with capture.capture_user_output():
        assert logging.getLogger("phlo.held_test").isEnabledFor(logging.DEBUG)
        _work(step)
    assert _kept(step) == []
    # Nothing more reached the console than before, and the levels are back.
    assert [record.getMessage() for record in step.console] == ["vendor answered slowly"]
    assert logging.getLogger("phlo").level == logging.NOTSET
    assert step.user.level == logging.NOTSET
    assert step.console == [record for record in step.console if record.levelno >= 30]
    assert logging.getLogger().handlers[0].level == logging.NOTSET
    assert not logging.getLogger("phlo.held_test").isEnabledFor(logging.DEBUG)


def test_a_step_that_fails_keeps_its_debug_detail(step: Any) -> None:
    with pytest.raises(ValueError, match="boom"), capture.capture_user_output():
        _work(step)
        raise ValueError("boom")
    kept = _kept(step)
    said = [(e["attributes"]["message"], e["severity"]) for e in kept]
    assert said == [
        ("resolved 3 partitions", "debug"),
        ("pipeline state loaded", "info"),
        ("page 2 of 13 took 4.2s", "debug"),
    ]
    assert all(e["event"] == "application.log" for e in kept)
    assert all(e["attributes"]["kept"] == "on_failure" for e in kept)
    assert all(e["correlation"] == step.correlation for e in kept)
    assert kept[0]["attributes"]["logger"] == "phlo.held_test"
    assert "origin" not in kept[0]["attributes"]
    assert kept[2]["attributes"]["origin"] == "user"
    assert kept[2]["attributes"]["file"] == "domains/orders.py"
    # Still nothing extra on the console.
    assert [record.getMessage() for record in step.console] == ["vendor answered slowly"]


def test_the_projects_own_lines_still_reach_the_run(
    step: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple[str, Any]] = []
    monkeypatch.setattr(
        telemetry, "emit", lambda name, **kw: sent.append((name, kw.get("attributes")))
    )
    with capture.capture_user_output():
        _work(step)
    assert [attributes["message"] for _name, attributes in sent] == ["fetched 500 rows"]


def test_only_the_newest_lines_are_held(step: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(capture, "HELD_LINES", 3)
    with pytest.raises(ValueError, match="boom"), capture.capture_user_output():
        for number in range(10):
            logging.getLogger("phlo.held_test").debug("line %s", number)
        raise ValueError("boom")
    kept = _kept(step)
    assert [e["attributes"]["message"] for e in kept] == ["line 7", "line 8", "line 9"]
    assert kept[0]["attributes"]["earlier_lines_dropped"] == 7


def test_a_structured_line_is_kept_as_its_message_and_fields(step: Any) -> None:
    with pytest.raises(ValueError, match="boom"), capture.capture_user_output():
        logging.getLogger("phlo.held_test").debug(
            {
                "event": "catalog_resolved",
                "base_url": "http://nessie:19120",
                "explicit": False,
                "logger": "phlo.held_test",
                "level": "debug",
                "timestamp": "2026-12-10T14:00:00Z",
            }
        )
        raise ValueError("boom")
    (kept,) = _kept(step)
    assert kept["attributes"]["message"] == (
        "catalog_resolved  base_url=http://nessie:19120 explicit=False"
    )


def test_secrets_in_held_lines_are_hidden(step: Any) -> None:
    with pytest.raises(ValueError, match="boom"), capture.capture_user_output():
        logging.getLogger("phlo.held_test").debug("connecting with password=hunter2secret")
        raise ValueError("boom")
    (kept,) = _kept(step)
    assert "hunter2secret" not in kept["attributes"]["message"]


def test_holding_can_be_turned_off(step: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_RUN_KEEP_DEBUG", "false")
    assert not telemetry.keeps_debug_on_failure()
    with pytest.raises(ValueError, match="boom"), capture.capture_user_output():
        assert not logging.getLogger("phlo.held_test").isEnabledFor(logging.DEBUG)
        _work(step)
        raise ValueError("boom")
    assert _kept(step) == []


def test_nothing_is_held_without_a_journal(step: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "_journal_drain", None)
    assert not telemetry.keeps_debug_on_failure()
    with capture.capture_user_output():
        assert not logging.getLogger("phlo.held_test").isEnabledFor(logging.DEBUG)


def test_an_explicit_debug_line_is_part_of_the_run_either_way(
    step: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import phlo

    sent: list[str] = []
    monkeypatch.setattr(
        telemetry, "emit", lambda name, **kw: sent.append(kw["attributes"]["message"])
    )
    with capture.capture_user_output():
        phlo.log("cursor at 42", level="debug")
    assert sent == ["cursor at 42"]
    assert _kept(step) == []


def test_the_setting_reads_the_environment() -> None:
    assert TelemetryProcessSettings.from_environment({}).run_keep_debug is True
    off = TelemetryProcessSettings.from_environment({"PHLO_RUN_KEEP_DEBUG": " Off "})
    assert off.run_keep_debug is False
    assert TelemetryProcessSettings.from_environment({"PHLO_RUN_KEEP_DEBUG": "1"}).run_keep_debug


def _event(name: str, second: int, **more: Any) -> dict[str, Any]:
    return {
        "event_id": f"{name}-{second}-{more.get('span')}",
        "event": name,
        "outcome": more.get("outcome", "success"),
        "severity": more.get("severity", "info"),
        "started_at": f"2026-12-10T14:00:{second:02d}.000Z",
        "observed_at": f"2026-12-10T14:00:{second:02d}.000Z",
        "duration_ms": more.get("duration_ms"),
        "attributes": more.get("attributes", {}),
        "error": more.get("error"),
        "correlation": {
            "run_id": RUN,
            "span_id": more.get("span"),
            "parent_span_id": more.get("parent"),
            "asset_key": ASSET,
        },
    }


def _failed_run_with_detail() -> list[dict[str, Any]]:
    error = {"message": "boom", "exception_type": "ValueError"}
    kept = {"level": "DEBUG", "kept": "on_failure", "logger": "phlo.dlt"}
    return [
        _event("pipeline.step", 1, span="s", duration_ms=5000, outcome="failure", error=error),
        _event(
            "pipeline.stage",
            1,
            span="x",
            parent="s",
            duration_ms=4000,
            outcome="failure",
            error=error,
            attributes={"stage": "extract"},
        ),
        _event(
            "application.log",
            2,
            span="x",
            severity="debug",
            attributes={**kept, "message": "resolved 3 partitions"},
        ),
        _event(
            "application.log",
            3,
            span="x",
            severity="debug",
            attributes={
                **kept,
                "message": "page 2 of 13 took 4.2s",
                "origin": "user",
            },
        ),
    ]


def test_a_failed_run_says_its_detail_was_kept_and_shows_it_when_asked() -> None:
    tree = build_run_tree(RUN, _failed_run_with_detail())
    assert kept_detail(tree) == 2
    brief = "\n".join(render_tree(tree, style=plain))
    assert "resolved 3 partitions" not in brief
    assert "page 2 of 13" not in brief
    assert brief.endswith(
        "2 lines of debug detail were kept because the run failed: phlo logs --run run-one --verbose"
    )
    for options in ({"verbose": True}, {"level": "debug"}):
        full = "\n".join(render_tree(tree, style=plain, **options))
        assert "resolved 3 partitions" in full
        assert "page 2 of 13 took 4.2s" in full
        assert "were kept because" not in full
    # In the tree the lines sit under the stage they were written in.
    stage = tree.steps[0].last.node.children[0]
    assert [child.summary for child in stage.children] == [
        "resolved 3 partitions",
        "page 2 of 13 took 4.2s",
    ]


def test_kept_detail_is_not_printed_while_a_command_follows_its_run() -> None:
    kept = _failed_run_with_detail()[3]
    assert _live_line(kept, plain) is None
    ordinary = {**kept, "attributes": {"message": "fetched", "level": "INFO", "origin": "user"}}
    assert _live_line(ordinary, plain) is not None
