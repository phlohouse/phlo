"""Everything the lakehouse wrote, with what is unusual picked out.

Hundreds of loads and a dozen services write thousands of lines an hour, most
of them the same few over and over. Lines that say the same thing are counted
instead of repeated, and what is not as it usually is comes first.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from itertools import accumulate
from os import SEEK_END
from pathlib import Path
from typing import Annotated, Literal

from anyio.to_thread import run_sync
from fastapi import APIRouter, Query, Request
from phlo.domains import same_domain
from phlo.exceptions import redact_sensitive_text
from phlo.plugins.compose.native import read_native_state
from phlo.runs import journal, normal, now, recorder
from phlo.runs.causes import template
from phlo.runs.lines import Level, LoggedLine
from pydantic import AwareDatetime, Field

from phlo_api.activity import (
    Scene,
    domain_order,
    failure_reasons,
    journal_root,
    moment_of,
    read_scene,
)
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _target
from phlo_api.kept import Kept
from phlo_api.run_history import journal_index
from phlo_api.v1_contract import Environment, EnvironmentTarget, WireModel

router = APIRouter(tags=["v1 activity"])


class LogEntry(WireModel):
    """Lines that say the same thing, shown once."""

    at: AwareDatetime
    first_at: AwareDatetime
    level: Literal["debug", "info", "warning", "error"]
    # Whether runs or a service wrote it.
    origin: Literal["run", "service"]
    source: str
    source_count: int = Field(ge=1)
    text: str
    count: int = Field(ge=1)
    run_id: str | None
    domains: list[str]
    # False when the line does not say when it was written, so that ``at`` is a guess: that
    # of the last line above it with a date, or of the next one below.
    dated: bool = True


class UnusualEntry(WireModel):
    at: AwareDatetime
    # failed, error, changed, silent, stopped, new, down, restarted or unhealthy.
    kind: str
    subject: str
    text: str
    count: int = Field(ge=1)
    run_id: str | None = None
    # Whether the line says when it was written. Otherwise ``at`` is the closest moment known.
    dated: bool = True
    reason_id: str | None = None
    # What a failure stopped: a few of the tables, and how many there are.
    tables: list[str] = Field(default_factory=list)
    table_count: int = Field(default=0, ge=0)
    # Those of them that are exported files, and not tables.
    file_count: int = Field(default=0, ge=0)
    domains: list[str]


class LogBucket(WireModel):
    lines: int = Field(ge=0)
    errors: int = Field(ge=0)
    warnings: int = Field(ge=0)


class ActivityLogs(WireModel):
    env: Environment
    observed_at: AwareDatetime
    since: AwareDatetime
    bucket_seconds: int = Field(ge=1)
    buckets: list[LogBucket]
    lines: int = Field(ge=0)
    unusual: list[UnusualEntry]
    entries: list[LogEntry]
    entry_count: int = Field(ge=0)
    services: list[str]
    domains: list[str]
    # Services watched for less than an hour, whose ordinary lines are not known yet.
    learning: list[str]
    # The last lines of the file that the asked-for service writes, where nothing learns its lines.
    file_lines: list[str]


_LOG_BUCKETS = 48
_ENTRIES = 200
_views: Kept[now.View] = Kept(fresh=30, kept=600)


_FILE_BYTES = 256 * 1024
_DATED = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:[.,]\d+)?\s*(Z|UTC\b|[+-]\d{2}:?\d{2})?"
)
_TRACEBACK = "Traceback (most recent call last):"
_LEVELS: Mapping[str, Literal["info", "warning", "error"]] = {"error": "error", "warn": "warning"}


def _file_lines(root: Path, service: str) -> list[str]:
    """The newest lines of a service that runs as a process. Many of them have no time."""
    try:
        with (root / ".phlo" / "native-logs" / f"{service}.log").open("rb") as file:
            start = max(file.seek(0, SEEK_END) - _FILE_BYTES, 0)
            file.seek(start)
            lines = file.read().decode(errors="replace").splitlines()
    except FileNotFoundError:
        return []
    # The first line is cut when the reading began in the middle of the file.
    whole = lines[1:] if start else lines
    return [redact_sensitive_text(line) for line in whole if line.strip()]


def _written_at(line: str) -> datetime | None:
    """When a line says that it was written. Without a zone it is this computer's time."""
    found = _DATED.match(line)
    if found is None:
        return None
    zone = "+00:00" if found[3] in ("Z", "UTC") else found[3] or ""
    try:
        return datetime.fromisoformat(f"{found[1]}T{found[2]}{zone}").astimezone(UTC)
    except ValueError:
        return None


def _with_reasons(lines: Sequence[str]) -> Iterator[tuple[int, str]]:
    """Each line with its number. The start of a traceback is given as the error it ends with."""
    for number, line in enumerate(lines):
        if _DATED.sub("", line, count=1).lstrip().startswith(_TRACEBACK):
            line = next((after for after in lines[number + 1 :] if not after[0].isspace()), line)
            line = f"ERROR {line}"
        yield number, line


def _times(
    root: Path, service: str, lines: Sequence[str]
) -> list[tuple[datetime | None, datetime]]:
    """Between which moments each line was written; the same one twice when it says so itself."""
    try:
        file = root / ".phlo" / "native-logs" / f"{service}.log"
        last = datetime.fromtimestamp(file.stat().st_mtime, UTC)
    except FileNotFoundError:
        last = datetime.now(UTC)
    said = [_written_at(line) for line in lines]
    after = list(accumulate(said, lambda before, at: at or before))
    until = list(accumulate(reversed(said), lambda later, at: at or later, initial=last))[1:]
    return list(zip(after, reversed(until), strict=True))


def _file_problems(root: Path, service: str, since: datetime) -> list[LogEntry]:
    """Each kind of warning and error in a process's file."""
    lines = _file_lines(root, service)
    times = _times(root, service, lines)
    found: dict[tuple[str, str], LogEntry] = {}
    for number, line in _with_reasons(lines):
        shape, readable, level = normal.reduce(line)
        after, until = times[number]
        if level is None or until < since:
            continue
        at = after if after is not None and after >= since else until
        seen = found.get((shape, level))
        found[shape, level] = LogEntry(
            at=at,
            first_at=seen.first_at if seen else at,
            level=_LEVELS[level],
            origin="service",
            source=service,
            source_count=1,
            text=readable,
            count=seen.count + 1 if seen else 1,
            run_id=None,
            domains=[],
            dated=_written_at(lines[number]) is not None,
        )
    return list(found.values())


def _own_services(target: EnvironmentTarget, root: Path) -> bool:
    """Whether the services the project's recorder watches are this environment's."""
    recorded = recorder.recorded_services(root)
    return not (target.compose_project and recorded and recorded[0] != target.compose_project)


def _service_entries(learned: normal.Normal, since: datetime) -> list[LogEntry]:
    """Each kind of line a service wrote since ``since``."""
    floor = journal.stamp(since)
    found = []
    for seen in learned.templates.values():
        last, first = moment_of(seen.last), moment_of(seen.first)
        if last is None or first is None or seen.last < floor or seen.part:
            continue
        found.append(
            LogEntry(
                at=last,
                first_at=first,
                level=_LEVELS.get(seen.level or "", "info"),
                origin="service",
                source=learned.service,
                source_count=1,
                text=seen.sample,
                count=max(seen.count, 1),
                run_id=None,
                domains=[],
            )
        )
    return found


def _line_entries(lines: Sequence[LoggedLine], domain: Callable[[str], str]) -> list[LogEntry]:
    """What runs wrote, with lines that say the same thing counted instead of repeated."""
    groups: dict[tuple[Level, str], list[LoggedLine]] = defaultdict(list)
    for line in lines:
        groups[line.level, template(line.text, [line.source])].append(line)
    found = []
    for (level, _), said in groups.items():
        last = said[-1]
        sources = {line.source for line in said}
        at, first = moment_of(last.at), moment_of(said[0].at)
        if at is None or first is None:
            continue
        found.append(
            LogEntry(
                at=at,
                first_at=first,
                level=level,
                origin="run",
                source=last.source,
                source_count=len(sources),
                text=last.text,
                count=len(said),
                run_id=last.run_id,
                domains=sorted({domain(source) for source in sources}, key=domain_order),
            )
        )
    return found


def _survived(scene: Scene, lines: Sequence[LoggedLine]) -> list[LogEntry]:
    """Errors that runs wrote and still worked. Those of a failed run are told with its reason."""
    worked = {seen.run.run_id for seen in scene.runs if seen.state == "worked"}
    wrong = [line for line in lines if line.level == "error" and line.run_id in worked]
    return _line_entries(wrong, scene.domain)


def _of_processes(said: _Said) -> list[LogEntry]:
    """Errors of services that run as processes, as nothing learns what those usually write."""
    return [
        entry
        for entry in said.services
        if entry.level == "error" and entry.source in said.processes
    ]


def _as_unusual(entries: Sequence[LogEntry]) -> list[UnusualEntry]:
    return [
        UnusualEntry(
            at=entry.at,
            kind="error",
            subject=entry.source,
            text=entry.text,
            count=entry.count,
            run_id=entry.run_id,
            dated=entry.dated,
            domains=entry.domains,
        )
        for entry in entries
    ]


def _unusual(scene: Scene, view: now.View | None, said: _Said) -> list[UnusualEntry]:
    """What went wrong or is not as it usually is: each failure reason once, then the rest."""
    found = [
        UnusualEntry(
            at=reason.last_failed_at,
            kind="failed",
            subject=reason.title,
            text=reason.detail.splitlines()[0] if reason.detail else reason.title,
            count=reason.run_count,
            run_id=reason.latest_run_id,
            reason_id=reason.id,
            tables=reason.affected,
            table_count=sum(item.count for item in reason.domains),
            file_count=sum(item.files for item in reason.domains),
            domains=[item.domain for item in reason.domains],
        )
        for reason, _ in failure_reasons(scene)
    ]
    found += _as_unusual([*_survived(scene, said.lines), *_of_processes(said)])
    runs = {seen.run.run_id: seen for seen in scene.runs}
    for item in view.unusual if view is not None else ():
        # A run of another environment is not shown.
        if item.run_id and item.run_id not in runs:
            continue
        at = moment_of(item.at)
        if at is None:
            continue
        seen = runs.get(item.run_id)
        found.append(
            UnusualEntry(
                at=at,
                kind=item.kind,
                subject=item.subject,
                text=item.text,
                count=1,
                run_id=item.run_id or None,
                domains=scene.domains(seen.tables) if seen else [],
            )
        )
    return sorted(found, key=lambda entry: entry.at, reverse=True)


@dataclass(frozen=True, slots=True)
class _Said:
    """What was written in one stretch of time."""

    lines: list[LoggedLine]
    services: list[LogEntry]
    # How many lines each service wrote, by the time it wrote them.
    written: dict[str, Counter[datetime]]
    # Services that run as processes. Nothing learns what they write, so their files are read.
    processes: Sequence[str] = ()


def _narrowed(
    said: _Said,
    scene: Scene,
    *,
    needle: str,
    domain: str | None,
    service: str | None,
    problems: bool,
) -> _Said:
    """Only what was asked for, so that every count is about the lines that are shown."""

    def wanted(line: LoggedLine | LogEntry) -> bool:
        return _has(needle, line) and (not problems or line.level in {"error", "warning"})

    lines = [
        line
        for line in said.lines
        if not service and (not domain or scene.is_in(domain, [line.source])) and wanted(line)
    ]
    services = [
        entry
        for entry in said.services
        if not domain and service in {None, "", entry.source} and wanted(entry)
    ]
    if not needle and not problems:
        asked = {entry.source for entry in services}
        written = {name: count for name, count in said.written.items() if name in asked}
    else:
        # Of each kind of line that a service writes, only the time of the last one is kept.
        written = {}
        for entry in services:
            written.setdefault(entry.source, Counter())[entry.at] += entry.count
    return _Said(lines, services, written, said.processes)


def _read_said(root: Path, target: EnvironmentTarget, scene: Scene) -> _Said:
    runs = {seen.run.run_id for seen in scene.runs}
    lines = [
        line
        for line in journal_index(root).lines(scene.since)
        if line.run_id in runs and line.level != "debug"
    ]
    if not _own_services(target, root):
        return _Said(lines, [], {})
    entries: list[LogEntry] = []
    written: dict[str, Counter[datetime]] = defaultdict(Counter)
    for name in normal.known_services(root):
        learned = normal.load(root, name)
        entries += _service_entries(learned, scene.since)
        for stamp, count in learned.buckets.items():
            moment = moment_of(f"{stamp}:00Z")
            if moment is not None and moment >= scene.since:
                written[name][moment] += count
    learned_of = {entry.source for entry in entries}
    processes = sorted(set(read_native_state(project_root())) - learned_of)
    for name in processes:
        entries += _file_problems(project_root(), name, scene.since)
    return _Said(lines, entries, written, processes)


async def _view(root: Path, hours: int) -> now.View:
    """What is not as it usually is. Comparing with every earlier run takes a moment."""

    async def read() -> now.View:
        return await run_sync(
            partial(now.build_view, root, window=timedelta(hours=hours), failures=False)
        )

    return await _views.get((str(root), hours), read)


def _has(needle: str, line: LoggedLine | LogEntry) -> bool:
    return needle in line.text.lower() or needle in line.source.lower()


def _log_buckets(scene: Scene, said: _Said) -> list[LogBucket]:
    width = (scene.observed_at - scene.since) / _LOG_BUCKETS
    buckets = [LogBucket(lines=0, errors=0, warnings=0) for _ in range(_LOG_BUCKETS)]

    def bucket(moment: datetime) -> LogBucket:
        return buckets[min(max((moment - scene.since) // width, 0), _LOG_BUCKETS - 1)]

    for written in said.written.values():
        for moment, count in written.items():
            bucket(moment).lines += count
    for line in said.lines:
        moment = moment_of(line.at)
        if moment is not None:
            into = bucket(moment)
            into.lines += 1
            into.errors += line.level == "error"
            into.warnings += line.level == "warning"
    return buckets


@router.get("/run-activity/logs", response_model=ActivityLogs)
async def v1_activity_logs(
    request: Request,
    env: Environment = Query(),
    hours: Annotated[int, Query(ge=1, le=72)] = 24,
    q: Annotated[str | None, Query(max_length=512)] = None,
    domain: Annotated[str | None, Query(max_length=512)] = None,
    service: Annotated[str | None, Query(max_length=200)] = None,
    level: Literal["problems", "info"] = "info",
    limit: Annotated[int, Query(ge=1, le=1000)] = _ENTRIES,
) -> ActivityLogs:
    """What every run and service said, with what is unusual picked out."""
    allowed = frozenset({"env", "hours", "q", "domain", "service", "level", "limit"})
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, hours, allowed)
    said = _Said([], [], {})
    view: now.View | None = None
    if (root := journal_root()) is not None:
        said, view = await asyncio.gather(
            run_sync(_read_said, root, target, scene), _view(root, hours)
        )
        if not _own_services(target, root):
            view = replace(view, unusual=[i for i in view.unusual if i.run_id], learning=[])
    unusual = _unusual(scene, view, said)
    known = sorted({*(entry.source for entry in said.services), *said.processes})
    needle = q.strip().lower() if q else ""
    said = _narrowed(
        said, scene, needle=needle, domain=domain, service=service, problems=level == "problems"
    )
    entries = [*_line_entries(said.lines, scene.domain), *said.services]
    if needle:
        unusual = [
            item
            for item in unusual
            if needle in "\n".join([item.subject, item.text, *item.tables]).lower()
        ]
    if service:
        unusual = [item for item in unusual if item.subject == service]
    if domain:
        unusual = [
            item for item in unusual if any(same_domain(domain, its) for its in item.domains)
        ]
    entries.sort(key=lambda entry: entry.at, reverse=True)
    file_lines: list[str] = []
    # Only a name that the project started leads to a file.
    if service in said.processes and not needle and level != "problems":
        file_lines = (await run_sync(_file_lines, project_root(), service))[-limit:]
    # A file keeps no times, so there is nothing to draw over time.
    buckets = [] if file_lines else _log_buckets(scene, said)
    return ActivityLogs(
        env=env,
        observed_at=scene.observed_at,
        since=scene.since,
        bucket_seconds=hours * 3600 // _LOG_BUCKETS,
        buckets=buckets,
        lines=len(file_lines) or sum(bucket.lines for bucket in buckets),
        unusual=unusual,
        entries=entries[:limit],
        entry_count=len(entries),
        services=known,
        domains=sorted({table.domain for table in scene.tables.values()}, key=domain_order),
        learning=view.learning if view is not None else [],
        file_lines=file_lines,
    )
