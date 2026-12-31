"""A run whose process was killed is not shown as running where the orchestrator knows."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from click.testing import CliRunner

from phlo.cli.main import cli
from phlo.runs import journal, now
from phlo.runs.render import render_view

RUN = "b61e5e60aa"
CARRY_ON = "phlo run --resume"


class _Orchestrator:
    asked = 0

    def interrupted_runs(self):
        self.asked += 1
        return {RUN: CARRY_ON}


@pytest.fixture
def orchestrator(tmp_path, monkeypatch):
    """A project whose only run built one table of two, a moment ago."""
    adapter = _Orchestrator()
    monkeypatch.setattr("phlo.orchestrators.selection.get_active_orchestrator", lambda: adapter)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    root = journal.journal_root(tmp_path)
    assert root is not None
    _write(root, _step("customers"), _started("orders"))
    return adapter


def _write(root, *events) -> None:
    drain = journal.RunJournalDrain(root, session="t")
    drain.emit_raw([json.dumps(event).encode() for event in events])
    drain.close()


def _event(name: str, asset: str, **more) -> dict:
    at = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    return {
        "event_id": f"{name}-{asset}",
        "event": name,
        "outcome": "success",
        "started_at": at,
        "observed_at": at,
        "duration_ms": 10,
        "attributes": {},
        "correlation": {"run_id": RUN, "span_id": asset, "asset_key": asset},
        **more,
    }


def _step(asset: str) -> dict:
    return _event("pipeline.step", asset)


def _started(asset: str) -> dict:
    return _event("work.started", asset, attributes={"kind": "step", "name": asset})


def _phlo(*arguments: str) -> str:
    result = CliRunner().invoke(cli, list(arguments))
    assert result.exit_code == 0, result.output
    return result.output


def test_every_view_of_the_run_says_so_and_how_to_go_on(orchestrator):
    assert "interrupted" in _phlo("logs", "--runs")
    one = _phlo("logs", "--run", RUN)
    assert "interrupted" in one and f"Carry on with it: {CARRY_ON}" in one
    assert json.loads(_phlo("logs", "--run", RUN, "--json"))["data"]["status"] == "interrupted"

    why = _phlo("why", "orders")
    assert "orders was interrupted" in why and CARRY_ON in why
    assert "customers succeeded" in _phlo("why", "customers")

    root = journal.journal_root()
    view = now.build_view(root)
    assert view.now == []
    [said] = [line for line in render_view(view) if "interrupted" in line]
    assert CARRY_ON in "\n".join(render_view(view)) and "customers" in said


def test_a_run_that_ended_is_not_asked_about(orchestrator, tmp_path):
    _write(journal.journal_root(tmp_path), _event("pipeline.run", "orders"))
    assert "interrupted" not in _phlo("logs", "--runs")
    assert orchestrator.asked == 0


def test_an_orchestrator_that_does_not_answer_changes_nothing(orchestrator, monkeypatch):
    def broken():
        raise ConnectionError("the run database is away")

    monkeypatch.setattr(orchestrator, "interrupted_runs", broken)
    assert "running" in _phlo("logs", "--runs")
