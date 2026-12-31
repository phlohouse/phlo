"""Follow a command's runs while it works, then say how they ended.

A command that starts runs (``phlo run``) names itself with a session
id; the processes doing the work write their events to journal files carrying
that name. This view tails those files: each asset is a step of the command,
what the project's own code prints is a detail, and at the end the events are
folded into runs for the result.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.runs import journal
from phlo.runs.index import RunRecord, record_of
from phlo.runs.journal import short_run_id
from phlo.runs.render import Style, clock, duration, plain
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

_LIVE_EVENTS = {STEP_EVENT, STAGE_EVENT, LOG_EVENT, "iceberg.commit", "table.commit", "trino.query"}


def _style() -> Style:
    return click.style if show.at_a_terminal() else plain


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


# What phlo calls something for a program that reads its log, and no sentence.
_EVENT_NAME = re.compile(r"[a-z0-9]+(_[a-z0-9]+)+( |$)")


class LiveRunView:
    """Show a session's runs as the steps of the command at work, and keep them for the result."""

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
        assert self._root is not None
        try:
            for event in journal.follow(self._root, session=self._session, stop=self._done.is_set):
                self._events.append(event)
                if not self._quiet:
                    self._show(event)
        except Exception:  # reason: the view must never fail the command it watches
            return

    def _show(self, event: dict[str, Any]) -> None:
        name = event.get("event")
        if name == STEP_EVENT or (
            name == STARTED_EVENT and (event.get("attributes") or {}).get("kind") == "step"
        ):
            self._show_step(event, ended=name == STEP_EVENT)
        elif (said := _live_line(event, plain)) is None:
            return
        elif (
            name == LOG_EVENT
            and event_node(event).label in {"warn", "warning"}
            and not _EVENT_NAME.match(event_node(event).summary)
        ):
            show.warning(event_node(event).summary)
        else:
            show.detail(said)

    def _show_step(self, event: dict[str, Any], *, ended: bool) -> None:
        correlation = event.get("correlation") or {}
        # Several days of a table are several steps of the command.
        day = correlation.get("partition_key")
        name = f"{step_key(event)} {day}" if day else step_key(event)
        if not ended:
            retry = retry_number(event)
            show.item(name, "starting", title=name, why=f"attempt {retry + 1}" if retry else "")
        else:
            show.item(name, "failed" if event_node(event).failed else "ready", title=name)
            if (said := _live_line(event, plain)) is not None:
                show.detail(said)

    def finish(self) -> list[RunTree]:
        """Stop following and return the trees of the runs that were seen."""
        self._done.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        return [build_run_tree(run_id, events) for run_id, events in self._by_run().items()]

    def records(self) -> list[RunRecord]:
        """The runs that were seen, with what they wrote and checked."""
        now = datetime.now(UTC)
        return [record_of(run_id, events, now) for run_id, events in self._by_run().items()]

    def _by_run(self) -> dict[str, list[dict[str, Any]]]:
        by_run: dict[str, list[dict[str, Any]]] = {}
        for event in list(self._events):
            run_id = journal.event_run_id(event)
            if run_id:
                by_run.setdefault(run_id, []).append(event)
        return by_run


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
                show.raw(line)
            continue
        if event.get("event") == STARTED_EVENT:
            attributes = event.get("attributes") or {}
            if attributes.get("kind") == "step":
                when = style(clock(str(event.get("observed_at") or "")) or "        ", dim=True)
                run = style(f"run {short_run_id(str(journal.event_run_id(event) or ''))}", dim=True)
                show.raw(
                    f"{when}  {style('▶', fg='cyan')} {style(step_key(event), bold=True)}  {run}"
                )
            continue
        line = _live_line(event, style)
        if line is not None:
            show.raw(line)
