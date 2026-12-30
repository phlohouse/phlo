"""Follow a command's runs while it works, then say how they ended.

A command that starts runs (``phlo run``) names itself with a session
id; the processes doing the work write their events to journal files carrying
that name. This view tails those files: each finished stage, warning and line
of the project's own output is printed as it lands, and at the end the events
are folded into run trees for the summary.
"""

from __future__ import annotations

import sys
import threading
from typing import TYPE_CHECKING, Any

import click

from phlo.runs import journal, services
from phlo.runs.journal import short_run_id
from phlo.runs.render import Style, clock, duration, plain, render_tree
from phlo.runs.tree import (
    LOG_EVENT,
    STAGE_EVENT,
    STARTED_EVENT,
    STEP_EVENT,
    RunTree,
    build_run_tree,
    event_node,
    retry_number,
    step_key,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import timedelta
    from pathlib import Path

_LIVE_EVENTS = {STEP_EVENT, STAGE_EVENT, LOG_EVENT, "iceberg.commit", "table.commit", "trino.query"}


def _style() -> Style:
    return click.style if sys.stdout.isatty() else plain


def _live_line(event: dict[str, Any], style: Style) -> str | None:
    """One line for an event worth showing while the run is still going."""
    name = event.get("event")
    if name not in _LIVE_EVENTS:
        return None
    node = event_node(event)
    when = style(clock(str(event.get("observed_at") or node.at)) or "        ", dim=True)
    took = duration(node.duration_ms)
    if name == LOG_EVENT:
        level = node.label
        user = node.attributes.get("origin") == "user"
        if not user and level not in {"warn", "warning", "error", "critical"}:
            return None
        if node.attributes.get("kept"):
            # Debug detail written after a failure is read with the run, not live.
            return None
        if node.attributes.get("standing") or not journal.event_run_id(event):
            # Setup notices and lines from outside any run are not this run's story.
            return None
        colour = {"error": "red", "critical": "red", "warn": "yellow", "warning": "yellow"}.get(
            level
        )
        tag = "print" if node.attributes.get("stream") else level.replace("warning", "warn")
        return f"{when}    {style(f'{tag:<5} {node.summary}', fg=colour)}"
    verdict = style("failed", fg="red", bold=True) if node.failed else style("ok", fg="green")
    if name == STEP_EVENT:
        retry = retry_number(event)
        attempt = f" (attempt {retry + 1})" if retry else ""
        return f"{when}  {style(step_key(event), bold=True)}{attempt}  {verdict}  {took}"
    label = node.label if not node.summary else f"{node.label}  {node.summary}"
    return f"{when}    {label}  {verdict}  {took}"


class LiveRunView:
    """Print a session's events as they happen and keep them for the summary."""

    def __init__(self, session: str, *, quiet: bool = False) -> None:
        self._session = session
        self._quiet = quiet
        self._root = journal.journal_root()
        self._events: list[dict[str, Any]] = []
        self._thread: threading.Thread | None = None
        self._done = threading.Event()

    def start(self) -> None:
        """Begin following, until :meth:`finish` is called."""
        if self._root is None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        style = _style()
        assert self._root is not None
        try:
            for event in journal.follow(self._root, session=self._session, stop=self._done.is_set):
                self._events.append(event)
                if self._quiet:
                    continue
                line = _live_line(event, style)
                if line is not None:
                    click.echo(line)
        except Exception:  # noqa: BLE001  # reason: the view must never fail the command it watches
            return

    def finish(self) -> list[RunTree]:
        """Stop following and return the trees of the runs that were seen."""
        self._done.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        by_run: dict[str, list[dict[str, Any]]] = {}
        for event in list(self._events):
            run_id = journal.event_run_id(event)
            if run_id:
                by_run.setdefault(run_id, []).append(event)
        return [build_run_tree(run_id, events) for run_id, events in by_run.items()]


def with_service_activity(trees: list[RunTree]) -> list[RunTree]:
    """The same runs, read again with what the services did while they ran."""
    root = journal.journal_root()
    if root is None:
        return trees
    return [
        build_run_tree(tree.run_id, services.run_events(root, tree.run_id, finished=True))
        for tree in trees
    ]


def run_result_lines(trees: list[RunTree]) -> list[str]:
    """One line per finished run: how it went and how to open it."""
    lines = []
    for tree in trees:
        took = duration(tree.duration_ms)
        lines.append(
            f"\nrun {short_run_id(tree.run_id)}  {tree.status}{'  in ' + took if took else ''}"
            f"   (phlo logs --run {short_run_id(tree.run_id)})"
        )
    return lines


def run_failure_lines(tree: RunTree) -> list[str]:
    """The failed run in full, ending on why it failed."""
    return render_tree(tree, style=_style())


def follow_everything(
    root: Path,
    *,
    window: timedelta,
    shown: set[tuple[str, str, str]],
    stop: Callable[[], bool] = lambda: False,
    refresh_seconds: float = 15.0,
    style: Style | None = None,
) -> None:
    """Print what every run does as it happens, and each new unusual thing once.

    ``shown`` holds the unusual things already printed, so the view printed
    before following is not repeated.
    """
    from phlo.runs import now as now_view
    from phlo.runs.render import unusual_lines

    style = style or _style()
    for event in journal.follow(
        root, session=None, stop=stop, from_now=True, beat_seconds=refresh_seconds
    ):
        if not event:
            fresh = [
                item
                for item in now_view.build_view(root, window=window).unusual
                if item.key not in shown
            ]
            shown.update(item.key for item in fresh)
            for line in unusual_lines(list(reversed(fresh)), style):
                click.echo(line)
            continue
        if event.get("event") == STARTED_EVENT:
            attributes = event.get("attributes") or {}
            if attributes.get("kind") == "step":
                when = style(clock(str(event.get("observed_at") or "")) or "        ", dim=True)
                run = style(f"run {short_run_id(str(journal.event_run_id(event) or ''))}", dim=True)
                click.echo(
                    f"{when}  {style('▶', fg='cyan')} {style(step_key(event), bold=True)}  {run}"
                )
            continue
        line = _live_line(event, style)
        if line is not None:
            click.echo(line)
