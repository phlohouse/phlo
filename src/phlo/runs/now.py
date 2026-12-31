"""What is happening now, and what is unusual.

This is what ``phlo logs`` shows when it is asked nothing in particular:

- **now**: the runs that have not given a verdict, with the stage each is in
  and how long that stage usually takes;
- **unusual**: failed runs, numbers outside their normal range, services that
  went down, kinds of line a service never wrote before, a service writing
  far more than it does, and regular things that have gone missing (a
  heartbeat line, an asset that used to run every night);
- **quiet**: the services with nothing to report, as one line.

"Normal" is not a list of patterns. For runs it is the range each number had
in earlier good runs of the same step, read from the run journal. For
services it is what :mod:`phlo.runs.normal` learned from their own output.
"""

from __future__ import annotations

import contextlib
import json
import os
import statistics
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.infrastructure.container_activity import ContainerActivity, ContainerDetail
from phlo.orchestrators.selection import runs_in_container
from phlo.runs import journal, normal, recorder, services
from phlo.runs.diff import _amount, _measure_name, _outside, _was, facts_of
from phlo.runs.interrupted import note_interrupted
from phlo.runs.journal import SETTLES_AFTER, SILENT_AFTER, short_run_id
from phlo.runs.tree import RunTree, build_run_tree

DEFAULT_WINDOW = timedelta(hours=1)
# Earlier good runs a number is compared with, and how few make a range.
_HISTORY = 30
_MIN_HISTORY = 3
_CHANGES_PER_RUN = 3
_NEW_PER_SERVICE = 3
_SETTLED = timedelta(minutes=15)
# An asset counts as regular when its last runs were this evenly spaced.
_REGULAR_RUNS = 5
_REGULAR_SPREAD = 0.25
_REGULAR_AT_LEAST = timedelta(minutes=10)
_OVERDUE = 1.5
_SEPARATOR = "\x1f"
_MESSAGE_LENGTH = 110


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class Running:
    """A run that has not given a verdict."""

    run_id: str
    what: str
    partition: str | None
    doing: str
    elapsed_ms: float
    usual: str = ""
    slow: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return dict(self.__dict__)


@dataclass
class Unusual:
    """One thing that is not as it normally is."""

    at: str
    kind: str
    subject: str
    text: str
    hint: str = ""
    # The run it was seen in, when it was seen in one.
    run_id: str = ""
    # What stays the same when this finding is found again, where its text
    # does not (a count or an age in it moves on with every look).
    same: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        """What makes this the same finding when it is found again."""
        return (self.kind, self.subject, self.same or self.text)

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {name: value for name, value in self.__dict__.items() if name != "same"}


@dataclass
class View:
    """Everything ``phlo logs`` shows by default."""

    at: str
    window_seconds: float
    now: list[Running] = field(default_factory=list)
    unusual: list[Unusual] = field(default_factory=list)
    quiet: list[str] = field(default_factory=list)
    quiet_lines: int = 0
    learning: list[str] = field(default_factory=list)
    runs_seen: int = 0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {
            "at": self.at,
            "window_seconds": self.window_seconds,
            "now": [run.to_dict() for run in self.now],
            "unusual": [item.to_dict() for item in self.unusual],
            "quiet": {"services": self.quiet, "lines": self.quiet_lines},
            "learning": self.learning,
            "runs": self.runs_seen,
            "note": self.note,
        }


# -- what runs normally do -------------------------------------------------------


@dataclass
class RunFacts:
    """A finished run reduced to its comparable numbers."""

    run_id: str
    started_at: str
    failed: bool
    # Fact key (step, stage, ...) joined into one string -> its numbers.
    measures: dict[str, dict[str, float]] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    # Steps that succeeded.
    good: list[str] = field(default_factory=list)
    # Whether the run said how it ended.
    verdict: bool = True


def _facts(tree: RunTree) -> RunFacts:
    facts = RunFacts(
        run_id=tree.run_id,
        started_at=tree.started_at,
        failed=tree.failed,
        verdict=tree.run_failed is not None,
    )
    for key, fact in facts_of(tree).items():
        name = _SEPARATOR.join(key)
        facts.measures[name] = fact.measures
        facts.titles[name] = fact.title
        if len(key) == 1 and fact.outcome == "ok":
            facts.good.append(key[0])
    return facts


def _cache_path(root: Path) -> Path:
    return normal.store_dir(root) / "runs.json"


def _read_cache(root: Path) -> dict[str, RunFacts]:
    try:
        raw = json.loads(_cache_path(root).read_text())
    except (OSError, ValueError):
        return {}
    found: dict[str, RunFacts] = {}
    for run_id, entry in (raw if isinstance(raw, dict) else {}).items():
        if not isinstance(entry, dict):
            continue
        with contextlib.suppress(TypeError, ValueError):
            found[run_id] = RunFacts(
                run_id=run_id,
                started_at=str(entry["started_at"]),
                failed=bool(entry["failed"]),
                measures={k: dict(v) for k, v in entry["measures"].items()},
                titles=dict(entry["titles"]),
                good=list(entry["good"]),
                verdict=bool(entry.get("verdict", True)),
            )
    return found


def _write_cache(root: Path, cache: Mapping[str, RunFacts]) -> None:
    path = _cache_path(root)
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(
            json.dumps(
                {
                    run_id: {
                        "started_at": facts.started_at,
                        "failed": facts.failed,
                        "measures": facts.measures,
                        "titles": facts.titles,
                        "good": facts.good,
                        "verdict": facts.verdict,
                    }
                    for run_id, facts in cache.items()
                },
                separators=(",", ":"),
            )
        )
        temporary.replace(path)


def run_history(
    root: Path, runs: list[journal.RunSummary], now: datetime
) -> tuple[dict[str, RunFacts], dict[str, RunTree]]:
    """The numbers of every run in the journal, and the trees of the recent ones.

    A run that has been over for a while is reduced once and remembered, so
    the journal's history is not rebuilt each time the view is drawn.
    """
    cache = _read_cache(root)
    settled = _stamp(now - _SETTLED)
    wanted = {run.run_id for run in runs if run.run_id not in cache or run.ended_at >= settled}
    events: dict[str, list[dict[str, Any]]] = {run_id: [] for run_id in wanted}
    if wanted:
        for event in journal.iter_events(root):
            run_id = journal.event_run_id(event)
            if run_id in events and not str(event.get("event") or "").startswith("service."):
                events[run_id].append(event)
    history = {run.run_id: cache[run.run_id] for run in runs if run.run_id in cache}
    recent: dict[str, RunTree] = {}
    changed = len(history) != len(cache)
    for run in runs:
        if run.run_id not in wanted:
            continue
        tree = build_run_tree(run.run_id, events[run.run_id])
        history[run.run_id] = _facts(tree)
        if run.ended_at >= settled:
            recent[run.run_id] = tree
        else:
            changed = True
    if changed:
        _write_cache(root, {r: f for r, f in history.items() if r not in recent})
    return history, recent


def _earlier(history: Mapping[str, RunFacts], step: str, before: str) -> list[RunFacts]:
    """Earlier runs in which ``step`` succeeded, oldest first."""
    found = [
        facts for facts in history.values() if facts.started_at < before and step in facts.good
    ]
    return sorted(found, key=lambda facts: facts.started_at)[-_HISTORY:]


def _values(earlier: list[RunFacts], name: str, measure: str) -> list[float]:
    return [
        facts.measures[name][measure]
        for facts in earlier
        if measure in facts.measures.get(name, {})
    ]


def changes(history: Mapping[str, RunFacts], facts: RunFacts) -> list[tuple[float, str, str]]:
    """Numbers of a run outside their normal range, as ``(how far, where, what)``."""
    found = []
    for name, measures in facts.measures.items():
        step = name.split(_SEPARATOR)[0]
        earlier = _earlier(history, step, facts.started_at)
        if len(earlier) < _MIN_HISTORY:
            continue
        for measure, value in measures.items():
            values = _values(earlier, name, measure)
            if len(values) < _MIN_HISTORY:
                continue
            ratio = _outside(measure, value, values)
            if ratio is None:
                continue
            said = f"{_measure_name(measure)} {_amount(measure, value)} ({_was(measure, values)})"
            found.append((ratio, facts.titles.get(name, step), said))
    return sorted(found, key=lambda change: change[0], reverse=True)


# -- runs ------------------------------------------------------------------------


def _title(tree: RunTree) -> str:
    names = [step.key for step in tree.steps] or tree.assets
    if not names:
        names = sorted({note.step for note in tree.started})
    if len(names) > 3:
        return f"{', '.join(names[:3])} and {len(names) - 3} more"
    return ", ".join(names) or f"run {short_run_id(tree.run_id)}"


def _elapsed_ms(since: str, now: datetime) -> float:
    began = normal.parse_time(since)
    return max((now - began).total_seconds() * 1000, 0.0) if began else 0.0


def _running(tree: RunTree, history: Mapping[str, RunFacts], now: datetime) -> Running:
    under_way = tree.open_work(_stamp(now))
    stages = [note for note in under_way if note.kind == "stage"]
    note = (stages or under_way)[-1] if under_way else None
    if note is None:
        return Running(
            run_id=tree.run_id,
            what=_title(tree),
            partition=tree.partition,
            doing="no step running" if tree.steps else "starting",
            elapsed_ms=_elapsed_ms(tree.started_at, now),
        )
    elapsed = _elapsed_ms(note.at, now)
    earlier = _earlier(history, note.step, _stamp(now))
    if note.kind == "step":
        values = _values(earlier, note.step, "duration_ms")
    else:
        # A stage's fact is keyed by its step, its kind and its name.
        prefix = _SEPARATOR.join([note.step, "stage", note.name, ""])
        values = [
            measures["duration_ms"]
            for facts in earlier
            for name, measures in facts.measures.items()
            if name.startswith(prefix)
            and name.count(_SEPARATOR) == prefix.count(_SEPARATOR) + 1
            and "duration_ms" in measures
        ]
    usual, slow = "", False
    if values:
        usual = _was("duration_ms", values).replace("was ", "usually ")
        slow = len(values) >= _MIN_HISTORY and _outside("duration_ms", elapsed, values) is not None
        slow = slow and elapsed > max(values)
    return Running(
        run_id=tree.run_id,
        what=note.step,
        partition=tree.partition,
        doing=note.name if note.kind == "stage" else "running",
        elapsed_ms=elapsed,
        usual=usual,
        slow=slow,
    )


def _failed(tree: RunTree) -> Unusual:
    cause = tree.cause()
    text = "failed"
    if cause is not None:
        message = " ".join(str(cause.message or "").partition(" (not retried: ")[0].split())
        if len(message) > _MESSAGE_LENGTH:
            message = message[: _MESSAGE_LENGTH - 1].rstrip() + "…"
        # A sentence says enough; a lone word, such as a missing key, needs the error's name.
        kind = cause.error_type or "error"
        text = message if " " in message else f"{kind}: {message}" if message else kind
    subject = _title(tree)
    asset = next((step.failed_asset for step in tree.steps if step.failed), None)
    return Unusual(
        at=tree.ended_at or tree.started_at,
        kind="failed",
        subject=subject,
        text=text,
        hint=f"phlo why {asset or short_run_id(tree.run_id)}",
        run_id=tree.run_id,
    )


def _overdue(history: Mapping[str, RunFacts], now: datetime) -> list[Unusual]:
    """Assets that ran at steady intervals and have missed their turn."""
    starts: dict[str, list[datetime]] = {}
    for facts in history.values():
        began = normal.parse_time(facts.started_at)
        if began is None:
            continue
        for step in {name.split(_SEPARATOR)[0] for name in facts.measures}:
            starts.setdefault(step, []).append(began)
    found = []
    for step, moments in starts.items():
        moments.sort()
        recent = moments[-(_REGULAR_RUNS + 1) :]
        if len(recent) <= _REGULAR_RUNS:
            continue
        gaps = [(b - a).total_seconds() for a, b in zip(recent, recent[1:], strict=False)]
        usual = statistics.median(gaps)
        if usual < _REGULAR_AT_LEAST.total_seconds():
            continue
        if any(abs(gap - usual) > _REGULAR_SPREAD * usual for gap in gaps):
            continue
        silent = (now - recent[-1]).total_seconds()
        if silent > _OVERDUE * usual:
            found.append(
                Unusual(
                    at=_stamp(recent[-1] + timedelta(seconds=usual)),
                    kind="stopped",
                    subject=step,
                    text=f"has not run for {_span(silent)} (usually every {_span(usual)})",
                    hint="phlo logs --runs",
                )
            )
    return found


def _span(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 90 * 60:
        return f"{seconds // 60}m {seconds % 60:02d}s" if seconds < 600 else f"{seconds // 60}m"
    hours, minutes = divmod(seconds // 60, 60)
    if hours < 48:
        return f"{hours}h {minutes:02d}m" if minutes else f"{hours}h"
    return f"{hours // 24}d {hours % 24}h"


def _unfinished(
    root: Path, run: journal.RunSummary, tree: RunTree, now: datetime, up: set[str]
) -> str:
    """``running``, ``silent`` or ``over`` for a run that gave no verdict."""
    quiet = now - (normal.parse_time(run.ended_at) or now)
    alive = quiet < SILENT_AFTER or bool(journal.run_hosts(root, run.run_id) & up)
    if alive and (tree.open_work() or quiet < SETTLES_AFTER):
        return "running"
    return "silent" if tree.open_work() else "over"


def _with_services(root: Path, run_id: str) -> list[dict[str, Any]]:
    """A run's events with what the services did, or without when that cannot be read."""
    try:
        return services.run_events(root, run_id)
    except Exception:  # reason: a run can always be read without its services
        return journal.run_events(root, run_id)


def _runs(
    root: Path, view: View, start: datetime, now: datetime, up: set[str], *, failures: bool
) -> None:
    runs = journal.list_runs(root)
    view.runs_seen = len(runs)
    history, recent = run_history(root, runs, now)
    floor = _stamp(start)
    # One seen lately has no verdict in its tree, so only those are asked about.
    note_interrupted([run for run in runs if run.ended_at >= floor])
    for run in runs:
        if run.ended_at < floor:
            continue
        tree = recent.get(run.run_id)
        known = history.get(run.run_id)
        if (tree is not None and tree.run_failed is None) or (
            tree is None and known is not None and not known.verdict
        ):
            # No verdict: ask what the services did, which also says whether
            # the container the run was in is gone.
            tree = build_run_tree(run.run_id, _with_services(root, run.run_id))
            if run.carry_on:
                view.unusual.append(
                    Unusual(
                        at=run.ended_at,
                        kind="interrupted",
                        subject=_title(tree),
                        text="its process ended before it did",
                        hint=run.carry_on,
                        run_id=run.run_id,
                    )
                )
                continue
            state = "over" if tree.lost_to else _unfinished(root, run, tree, now, up)
            if state == "running":
                view.now.append(_running(tree, history, now))
                continue
            if state == "silent":
                where = tree.at_work(_stamp(now)) or _title(tree)
                view.unusual.append(
                    Unusual(
                        at=run.ended_at,
                        kind="silent",
                        subject=_title(tree),
                        text=f"went quiet in {where} and gave no result",
                        hint=f"phlo logs --run {short_run_id(run.run_id)}",
                        run_id=run.run_id,
                    )
                )
                continue
        # A run someone cancelled is not news to them.
        failed = run.failed or (tree is not None and tree.failed)
        if failures and failed and not run.cancelled:
            if tree is None or not tree.services.swept:
                tree = build_run_tree(run.run_id, _with_services(root, run.run_id))
            view.unusual.append(_failed(tree))
        facts = history.get(run.run_id)
        if facts is None:
            continue
        for _ratio, where, said in changes(history, facts)[:_CHANGES_PER_RUN]:
            view.unusual.append(
                Unusual(
                    at=run.ended_at or run.started_at,
                    kind="changed",
                    subject=where,
                    text=said,
                    hint=f"phlo logs --run {short_run_id(run.run_id)} --diff",
                    run_id=run.run_id,
                )
            )
    view.unusual.extend(_overdue(history, now))


# -- services --------------------------------------------------------------------

_EVENT_KINDS = {
    "out_of_memory": "down",
    "killed": "down",
    "died": "down",
    "not_running": "down",
    "restarted": "restarted",
    "unhealthy": "unhealthy",
}


def _short(text: str, length: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= length else text[: length - 1].rstrip() + "…"


def _learned(
    root: Path, view: View, name: str, up_since: str, start: datetime, now: datetime
) -> bool:
    """Add what a running service's own output says is unusual; return whether any is."""
    known = normal.load(root, name)
    if known.learning(now):
        view.learning.append(name)
        return False
    before = len(view.unusual)
    fresh = known.new(start)
    for _shape, seen in fresh[:_NEW_PER_SERVICE]:
        view.unusual.append(
            Unusual(at=seen.first, kind="new", subject=name, text=_short(seen.sample))
        )
    if len(fresh) > _NEW_PER_SERVICE:
        view.unusual.append(
            Unusual(
                at=fresh[-1][1].first,
                kind="new",
                subject=name,
                text=f"and {len(fresh) - _NEW_PER_SERVICE} more kinds of line not seen before",
                hint=f"phlo logs --all {name}",
            )
        )
    for seen, usual, silent in known.missing(now, up_since=up_since)[:2]:
        view.unusual.append(
            Unusual(
                at=seen.last,
                kind="stopped",
                subject=name,
                text=f"{_short(seen.sample, 90)} · last seen {_span(silent)} ago"
                f" (usually every {_span(usual)})",
                same=f"{seen.sample} {seen.last}",
            )
        )
    noisy = known.noisy(start, now)
    if noisy is not None:
        rate, low, high = noisy
        view.unusual.append(
            Unusual(
                at=_stamp(now),
                kind="changed",
                subject=name,
                text=f"writing {rate:,} lines an hour (usually {low:,} to {high:,})",
                hint=f"phlo logs --all {name}",
                same=f"noisy {_stamp(now)[:13]}",
            )
        )
    return len(view.unusual) > before


_ASKED_MARGIN = timedelta(seconds=5)
_ASKED_LOOK_BACK = timedelta(days=2)
# The recorder looks at least once a minute; after a few misses it is not watching.
_RECORDED_IS_CURRENT = timedelta(minutes=3)
_UP_STATES = frozenset({"healthy", "starting", "unhealthy"})
_OFF_STATES = frozenset({"stopped", "completed"})
# A service that went down this often in one window is not coming back by itself.
_KEEPS_STOPPING = 5
_STILL_STOPPING = timedelta(minutes=10)


def _expected(event: services.ServiceEvent, on_request: list[tuple[str, str, list[str]]]) -> bool:
    """Whether a service going down is what it was meant to do.

    A job that ran and exited cleanly is, and so is a service stopped by a
    phlo command.
    """
    if event.action in {"died", "not_running"} and event.exit_code == 0:
        return True
    at = normal.parse_time(event.at)
    for begin, end, names in on_request:
        first, last = normal.parse_time(begin), normal.parse_time(end)
        if at is None or first is None or last is None:
            continue
        if first - _ASKED_MARGIN <= at <= last + _ASKED_MARGIN and (
            not names or event.service in names
        ):
            return True
    return False


def _recorded_activity(
    root: Path, start: datetime, now: datetime
) -> tuple[services.ServiceReport, dict[str, str]] | None:
    """What the project's recorder saw of the services, and which of them are up.

    Inside a container there is no runtime to ask, but the recorder on the
    host keeps what it sees in the project.
    """
    recorded = recorder.recorded_services(root)
    if recorded is None:
        return None
    _project, seen, states = recorded
    if now - seen > _RECORDED_IS_CURRENT:
        return None
    up = {state.service: "" for state in states if state.state in _UP_STATES}
    if all(state.state in _OFF_STATES for state in states):
        return services.ServiceReport(), {}
    return services.ServiceReport(events=services.recorded_events(root, start, now)), up


def _live_activity(
    root: Path, backend: object, project_name: str, start: datetime, now: datetime
) -> tuple[services.ServiceReport, dict[str, str], set[str]]:
    """The same from the container runtime itself, with the hostnames of the containers that are up.

    A stack that is switched off has nothing to report, whatever it did before.
    """
    recorder.ensure_running(backend=backend, project_name=project_name)
    report = services.read_activity(
        backend, project_name, start=start, end=now, root=root, with_output=False
    )
    details: list[ContainerDetail] = []
    if isinstance(backend, ContainerActivity):
        with contextlib.suppress(Exception):
            details = backend.project_container_details(project_name)
    if not details:
        return services.ServiceReport(), {}, set()
    running = [detail for detail in details if detail.status == "running"]
    return (
        report,
        {detail.service: detail.started_at for detail in running},
        {detail.hostname for detail in running if detail.hostname},
    )


def _services(root: Path, view: View, start: datetime, now: datetime) -> set[str]:
    """Add what the services did; return the hostnames of the containers that are up."""
    project = services._project()
    hosts: set[str] = set()
    report, up = services.ServiceReport(), {}
    if project is not None:
        report, up, hosts = _live_activity(root, *project, start, now)
    # A client without a runtime to talk to sees no containers at all.
    if project is None or (not up and not report.events and runs_in_container()):
        recorded = _recorded_activity(root, start, now)
        if recorded is not None:
            report, up = recorded
        elif project is None:
            if runs_in_container():
                view.note = "no container runtime here, so the services were not looked at"
            return hosts
    if not up and not report.events:
        if runs_in_container():
            view.note = "the services are not running"
        return set()
    troubled = _service_events(root, view, report, up, start, now)
    for name, up_since in sorted(up.items()):
        if _learned(root, view, name, up_since, start, now):
            troubled.add(name)
        if name not in troubled and name not in view.learning:
            view.quiet.append(name)
            view.quiet_lines += normal.load(root, name).lines_between(start, now)
    return hosts


def _service_events(
    root: Path,
    view: View,
    report: services.ServiceReport,
    up: Mapping[str, str],
    start: datetime,
    now: datetime,
) -> set[str]:
    """Add the services that went down, restarted or turned unhealthy; return their names."""
    troubled: set[str] = set()
    # A service stopped on request days ago is still down on request.
    on_request = recorder.asked(root, start - _ASKED_LOOK_BACK, now)
    down = {
        event.service: event
        for event in report.went_down
        if not _expected(event, on_request)
        # Down before the window and up now: whatever it was is over.
        and not (event.action == "not_running" and event.service in up)
    }
    for event in down.values():
        # A service seen up without saying since when came back after it went down.
        back = report.came_back(event) or (
            event.service in up and (not up[event.service] or up[event.service] > event.at)
        )
        falls = [
            other
            for other in report.events
            if other.service == event.service and other.action in {"died", "out_of_memory"}
        ]
        ending = " and came back" if back else " and is still down"
        text = services.describe(event) + ending
        if len(falls) >= _KEEPS_STOPPING:
            event = falls[-1]
            fell = normal.parse_time(event.at)
            what = services.describe(event)
            if fell is not None and now - fell < _STILL_STOPPING:
                text = f"keeps stopping, {len(falls)} times now: {what}"
            else:
                text = f"{what}, {len(falls)} times,{ending}"
        view.unusual.append(Unusual(at=event.at, kind="down", subject=event.service, text=text))
        troubled.add(event.service)
    for event in report.events:
        kind = _EVENT_KINDS.get(event.action)
        if kind in {None, "down"} or event.service in down or _expected(event, on_request):
            continue
        view.unusual.append(
            Unusual(
                at=event.at, kind=str(kind), subject=event.service, text=services.describe(event)
            )
        )
        troubled.add(event.service)
    return troubled


def build_view(
    root: Path,
    *,
    window: timedelta = DEFAULT_WINDOW,
    now: datetime | None = None,
    failures: bool = True,
) -> View:
    """Read the journal, the learned records and the runtime into one view.

    ``failures`` can be left out by a caller that lists the failed runs itself:
    each one's services are looked up, which adds up when hundreds failed.
    """
    now = now or datetime.now(UTC)
    start = now - window
    view = View(at=_stamp(now), window_seconds=window.total_seconds())
    up: set[str] = set()
    try:
        up = _services(root, view, start, now)
    except Exception:  # reason: runs can always be shown without the services
        view.note = "the container runtime did not answer, so the services were not looked at"
    _runs(root, view, start, now, up, failures=failures)
    view.unusual.sort(key=lambda item: item.at, reverse=True)
    return view
