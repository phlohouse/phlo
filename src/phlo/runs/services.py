"""What the project's services did while a run was going.

A run's own events say what the code did. They cannot say that the container
it ran in was killed for memory, or that the query engine restarted halfway
through. The container runtime knows, so its account of the run's time window
is read once and written to the run journal next to the run's own events:

- ``service.event``: a container exited, was killed, ran out of memory,
  restarted or turned unhealthy;
- ``service.output``: a line a service wrote that reads as a warning or an
  error, and the last lines a service wrote before it went down;
- ``service.sweep``: that the window was read, and which services it covered.

Reading needs a container runtime with the
:class:`~phlo.infrastructure.container_activity.ContainerActivity` capability.
Without one, or when the runtime no longer answers, nothing is written and the
run says that service activity is not known, which is not the same as none.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.infrastructure.container_activity import (
    ContainerActivity,
    ContainerDetail,
    ContainerEvent,
)
from phlo.runs import journal, recorder

EVENT = "service.event"
OUTPUT = "service.output"
SWEEP = "service.sweep"
SERVICE_EVENTS = {EVENT, OUTPUT, SWEEP}

# A little either side of the run: a service that fell over a moment before
# the first event is still part of the story.
_MARGIN = timedelta(seconds=5)
# How far back the recorder's history is read to learn that a service was
# already down when a run began.
_LOOK_BACK = timedelta(days=2)
_LINES_READ = 2000
_PROBLEMS_KEPT = 40
_CONTEXT_LINES = 15
_LINE_LENGTH = 400

# Actions that take a service away, in the order they explain a failure.
DOWN_ACTIONS = ("out_of_memory", "killed", "died", "not_running")

_ERROR = re.compile(
    r"\b(ERROR|FATAL|CRITICAL|SEVERE|PANIC)\b|level=(error|fatal)|\"level\":\s*\"(error|fatal)\""
    r"|Traceback \(most recent call last\)|OutOfMemoryError|Out of memory",
)
_WARN = re.compile(r"\b(WARN|WARNING)\b|level=warn|\"level\":\s*\"warn", re.IGNORECASE)


def level_of(text: str) -> str | None:
    """``error`` or ``warn`` when a service's line reads as one, else None."""
    if _ERROR.search(text):
        return "error"
    if _WARN.search(text):
        return "warn"
    return None


@dataclass
class ServiceEvent:
    """Something a container did during a run."""

    service: str
    action: str
    at: str
    exit_code: int | None = None
    signal: str | None = None
    memory_limit: int | None = None
    ran_the_run: bool = False
    hostname: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return dict(self.__dict__)


@dataclass
class ServiceLine:
    """A line a service wrote during a run."""

    service: str
    at: str
    text: str
    level: str | None = None
    context: bool = False


@dataclass
class ServiceReport:
    """Everything known about the services during one run."""

    swept: bool = False
    # Whether the background recorder was watching for the whole window.
    recorded: bool = False
    services: list[str] = field(default_factory=list)
    events: list[ServiceEvent] = field(default_factory=list)
    lines: list[ServiceLine] = field(default_factory=list)
    window: tuple[str, str] = ("", "")
    note: str = ""

    @property
    def went_down(self) -> list[ServiceEvent]:
        """One entry per service that went down, by its most telling event."""
        best: dict[str, ServiceEvent] = {}
        for event in self.events:
            if event.action not in DOWN_ACTIONS:
                continue
            current = best.get(event.service)
            if current is None or DOWN_ACTIONS.index(event.action) < DOWN_ACTIONS.index(
                current.action
            ):
                best[event.service] = _with_exit(event, self.events)
        return sorted(best.values(), key=lambda event: event.at)

    def came_back(self, event: ServiceEvent) -> bool:
        """Whether a service that went down was started again within the window."""
        return any(
            other.service == event.service
            and other.action in {"started", "restarted"}
            and other.at > event.at
            for other in self.events
        )

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        return {
            "known": self.swept,
            "recorded_throughout": self.recorded,
            "services": self.services,
            "from": self.window[0],
            "to": self.window[1],
            "events": [event.to_dict() for event in self.events],
            "output": [dict(line.__dict__) for line in self.lines],
        }


def _with_exit(event: ServiceEvent, events: Iterable[ServiceEvent]) -> ServiceEvent:
    """The event carrying the exit code its container died with, when known."""
    if event.exit_code is not None:
        return event
    for other in events:
        if other.service == event.service and other.exit_code is not None and other.at >= event.at:
            return replace(event, exit_code=other.exit_code)
    return event


def size(limit: int | None) -> str:
    """A memory limit people read at a glance: 512 MB, 4 GB."""
    if not limit:
        return ""
    gigabytes = limit / 1024**3
    if gigabytes >= 1:
        return f"{gigabytes:.1f}".rstrip("0").rstrip(".") + " GB"
    return f"{limit / 1024**2:.0f} MB"


def describe(event: ServiceEvent) -> str:
    """One service event as a phrase."""
    limit = size(event.memory_limit)
    if event.action == "out_of_memory":
        return "ran out of memory" + (f" (limit {limit})" if limit else "")
    if event.action == "killed":
        how = [f"signal {event.signal}"] if event.signal else []
        how += [f"exit code {event.exit_code}"] if event.exit_code else []
        return "was killed" + (f" ({', '.join(how)})" if how else "")
    if event.action == "died":
        if event.exit_code == 137:
            return "was killed (exit 137)"
        return f"exited with code {event.exit_code}" if event.exit_code else "stopped"
    if event.action == "not_running":
        return "was not running" + (f" (exit code {event.exit_code})" if event.exit_code else "")
    return {"started": "started", "restarted": "restarted", "unhealthy": "turned unhealthy"}.get(
        event.action, event.action
    )


# -- reading the runtime ---------------------------------------------------------


def _parse(moment: str) -> datetime | None:
    # Runtimes print nanoseconds; Python reads microseconds.
    text = re.sub(r"(\.\d{6})\d+", r"\1", moment.replace("Z", "+00:00"))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _state_events(
    detail: ContainerDetail, since: datetime, until: datetime, seen: set[tuple[str, str]]
) -> list[ContainerEvent]:
    """Events a container's present state proves, for a runtime that kept no log of them."""
    found = []

    def add(action: str, moment: str, exit_code: int | None = None) -> None:
        when = _parse(moment)
        if when is None or not since <= when <= until or (detail.service, action) in seen:
            return
        found.append(
            ContainerEvent(
                service=detail.service,
                container=detail.name,
                container_id=detail.container_id,
                action=action,
                at=_stamp(when),
                exit_code=exit_code,
            )
        )

    if detail.status != "running":
        if detail.out_of_memory:
            add("out_of_memory", detail.finished_at)
        add("died", detail.finished_at, detail.exit_code)
        stopped = _parse(detail.finished_at)
        already = (detail.service, "not_running") in seen
        if stopped is not None and stopped < since and detail.exit_code and not already:
            # Down before the run began and still down: it was not there at all.
            # A service that finished its one job has exit code 0 and is left out.
            found.append(
                ContainerEvent(
                    service=detail.service,
                    container=detail.name,
                    container_id=detail.container_id,
                    action="not_running",
                    at=_stamp(since),
                    exit_code=detail.exit_code,
                )
            )
    elif detail.restart_count > 0:
        add("restarted", detail.started_at)
    return found


def recorded_events(root: Path, since: datetime, until: datetime) -> list[ServiceEvent]:
    """Container events the background recorder wrote between two moments."""
    first, last = _stamp(since), _stamp(until)
    found = []
    for event in journal.iter_events(root, since=since, session="services"):
        if event.get("event") != EVENT or journal.event_run_id(event):
            continue
        raw = event.get("attributes")
        attrs: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        at = str(attrs.get("at") or "")
        if first <= at <= last:
            found.append(_event_from(attrs))
    return found


def _already_down(history: list[ServiceEvent], since: str) -> list[ServiceEvent]:
    """Services whose last recorded event before ``since`` took them down for good."""
    last: dict[str, ServiceEvent] = {}
    for event in sorted(history, key=lambda item: item.at):
        if event.at < since and event.action != "unhealthy":
            last[event.service] = event
    return [
        replace(event, action="not_running")
        for event in last.values()
        if event.action == "died" and event.exit_code != 0
    ]


def _event_from(attrs: Mapping[str, Any]) -> ServiceEvent:
    return ServiceEvent(
        service=str(attrs.get("service") or ""),
        action=str(attrs.get("action") or ""),
        at=str(attrs.get("at") or ""),
        exit_code=attrs.get("exit_code"),
        signal=attrs.get("signal"),
        memory_limit=attrs.get("memory_limit"),
        ran_the_run=bool(attrs.get("ran_the_run")),
        hostname=str(attrs.get("hostname") or ""),
    )


def _runtime_events(
    backend: ContainerActivity,
    project_name: str,
    details: list[ContainerDetail],
    since: datetime,
    until: datetime,
    known: set[tuple[str, str]],
) -> list[ServiceEvent]:
    """What the runtime itself still remembers, and what its containers' state proves."""
    by_id = {detail.container_id: detail for detail in details}
    raw = backend.project_events(project_name, since=since, until=until)
    seen = known | {(event.service, event.action) for event in raw}
    for detail in details:
        raw.extend(_state_events(detail, since, until, seen))
    found = []
    for event in raw:
        detail = by_id.get(event.container_id)
        found.append(
            ServiceEvent(
                service=event.service,
                action=event.action,
                at=event.at,
                exit_code=event.exit_code,
                signal=event.signal,
                memory_limit=detail.memory_limit if detail else None,
                hostname=detail.hostname if detail else event.container_id[:12],
            )
        )
    return found


def _output(
    backend: ContainerActivity,
    details: list[ContainerDetail],
    report: ServiceReport,
    ran_run: set[str],
    own_messages: Iterable[str],
    since: datetime,
    until: datetime,
) -> list[ServiceLine]:
    """Lines worth keeping from each service: its problems, and its last words."""
    down = {event.service: event.at for event in reversed(report.went_down)}
    own = [message for message in own_messages if len(message) > 12]
    found: list[ServiceLine] = []
    for detail in details:
        lines = backend.container_output(detail.name, since=since, until=until, limit=_LINES_READ)
        kept: list[ServiceLine] = []
        fell_at = down.get(detail.service)
        if fell_at:
            before = [line for line in lines if line.at <= fell_at][-_CONTEXT_LINES:]
            kept.extend(
                ServiceLine(detail.service, line.at, line.text[:_LINE_LENGTH], context=True)
                for line in before
            )
        context = {(line.at, line.text) for line in kept}
        if detail.service not in ran_run:
            # The container that ran the run prints the run's own lines, which
            # the journal already holds; only other services add something.
            problems = []
            for line in lines:
                level = level_of(line.text)
                text = line.text[:_LINE_LENGTH]
                if level is None or (line.at, text) in context:
                    continue
                if any(message in line.text for message in own):
                    continue
                problems.append(ServiceLine(detail.service, line.at, text, level=level))
            kept.extend(problems[-_PROBLEMS_KEPT:])
        found.extend(kept)
    return sorted(found, key=lambda line: line.at)


def read_activity(
    backend: object,
    project_name: str,
    *,
    start: datetime,
    end: datetime,
    run_hosts: Iterable[str] = (),
    own_messages: Iterable[str] = (),
    root: Path | None = None,
) -> ServiceReport:
    """Everything known about the project's services between two moments.

    Three sources are put together: what the background recorder wrote as it
    happened, what the runtime still remembers, and what the containers'
    present state proves. With ``root`` left out, the recorder is not read.
    """
    since, until = start - _MARGIN, end + _MARGIN
    events: list[ServiceEvent] = []
    throughout = False
    if root is not None:
        history = recorded_events(root, since - _LOOK_BACK, until)
        events = [event for event in history if event.at >= _stamp(since)]
        events.extend(_already_down(history, _stamp(since)))
        throughout = recorder.covered(root, start, end)
    details: list[ContainerDetail] = []
    if isinstance(backend, ContainerActivity):
        details = backend.project_container_details(project_name)
        if details:
            # The runtime's present state outranks an inference from history.
            up_since = {
                d.service: d.started_at for d in details if d.status == "running" and d.started_at
            }
            events = [
                event
                for event in events
                if not (
                    event.action == "not_running"
                    and up_since.get(event.service, "9") <= _stamp(since)
                )
            ]
            known = {(event.service, event.action) for event in events}
            events.extend(_runtime_events(backend, project_name, details, since, until, known))
    if not details and not events and not throughout:
        return ServiceReport(note="the container runtime did not answer")
    hosts = {host for host in run_hosts if host}
    unique: dict[tuple[str, str, str], ServiceEvent] = {}
    for event in events:
        event.ran_the_run = bool(event.hostname) and event.hostname in hosts
        unique.setdefault((event.service, event.action, event.at), event)
    report = ServiceReport(
        swept=True,
        recorded=throughout,
        services=sorted({d.service for d in details} | {e.service for e in unique.values()}),
        events=sorted(unique.values(), key=lambda item: item.at),
        window=(_stamp(since), _stamp(until)),
    )
    ran_run = {d.service for d in details if d.hostname in hosts}
    ran_run |= {event.service for event in report.events if event.ran_the_run}
    if isinstance(backend, ContainerActivity) and details:
        report.lines = _output(backend, details, report, ran_run, own_messages, since, until)
    return report


# -- journal ---------------------------------------------------------------------


def _event_id(*parts: object) -> str:
    return hashlib.sha256("|".join(str(part) for part in parts).encode()).hexdigest()[:32]


def _record(name: str, run_id: str, at: str, severity: str, attributes: dict[str, Any]) -> bytes:
    return json.dumps(
        {
            "schema_version": "2.0",
            "event_id": _event_id(run_id, name, at, json.dumps(attributes, sort_keys=True)),
            "event": name,
            "category": "infrastructure",
            "outcome": "failure" if severity == "error" else "success",
            "severity": severity,
            "observed_at": at,
            "correlation": {"run_id": run_id},
            "attributes": attributes,
        },
        separators=(",", ":"),
    ).encode()


def _payloads(run_id: str, report: ServiceReport) -> list[bytes]:
    payloads = [
        _record(
            SWEEP,
            run_id,
            report.window[1],
            "info",
            {
                "services": report.services,
                "from": report.window[0],
                "to": report.window[1],
                "recorded": report.recorded,
            },
        )
    ]
    for event in report.events:
        severity = "error" if event.action in DOWN_ACTIONS else "info"
        payloads.append(_record(EVENT, run_id, event.at, severity, event.to_dict()))
    for line in report.lines:
        payloads.append(_record(OUTPUT, run_id, line.at, line.level or "info", dict(line.__dict__)))
    return payloads


def write_report(root: Path, run_id: str, report: ServiceReport) -> None:
    """Add a report to the run journal, so it outlives the runtime's own logs."""
    if not report.swept:
        return
    drain = journal.RunJournalDrain(root, session="services")
    drain.emit_raw(_payloads(run_id, report))
    drain.close()


def report_from_events(events: Iterable[Mapping[str, Any]]) -> ServiceReport:
    """The report a run's journal events hold."""
    report = ServiceReport()
    seen: set[str] = set()
    for event in events:
        name = event.get("event")
        if name not in SERVICE_EVENTS:
            continue
        identity = str(event.get("event_id") or "")
        if identity in seen:
            continue
        seen.add(identity)
        raw = event.get("attributes")
        attrs: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        if name == SWEEP:
            report.swept = True
            report.recorded = bool(attrs.get("recorded"))
            report.services = sorted({*report.services, *map(str, attrs.get("services") or [])})
            report.window = (str(attrs.get("from") or ""), str(attrs.get("to") or ""))
        elif name == EVENT:
            report.events.append(_event_from(attrs))
        else:
            report.lines.append(
                ServiceLine(
                    service=str(attrs.get("service") or ""),
                    at=str(attrs.get("at") or ""),
                    text=str(attrs.get("text") or ""),
                    level=attrs.get("level"),
                    context=bool(attrs.get("context")),
                )
            )
    report.events.sort(key=lambda item: item.at)
    report.lines.sort(key=lambda item: item.at)
    return report


def _own_messages(events: Iterable[Mapping[str, Any]]) -> list[str]:
    found = []
    for event in events:
        raw = event.get("attributes")
        error = event.get("error")
        for holder in (raw, error):
            message = holder.get("message") if isinstance(holder, Mapping) else None
            if isinstance(message, str) and message:
                found.append(message.splitlines()[0][:120])
    return found


# A run that has said nothing for this long is over, whatever it last said.
_QUIET = timedelta(minutes=15)


def ensure_report(
    root: Path,
    run_id: str,
    events: list[dict[str, Any]],
    *,
    backend: object | None,
    project_name: str | None,
    finished: bool,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return the run's events with its service activity, reading it if not yet kept.

    A run that is over is read once and the result kept: it finished, the
    container it ran in went down, or it has been quiet too long to still be
    going. A run still going is read afresh each time, since its window is
    still growing.
    """
    if any(event.get("event") == SWEEP for event in events):
        return events
    times = sorted(t for t in (journal.event_time(event) for event in events) if t)
    ends = sorted(str(event.get("ended_at") or event.get("observed_at") or "") for event in events)
    start = _parse(times[0]) if times else None
    last = _parse(ends[-1]) if ends else None
    if backend is None or not project_name or start is None or last is None:
        return events
    current = now or datetime.now(UTC)
    quiet = current - last > _QUIET
    end = last if finished else min(current, last + _QUIET)
    report = read_activity(
        backend,
        project_name,
        start=start,
        end=end,
        run_hosts=journal.run_hosts(root, run_id),
        own_messages=_own_messages(events),
        root=root,
    )
    if not report.swept:
        return events
    over = finished or quiet or any(event.ran_the_run for event in report.went_down)
    if over:
        write_report(root, run_id, report)
        return journal.run_events(root, run_id)
    return [*events, *(json.loads(payload) for payload in _payloads(run_id, report))]


def _project() -> tuple[object, str] | None:
    """The project's container runtime and name, or None where there is none."""
    from phlo.infrastructure.container_backend import select_project_container_backend
    from phlo.infrastructure.utils import get_project_name

    try:
        return select_project_container_backend(), get_project_name()
    except Exception:  # noqa: BLE001  # reason: a run can always be read without a runtime
        return None


def run_events(root: Path, run_id: str, *, finished: bool | None = None) -> list[dict[str, Any]]:
    """A run's events, with what the services did during it.

    ``finished`` says the run is known to be over; left out, the run's own
    verdict decides.
    """
    events = journal.run_events(root, run_id)
    recorder.ensure_running()
    if not events or any(event.get("event") == SWEEP for event in events):
        return events
    project = _project()
    if project is None:
        return events
    if finished is None:
        finished = any(event.get("event") == "pipeline.run" for event in events)
    return ensure_report(
        root, run_id, events, backend=project[0], project_name=project[1], finished=finished
    )


def recorded_run_events(root: Path, run_id: str) -> list[dict[str, Any]]:
    """A run's events with what the recorder kept about its services; asks no runtime."""
    events = journal.run_events(root, run_id)
    if not events or any(event.get("event") == SWEEP for event in events):
        return events
    times = sorted(t for t in (journal.event_time(event) for event in events) if t)
    ends = sorted(str(event.get("ended_at") or event.get("observed_at") or "") for event in events)
    start, end = (_parse(times[0]) if times else None), (_parse(ends[-1]) if ends else None)
    if start is None or end is None:
        return events
    report = read_activity(
        None, "", start=start, end=end, run_hosts=journal.run_hosts(root, run_id), root=root
    )
    if not report.swept:
        return events
    return [*events, *(json.loads(payload) for payload in _payloads(run_id, report))]


def window_report(start: datetime, end: datetime) -> ServiceReport:
    """What the services did between two moments, for a command that left no run."""
    project = _project()
    if project is None:
        return ServiceReport()
    return read_activity(project[0], project[1], start=start, end=end, root=journal.journal_root())
