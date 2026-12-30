"""A run, or a stretch of time, as plain log lines.

The run tree nests what happened. Sometimes the plain list is what is wanted:
every line in the order it was written, with the step and the stage it came
from, so it can be searched and read around the one that went wrong. These
are the same events as in the tree, one line each, for every orchestrator.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from phlo.runs import journal, normal
from phlo.runs.render import duration
from phlo.runs.services import SERVICE_EVENTS, describe

if TYPE_CHECKING:
    from collections.abc import Mapping

    from phlo.runs.tree import Node, RunTree

Level = Literal["debug", "info", "warning", "error"]

_LEVELS: Mapping[str, Level] = {
    "debug": "debug",
    "info": "info",
    "notice": "info",
    "warn": "warning",
    "warning": "warning",
    "error": "error",
    "critical": "error",
    "fatal": "error",
}


@dataclass(frozen=True, slots=True)
class Line:
    """One line of a run's log."""

    at: str
    level: Level
    source: str
    text: str
    stage: str | None = None
    # The rest of a message that has more than one line.
    detail: str | None = None

    def matches(self, needle: str) -> bool:
        """Whether the line contains ``needle``, which must be lower case."""
        return (
            needle in self.text.lower()
            or needle in self.source.lower()
            or (self.stage is not None and needle in self.stage.lower())
            or (self.detail is not None and needle in self.detail.lower())
        )


_EVENT_NAME = re.compile(r"[a-z0-9]+(_[a-z0-9]+)+")


def _kept_for_debugging(attributes: Mapping[str, Any]) -> bool:
    """Whether a line is in the journal only because its run failed."""
    return attributes.get("kept") == "on_failure"


def _level(node: Node) -> Level:
    if _kept_for_debugging(node.attributes):
        return "debug"
    if node.kind == "log":
        return _LEVELS.get(node.label, "info")
    if node.failed:
        return "error"
    if node.kind == "check" and node.attributes.get("passed"):
        # Its severity says how bad it would be if it failed.
        return "info"
    return _LEVELS.get(node.severity, "info")


def _split(text: str) -> tuple[str, str | None]:
    """The first line with something on it, and the whole text when there is more."""
    lines = text.strip().splitlines()
    first = next((line.strip() for line in lines if line.strip()), "")
    return first, text.strip() if len(lines) > 1 else None


def _error(node: Node) -> str:
    error = node.error or {}
    message = str(node.attributes.get("error_message") or error.get("message") or "")
    kind = str(node.attributes.get("error_type") or error.get("exception_type") or "")
    if kind and message and not message.startswith(kind):
        return f"{kind}: {message}"
    return message or kind


def _ended(node: Node) -> str:
    """When the work a node reports on was over; a log line's own time otherwise."""
    start = normal.parse_time(node.at)
    if start is None or not node.duration_ms:
        return node.at
    return journal.stamp(
        datetime.fromtimestamp(start.timestamp() + node.duration_ms / 1000, tz=start.tzinfo)
    )


def _worded(text: str, attributes: Mapping[str, Any]) -> str:
    """phlo's own packages log names of events; read as a line, those are words."""
    if _EVENT_NAME.fullmatch(text) and str(attributes.get("logger") or "").startswith("phlo"):
        return text.replace("_", " ")
    return text


def _said(node: Node) -> tuple[str, str | None]:
    if node.kind == "log":
        first, detail = _split(node.summary)
        return _worded(first, node.attributes), detail
    if node.kind == "check":
        return f"check {node.summary}", None
    took = f" after {duration(node.duration_ms)}" if node.duration_ms else ""
    name = node.label if node.kind in {"stage", "step"} else ""
    if node.failed:
        first, detail = _split(_error(node))
        head = f"{name or node.label} failed{took}"
        return (f"{head}: {first}" if first else head), detail
    if node.kind in {"stage", "step"}:
        summary = f", {node.summary}" if node.summary else ""
        took = f" in {duration(node.duration_ms)}" if node.duration_ms else ""
        return f"{name} finished{took}{summary}", None
    return " ".join(part for part in (node.label, node.summary) if part), None


def _walk(node: Node, source: str, stage: str | None, found: list[Line]) -> None:
    within = node.label if node.kind == "stage" else stage
    for child in node.children:
        _walk(child, source, within, found)
    if node.detail or node.attributes.get("standing"):
        return
    # A step or stage that failed because of one inside it has nothing to add.
    told = (
        node.kind in {"step", "stage"}
        and node.failed
        and any(child.kind == "stage" and child.failed for child in node.children)
    )
    text, detail = _said(node)
    if told:
        text, detail = text.split(": ", 1)[0], None
    if text:
        found.append(
            Line(
                at=_ended(node),
                level=_level(node),
                source=source,
                stage=within if node.kind != "step" else None,
                text=text,
                detail=detail,
            )
        )


def tree_lines(tree: RunTree) -> list[Line]:
    """Every line of a run, in the order it was written."""
    found: list[Line] = []
    for note in tree.started:
        what = note.name if note.kind == "stage" else note.step
        found.append(
            Line(
                at=note.at,
                level="info",
                source=note.step,
                stage=note.name if note.kind == "stage" else None,
                text=f"{what} started",
            )
        )
    for step in tree.steps:
        for attempt in step.attempts:
            _walk(attempt.node, step.key, None, found)
        for check in step.failed_checks:
            _walk(check, step.key, None, found)
    for node in tree.loose:
        _walk(node, "run", None, found)
    for event in tree.services.events:
        # What else the services did meanwhile is not something this run said.
        if event.ran_the_run and event.action != "started":
            found.append(
                Line(at=event.at, level="error", source=event.service, text=describe(event))
            )
    # Two lines written in the same instant keep the order they were found in.
    found.sort(key=lambda line: line.at[:23])
    # A check is reported by what ran it and by the orchestrator.
    checked: set[tuple[str, str]] = set()
    kept = []
    for line in found:
        if line.text.startswith("check ") and line.detail is None:
            if (line.source, line.text) in checked:
                continue
            checked.add((line.source, line.text))
        kept.append(line)
    return kept


@dataclass(frozen=True, slots=True)
class LoggedLine:
    """A line the code of a run wrote, with the run it was in."""

    at: str
    level: Level
    source: str
    text: str
    run_id: str


def logged_line(event: Mapping[str, Any]) -> LoggedLine | None:
    """A journal event as the line someone would look for, or None when it is not one.

    Those are what code logged and what failed. That a step began or a stage
    ended is part of a run's own story, not of what the lakehouse said.
    """
    name = str(event.get("event") or "")
    run_id = journal.event_run_id(event)
    if run_id is None or name in SERVICE_EVENTS:
        return None
    attributes = event.get("attributes") or {}
    correlation = event.get("correlation") or {}
    source = str(correlation.get("asset_key") or attributes.get("service") or "run")
    at = journal.event_time(event)
    if name == "application.log":
        if attributes.get("standing") or attributes.get("logger") == "phlo.telemetry":
            return None
        level = _LEVELS.get(
            str(attributes.get("level") or event.get("severity") or "info").lower(), "info"
        )
        if _kept_for_debugging(attributes):
            level = "debug"
        text = _worded(_split(str(attributes.get("message") or ""))[0], attributes)
    elif name == "pipeline.step" and event.get("outcome") == "failure":
        error = event.get("error") or {}
        level = "error"
        kind = str(attributes.get("error_type") or error.get("exception_type") or "")
        message = str(attributes.get("error_message") or error.get("message") or "failed")
        text = _split(message if not kind or message.startswith(kind) else f"{kind}: {message}")[0]
        at = str(event.get("ended_at") or at)
    else:
        return None
    return LoggedLine(at, level, source, text, run_id) if text else None
