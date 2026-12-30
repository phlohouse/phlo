"""Compare a run with the good runs before it.

A run is reduced to *facts*: one per piece of work in the last try at each
step (a stage, a query, a commit, a check), with its outcome and its numbers,
plus the warnings and errors it logged. Two runs are compared fact by fact.

The run is compared against the last good run of the same steps. Numbers are
judged against up to ten earlier good runs, so one unusual night does not
become the definition of normal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo.runs import journal, services
from phlo.runs.duration import duration
from phlo.runs.tree import Node, RunTree, build_run_tree

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from phlo.runs.code_version import CodeVersion

HISTORY_RUNS = 10

# How far outside the range of earlier good runs a number must be to count.
_TIME_TOLERANCE = 0.5
_COUNT_TOLERANCE = 0.2
_MIN_TIME_CHANGE_MS = 1000.0

# Numeric fields that identify or locate something instead of measuring it.
_NOT_MEASURES = {
    "line",
    "process",
    "thread",
    "attempt",
    "error_line",
    "passed",
    # Sizes follow the rows, and a table that grows is not unusual.
    "bytes_written",
    "table_bytes",
}
_NAMING_FIELDS = ("table", "table_name", "check_name", "query_class", "destination")

_HEX = re.compile(r"\b[0-9a-f]{8,}\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")


@dataclass
class Fact:
    """One piece of work in a run, reduced to what can be compared."""

    key: tuple[str, ...]
    title: str
    kind: str
    outcome: str
    measures: dict[str, float] = field(default_factory=dict)


@dataclass
class Change:
    """A number, or an outcome, that is not what earlier good runs had."""

    title: str
    measure: str
    now: str
    was: str
    ratio: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return dict(self.__dict__)


@dataclass
class RunDiff:
    """What is the same, changed, new and missing against the last good run."""

    run_id: str
    baseline_id: str
    baseline_started_at: str
    baseline_duration_ms: float | None
    history: int
    same: list[str] = field(default_factory=list)
    changed: list[Change] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    new_messages: list[str] = field(default_factory=list)
    new_warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    # The project's code before and now, when it is another version.
    code: tuple[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {
            "run_id": self.run_id,
            "against": {
                "run_id": self.baseline_id,
                "started_at": self.baseline_started_at,
                "duration_ms": self.baseline_duration_ms,
                "good_runs_compared": self.history,
            },
            "same": self.same,
            "changed": [change.to_dict() for change in self.changed],
            "new": self.new,
            "new_messages": self.new_messages,
            "missing": self.missing,
            "code": {"before": self.code[0], "now": self.code[1]} if self.code else None,
        }


# -- facts ---------------------------------------------------------------------


def template(message: str) -> str:
    """A message with its ids and numbers removed, so repeats compare equal."""
    return _NUMBER.sub("N", _HEX.sub("ID", message)).strip()


def _says_something(message: str) -> bool:
    """Whether a message is prose, not a bare event name or an error fingerprint."""
    return " " in message.strip() and ":fingerprint:" not in message


def _name(node: Node) -> str:
    for name in _NAMING_FIELDS:
        value = node.attributes.get(name)
        if isinstance(value, str) and value:
            return value
    return ""


def _measures(node: Node) -> dict[str, float]:
    found: dict[str, float] = {}
    if isinstance(node.duration_ms, int | float):
        found["duration_ms"] = float(node.duration_ms)
    for name, value in node.attributes.items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if name in _NOT_MEASURES or name.endswith("_id") or "snapshot_id" in name:
            continue
        found[name] = float(value)
    return found


def _walk(node: Node, key: tuple[str, ...], title: str, facts: dict[tuple[str, ...], Fact]) -> None:
    seen: dict[tuple[str, str, str], int] = {}
    for child in node.children:
        if child.kind == "log" or child.detail:
            continue
        name = _name(child)
        identity = (child.kind, child.label, name)
        seen[identity] = seen.get(identity, 0) + 1
        ordinal = seen[identity]
        child_key = (*key, child.kind, child.label, name, str(ordinal))
        label = " ".join(part for part in (child.label, name) if part)
        if ordinal > 1:
            label = f"{label} #{ordinal}"
        child_title = f"{title} > {label}"
        facts[child_key] = Fact(
            key=child_key,
            title=child_title,
            kind=child.kind,
            outcome="failed" if child.failed else "ok",
            measures=_measures(child),
        )
        _walk(child, child_key, child_title, facts)


def facts_of(tree: RunTree) -> dict[tuple[str, ...], Fact]:
    """Every comparable piece of work in the last try at each step."""
    facts: dict[tuple[str, ...], Fact] = {}
    for step in tree.steps:
        node = step.last.node
        key = (step.key,)
        measures = _measures(node)
        measures["attempts"] = float(len(step.attempts))
        facts[key] = Fact(
            key=key,
            title=step.key,
            kind="step",
            outcome="failed" if step.failed else "ok",
            measures=measures,
        )
        _walk(node, key, step.key, facts)
    return facts


_WARNINGS = {"warn", "warning"}
_ERRORS = {"error", "critical"}


def _logged(node: Node, levels: set[str], found: set[str]) -> None:
    for child in node.children:
        said = child.kind == "log" and not child.attributes.get("standing")
        if said and (child.label in levels or child.severity in levels):
            found.add(child.summary)
        if child.error and child.error.get("message") and levels & _ERRORS:
            found.add(str(child.error["message"]))
        _logged(child, levels, found)


def problems_of(tree: RunTree, *, errors: bool = True) -> set[str]:
    """Templates of the warnings (and errors) in the last try at each step."""
    levels = _WARNINGS | _ERRORS if errors else _WARNINGS
    found: set[str] = set()
    for step in tree.steps:
        node = step.last.node
        if errors and node.error and node.error.get("message"):
            found.add(str(node.error["message"]))
        _logged(node, levels, found)
    return {template(message) for message in found if _says_something(message)}


# -- wording -------------------------------------------------------------------


def _amount(measure: str, value: float) -> str:
    if measure == "duration_ms" or measure.endswith("_ms"):
        return duration(value)
    if measure.endswith("_seconds"):
        return duration(value * 1000)
    if measure.endswith("_bytes") or measure.startswith("bytes_"):
        size = value
        for unit in ("B", "kB", "MB", "GB"):
            if round(size, 0 if unit == "B" else 1) < 1000 or unit == "GB":
                return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
            size /= 1000
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def _measure_name(measure: str) -> str:
    if measure == "duration_ms":
        return "took"
    for suffix in ("_ms", "_seconds", "_bytes"):
        if measure.endswith(suffix):
            measure = measure[: -len(suffix)]
    return measure.replace("_", " ")


def _was(measure: str, values: list[float]) -> str:
    low, high = min(values), max(values)
    if len(values) == 1 or low == high:
        return f"was {_amount(measure, values[-1])}"
    return f"usually {_amount(measure, low)} to {_amount(measure, high)}"


def _outside(measure: str, now: float, values: list[float]) -> float | None:
    """How many times outside its earlier range a number is, or ``None`` if inside."""
    low, high = min(values), max(values)
    if low <= now <= high:
        return None
    is_time = measure.endswith(("_ms", "_seconds"))
    tolerance = _TIME_TOLERANCE if is_time else _COUNT_TOLERANCE
    if low * (1 - tolerance) <= now <= high * (1 + tolerance):
        return None
    edge = high if now > high else low
    if measure.endswith("_ms") and abs(now - edge) < _MIN_TIME_CHANGE_MS:
        return None
    if measure.endswith("_seconds") and abs(now - edge) < _MIN_TIME_CHANGE_MS / 1000:
        return None
    bigger, smaller = max(now, edge), min(now, edge)
    return bigger / smaller if smaller > 0 else float("inf")


# -- comparing -----------------------------------------------------------------


def _code_change(before: CodeVersion | None, now: CodeVersion | None) -> tuple[str, str] | None:
    """Both versions' names when the code may differ; None when it is the same or unknown."""
    if before is None or now is None:
        return None
    # Two runs on one commit with uncommitted changes need not have had the same changes.
    return None if before.mark == now.mark and not now.modified else (before.label, now.label)


def compare(tree: RunTree, good: list[RunTree]) -> RunDiff:
    """Compare ``tree`` with earlier good runs, the most recent first in ``good``."""
    baseline = good[0]
    now = facts_of(tree)
    before = [facts_of(run) for run in good]
    last = before[0]
    diff = RunDiff(
        run_id=tree.run_id,
        baseline_id=baseline.run_id,
        baseline_started_at=baseline.started_at,
        baseline_duration_ms=baseline.duration_ms,
        history=len(good),
        code=_code_change(baseline.version, tree.version),
    )
    for key, fact in now.items():
        earlier = [facts[key] for facts in before if key in facts]
        if not earlier:
            diff.new.append(fact.title)
            continue
        changed = False
        if fact.outcome != earlier[0].outcome:
            changed = True
            inner = any(
                other[: len(key)] == key
                and len(other) > len(key)
                and now[other].outcome == "failed"
                for other in now
            )
            if not inner:
                diff.changed.append(
                    Change(fact.title, "outcome", fact.outcome, f"was {earlier[0].outcome}", 1e9)
                )
        for measure, value in fact.measures.items():
            values = [f.measures[measure] for f in reversed(earlier) if measure in f.measures]
            if not values:
                continue
            ratio = _outside(measure, value, values)
            if ratio is None:
                continue
            # Work that failed is over sooner than work that did not.
            if measure == "duration_ms" and fact.outcome == "failed" and value < min(values):
                continue
            diff.changed.append(
                Change(
                    fact.title,
                    _measure_name(measure),
                    _amount(measure, value),
                    _was(measure, values),
                    ratio,
                )
            )
            changed = True
        if not changed and fact.kind in {"step", "stage"}:
            diff.same.append(f"{fact.title} {fact.outcome}")
    gone = {key for key in last if key not in now}
    diff.missing = [
        fact.title
        for key, fact in last.items()
        if key in gone and not any(key[:size] in gone for size in range(1, len(key)))
    ]
    known = set().union(*(problems_of(run) for run in good))
    diff.new_messages = sorted(problems_of(tree) - known)
    diff.new_warnings = sorted(problems_of(tree, errors=False) - known)
    return diff


def earlier_good_runs(root: Path, tree: RunTree, *, limit: int = HISTORY_RUNS) -> list[RunTree]:
    """Earlier runs in which every step of ``tree`` succeeded, newest first.

    A run that also did other work still counts, and is narrowed to the steps
    being compared, so one asset run on its own can be compared with the
    nightly job that ran it among others.
    """
    wanted = {step.key for step in tree.steps}
    found: list[RunTree] = []
    if not wanted:
        return found
    for summary in journal.list_runs(root):
        if summary.run_id == tree.run_id or not summary.finished:
            continue
        if tree.started_at and summary.started_at >= tree.started_at:
            continue
        if summary.assets and not wanted <= set(summary.assets):
            continue
        candidate = build_run_tree(
            summary.run_id, services.recorded_run_events(root, summary.run_id)
        )
        candidate = candidate.only(wanted)
        if not wanted <= {step.key for step in candidate.steps}:
            continue
        if candidate.failed:
            continue
        found.append(candidate)
        if len(found) >= limit:
            break
    return found


def ranked(changes: Iterable[Change]) -> list[Change]:
    """Changes ordered by how far from normal they are, biggest first."""
    return sorted(changes, key=lambda change: change.ratio, reverse=True)
