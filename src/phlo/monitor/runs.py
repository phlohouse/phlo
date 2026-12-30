"""Runs, read from the project's run journal.

Every run phlo starts writes its events to ``.phlo/runs/journal``, whichever
orchestrator runs it, so this needs no service. The list is the journal's
run summaries; a run opened in the monitor is the same tree
``phlo logs --run`` prints, and ``why`` is ``phlo why``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import click

from phlo.runs import journal
from phlo.runs.interrupted import note_interrupted
from phlo.runs.now import Running, Unusual, build_view
from phlo.runs.render import render_answer, render_tree
from phlo.runs.tree import build_run_tree

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.runs.journal import RunSummary

WINDOW = timedelta(days=1)
VIEW_WINDOW = timedelta(hours=1)


@dataclass
class RunsSnapshot:
    """The runs of the last day, newest first, and what is unusual now."""

    runs: list[RunSummary]
    now: dict[str, Running] = field(default_factory=dict)
    unusual: list[Unusual] = field(default_factory=list)
    available: bool = True
    note: str = ""

    @property
    def running(self) -> list[RunSummary]:
        """Runs that have not given a verdict."""
        return [run for run in self.runs if run.status == "running"]

    @property
    def failed(self) -> list[RunSummary]:
        """Runs that failed."""
        return [run for run in self.runs if run.status == "failed"]


class RunsSource:
    """Reads the journal of one project."""

    def __init__(self, root: Path | None) -> None:
        self.root = root

    def sample(self, now: datetime | None = None, *, with_view: bool = True) -> RunsSnapshot:
        """The runs of the last day."""
        if self.root is None:
            return RunsSnapshot(runs=[], available=False, note="This is not a phlo project.")
        now = now or datetime.now(UTC)
        runs = journal.list_runs(self.root, since=now - WINDOW)
        note_interrupted(runs)
        snapshot = RunsSnapshot(runs=runs)
        if with_view:
            # What runs are doing and what is unusual, as `phlo logs` says it.
            view = build_view(self.root, window=VIEW_WINDOW, now=now)
            snapshot.now = {run.run_id: run for run in view.now}
            snapshot.unusual = view.unusual
            snapshot.note = view.note
        return snapshot

    def tree_lines(self, run_id: str, *, verbose: bool = False) -> list[str]:
        """The run as ``phlo logs --run`` prints it, with terminal colour codes."""
        if self.root is None:
            return []
        from phlo.runs import services as run_services

        tree = build_run_tree(run_id, run_services.run_events(self.root, run_id))
        note_interrupted([tree])
        return render_tree(tree, style=click.style, verbose=verbose)

    def reason(self, run_id: str) -> str:
        """Why a failed run failed, in one line: its first cause, as ``phlo why`` finds it."""
        if self.root is None:
            return ""
        from phlo.runs.why import explain

        summary = journal.resolve_run(self.root, run_id)
        if summary is None:
            return ""
        answer = explain(self.root, summary, None)
        text = answer.cause[0] if answer.cause else answer.headline
        # A cause can be a multi-line message; the screen shows one line.
        return " ".join(str(text).split())

    def why_lines(self, run_id: str) -> list[str]:
        """Why the run failed, as ``phlo why`` prints it."""
        if self.root is None:
            return []
        from phlo.runs.why import explain

        summary = journal.resolve_run(self.root, run_id)
        if summary is None:
            return [f"No run {run_id} in the journal."]
        return render_answer(explain(self.root, summary, None), style=click.style)
