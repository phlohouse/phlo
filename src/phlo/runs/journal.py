"""Run journal: the events of every run, kept as files in the project.

Files are laid out as
``.phlo/runs/journal/<YYYY-MM-DD>/<session>-<host>-<pid>.jsonl``.

One line is one event, in the same canonical form the observer receives.
Each process appends to a file of its own, so concurrent steps never share a
file handle and a reader can follow a file while it is written. Whole days
are deleted once they are older than the retention period.

The writer is a drain for the telemetry runtime (see :mod:`phlo.telemetry`),
so the journal holds exactly what an observer would be sent. It never raises
into the work it records: a journal that cannot be written is skipped.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from phlo.config.env import resolve_project_root
from phlo.logging_context import get_logger
from phlo.runs.code_version import CodeVersion, from_attributes

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

DEFAULT_RETENTION_DAYS = 14
_SAFE = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"


def journal_root(project_root: Path | str | None = None) -> Path | None:
    """The journal directory of a project, or None outside a project.

    A directory without ``.phlo`` is not a phlo project, and nothing is
    written there.
    """
    try:
        phlo_dir = resolve_project_root(project_root) / ".phlo"
    except (OSError, ValueError):
        return None
    if not phlo_dir.is_dir():
        return None
    return phlo_dir / "runs" / "journal"


def _safe(value: str, fallback: str) -> str:
    cleaned = "".join(ch if ch in _SAFE else "_" for ch in value)[:48]
    return cleaned or fallback


def _day(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d")


def stamp(moment: datetime) -> str:
    """A moment as the journal writes it, so that stamps sort and compare as text."""
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def prune(root: Path, *, keep_days: int, now: datetime | None = None) -> list[str]:
    """Delete whole journal days older than ``keep_days``. Returns what went."""
    cutoff = _day((now or datetime.now(UTC)) - timedelta(days=keep_days))
    removed: list[str] = []
    try:
        days = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return removed
    for day in days:
        if len(day.name) == 10 and day.name < cutoff:
            shutil.rmtree(day, ignore_errors=True)
            removed.append(day.name)
    return removed


def make_dir(path: Path) -> None:
    """Create a journal directory owned by whoever owns the project.

    Service containers often run as root while one-off commands run as the
    host user. A directory left owned by root would lock that user out of
    their own journal, so each new directory takes its parent's owner. Only
    root can change an owner; for anyone else the directory is already theirs.
    """
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        with contextlib.suppress(OSError, AttributeError):
            owner = directory.parent.stat()
            os.chown(directory, owner.st_uid, owner.st_gid)


class RunJournalDrain:
    """Telemetry drain appending each event to this process's journal file."""

    name = "journal"
    is_remote = False

    def __init__(
        self,
        root: Path,
        *,
        session: str | None = None,
        keep_days: int = DEFAULT_RETENTION_DAYS,
    ) -> None:
        self.root = root
        self._session = _safe(session or "run", "run")
        self._host = _safe(socket.gethostname(), "host")
        self._lock = threading.Lock()
        self._day: str | None = None
        self._fh: Any = None
        self._pid: int | None = None
        self._broken = False
        self._cut_off = False
        try:
            make_dir(root)
            prune(root, keep_days=keep_days)
        except OSError:
            self._broken = True

    def _handle(self) -> Any:
        """The open file for today and this process, reopened after a fork."""
        today = _day(datetime.now(UTC))
        pid = os.getpid()
        if self._fh is not None and self._day == today and self._pid == pid:
            return self._fh
        if self._fh is not None and self._pid == pid:
            self._fh.close()
        directory = self.root / today
        make_dir(directory)
        self._fh = (directory / f"{self._session}-{self._host}-{pid}.jsonl").open("ab")
        self._day = today
        self._pid = pid
        return self._fh

    def _append(self, payloads: Sequence[bytes]) -> None:
        if self._broken or not payloads:
            return
        with self._lock:
            problem = self._write(payloads)
            news, self._cut_off = problem is not None and not self._cut_off, problem is not None
        if news:
            # Said once, and not while holding the lock: a log line is an event too.
            logger.warning("run_journal_not_written", error=str(problem))

    def _write(self, payloads: Sequence[bytes]) -> OSError | None:
        """Write whole lines. A journal that cannot be written must not fail the run.

        The next events try again: a full disk may have room by then.
        """
        try:
            handle = self._handle()
            if self._cut_off:
                # The last line may have been written in part.
                handle.write(b"\n")
            for payload in payloads:
                handle.write(payload if payload.endswith(b"\n") else payload + b"\n")
            # Flushed per batch so a reader following the file sees a
            # step while it is still running.
            handle.flush()
        except OSError as exc:
            if self._fh is not None:
                with contextlib.suppress(OSError):
                    self._fh.close()
            self._fh = None
            return exc
        return None

    def emit_batch(self, events: Sequence[Any]) -> None:
        """Append each event as one line."""
        self._append([event.payload for event in events])

    def emit_raw(self, payloads: Sequence[bytes]) -> None:
        """Append already-serialized events."""
        self._append(list(payloads))

    def flush(self) -> None:
        """Flush buffered writes."""
        with self._lock:
            if self._fh is not None and self._pid == os.getpid():
                with contextlib.suppress(OSError, ValueError):
                    self._fh.flush()

    def close(self) -> None:
        """Close the file; later events reopen it."""
        with self._lock:
            if self._fh is not None and self._pid == os.getpid():
                with contextlib.suppress(OSError, ValueError):
                    self._fh.close()
            self._fh = None


# -- reading -------------------------------------------------------------------


def files(root: Path, *, since_day: str | None = None, session: str | None = None) -> list[Path]:
    """Journal files, oldest first."""
    try:
        days = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return []
    prefix = f"{_safe(session, 'run')}-" if session else None
    found: list[Path] = []
    for day in days:
        if since_day is not None and day.name < since_day:
            continue
        try:
            names = sorted(p for p in day.iterdir() if p.suffix == ".jsonl")
        except OSError:
            continue
        found.extend(p for p in names if prefix is None or p.name.startswith(prefix))
    return found


def parse_line(line: bytes) -> dict[str, Any] | None:
    """One line of a journal file as an event, or None when it is not one."""
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def iter_events(
    root: Path,
    *,
    contains: str | None = None,
    since: datetime | None = None,
    session: str | None = None,
    within: Iterable[Path] | None = None,
) -> Iterator[dict[str, Any]]:
    """Every journal event, oldest file first.

    ``contains`` skips lines without that text before parsing them, which is
    what makes looking up one run cheap.
    """
    needle = contains.encode() if contains else None
    since_day = _day(since - timedelta(days=1)) if since else None
    chosen = files(root, since_day=since_day, session=session) if within is None else sorted(within)
    for path in chosen:
        try:
            with path.open("rb") as handle:
                for line in handle:
                    if needle is not None and needle not in line:
                        continue
                    event = parse_line(line)
                    if event is not None:
                        yield event
        except OSError:
            continue


def run_hosts(root: Path, run_id: str) -> set[str]:
    """The machines (for a service, its container) whose processes wrote a run's events.

    A journal file is named ``<session>-<host>-<pid>.jsonl``, and none of the
    three parts holds a dash.
    """
    needle = run_id.encode()
    hosts: set[str] = set()
    for path in files(root):
        parts = path.stem.split("-")
        if len(parts) != 3 or parts[0] == "services" or parts[1] in hosts:
            continue
        try:
            with path.open("rb") as handle:
                if any(needle in line for line in handle):
                    hosts.add(parts[1])
        except OSError:
            continue
    return hosts


def event_run_id(event: Mapping[str, Any]) -> str | None:
    """The run an event belongs to."""
    correlation = event.get("correlation")
    run_id = correlation.get("run_id") if isinstance(correlation, Mapping) else None
    return str(run_id) if run_id else None


def event_time(event: Mapping[str, Any]) -> str:
    """Sortable time of an event: when it started, else when it was seen."""
    return str(event.get("started_at") or event.get("observed_at") or "")


def run_events(
    root: Path, run_id: str, *, within: Iterable[Path] | None = None
) -> list[dict[str, Any]]:
    """All events of one run, in time order.

    ``within`` names the journal files that hold it, when that is known.
    """
    events = [
        e for e in iter_events(root, contains=run_id, within=within) if event_run_id(e) == run_id
    ]
    events.sort(key=lambda e: (event_time(e), str(e.get("event_id") or "")))
    return events


@dataclass
class RunSummary:
    """One line about a run, for lists and for resolving short ids."""

    run_id: str
    started_at: str = ""
    ended_at: str = ""
    assets: list[str] = field(default_factory=list)
    partition: str | None = None
    failed: bool = False
    finished: bool = False
    cancelled: bool = False
    # Without a word for so long that a failed step is taken as its end.
    silent: bool = False
    # Whether the run itself, or what ran it, said how it ended.
    has_verdict: bool = False
    # The command that carries on with it, when nothing works on it any more.
    carry_on: str = ""
    errors: int = 0
    events: int = 0
    private: bool = False
    version: CodeVersion | None = None

    @property
    def status(self) -> str:
        """``cancelled``, ``failed``, ``interrupted``, ``ok`` or ``running``."""
        if self.cancelled:
            return "cancelled"
        if self.carry_on:
            return "interrupted"
        if self.failed and (self.finished or self.silent):
            return "failed"
        return "ok" if self.finished else "running"

    def to_dict(self) -> dict[str, Any]:
        """Plain-data form for ``--json``."""
        plain = {**self.__dict__, "status": self.status}
        del plain["version"], plain["silent"], plain["has_verdict"], plain["carry_on"]
        return {
            **plain,
            "code_version": self.version.mark if self.version else None,
            "code_version_name": self.version.name if self.version else None,
        }


# A run that gave no verdict is over once nothing in it is open and it has been
# quiet for this long: between two steps, a run is quiet for a moment too.
SETTLES_AFTER = timedelta(seconds=60)
# A run with open work is taken as over after this long without a word.
SILENT_AFTER = timedelta(minutes=15)


def quiet_for(ended_at: str, now: datetime | None = None) -> timedelta:
    """How long ago a run last wrote something."""
    try:
        last = datetime.fromisoformat(ended_at)
    except ValueError:
        return timedelta(0)
    return (now or datetime.now(UTC)) - last


def is_operation(event: Mapping[str, Any]) -> bool:
    """An operation owns its span: it has a duration, or it is a step or stage."""
    if event.get("event") in {"pipeline.step", "pipeline.stage"}:
        return True
    return event.get("duration_ms") is not None and event.get("event") != "application.log"


def _note_span(open_spans: dict[str, set[str]], event: Mapping[str, Any], run_id: str) -> None:
    """Keep which work of a run has begun and not reported a result."""
    span = (event.get("correlation") or {}).get("span_id")
    if event.get("event") == "work.started":
        open_spans.setdefault(run_id, set()).add(str(span))
    elif span and is_operation(event):
        open_spans.setdefault(run_id, set()).discard(str(span))


_DOWN = {"out_of_memory", "killed", "died"}
_STEP_EVENTS = {"pipeline.step", "pipeline.run"}
# Only work that started a step or recorded a pipeline step, stage or verdict
# is a run. Other ids also correlate
# events: write-audit-publish batches and logical runs, sensor ticks and an
# orchestrator's own housekeeping runs. Listed, they never ended (issue 1610).
_RUN_EVENTS = {"work.started", "pipeline.stage", *_STEP_EVENTS}


def worked(events: Iterable[Mapping[str, Any]]) -> bool:
    """Whether events that share an id are those of a run, and not only of something named by one."""
    return any(event.get("event") in _RUN_EVENTS for event in events)


# Says that a run builds on a private copy of the lakehouse (``phlo try``).
PRIVATE_RUN_EVENT = "run.private"
_RECEIPT_EVENTS = frozenset({"phlo.observation"})


def _note_event(summary: RunSummary, event: Mapping[str, Any]) -> Any:
    """Fold one event into a run's times, assets and counts; return its asset."""
    moment = event_time(event)
    summary.events += 1
    if moment and (not summary.started_at or moment < summary.started_at):
        summary.started_at = moment
    ended = str(event.get("ended_at") or event.get("observed_at") or moment)
    if ended > summary.ended_at:
        summary.ended_at = ended
    correlation = event.get("correlation") or {}
    asset = correlation.get("asset_key")
    # Stage receipts (a table store's publish observation) are keyed by the
    # table they wrote, not by an asset of the run.
    receipt = event.get("event") in _RECEIPT_EVENTS
    attributes = event.get("attributes") or {}
    together = attributes.get("assets") if event.get("event") == "pipeline.step" else None
    # A step that built several assets together names them all.
    names = together if isinstance(together, list) else [] if receipt else [asset]
    for name in names:
        if name and str(name) not in summary.assets:
            summary.assets.append(str(name))
    if correlation.get("partition_key") and summary.partition is None:
        summary.partition = str(correlation["partition_key"])
    # A run carried on by another process may end on a newer version: the last one counts.
    summary.version = from_attributes(attributes) or summary.version
    if event.get("severity") in {"error", "critical"}:
        summary.errors += 1
    return asset


def _note_lost(runs: Mapping[str, RunSummary], lost: Mapping[str, set[str]]) -> None:
    """Mark runs whose container went down before they gave a verdict as failed."""
    for run_id, actions in lost.items():
        summary = runs.get(run_id)
        if summary is None:
            continue
        if "out_of_memory" in actions or (not summary.finished and actions & _DOWN):
            summary.failed = summary.silent = True


def list_runs(
    root: Path, *, since: datetime | None = None, private: bool = False
) -> list[RunSummary]:
    """Runs in the journal, newest first.

    A run on a private copy says nothing about the live tables, so it is left
    out of their history unless ``private`` asks for it.
    """
    runs: dict[str, RunSummary] = {}
    last_step_failed: dict[tuple[str, str], bool] = {}
    lost: dict[str, set[str]] = {}
    verdicts: set[str] = set()
    worked: set[str] = set()
    on_a_copy: set[str] = set()
    stepped: set[str] = set()
    open_spans: dict[str, set[str]] = {}
    for event in iter_events(root, since=since):
        run_id = event_run_id(event)
        if run_id is None:
            continue
        if str(event.get("event") or "").startswith("service."):
            # What the services did is added to a run afterwards; it is not
            # part of when the run happened or how many events it wrote.
            attributes = event.get("attributes") or {}
            if event.get("event") == "service.event" and attributes.get("ran_the_run"):
                lost.setdefault(run_id, set()).add(str(attributes.get("action")))
            continue
        name = event.get("event")
        if name == PRIVATE_RUN_EVENT:
            on_a_copy.add(run_id)
            continue
        if name == "pipeline.run" and run_id in verdicts:
            # The run's own process notes its result as it ends and the
            # orchestrator's sensor reports it again later: count it once.
            continue
        if name in _RUN_EVENTS:
            worked.add(run_id)
        summary = runs.setdefault(run_id, RunSummary(run_id=run_id))
        asset = _note_event(summary, event)
        _note_span(open_spans, event, run_id)
        if name in _STEP_EVENTS:
            failed = event.get("outcome") == "failure"
            if name == "pipeline.run":
                verdicts.add(run_id)
                summary.finished = True
                summary.failed = failed
                summary.cancelled = event.get("outcome") == "cancelled"
            else:
                # A step that failed and then passed on a retry did not fail.
                attributes = event.get("attributes") or {}
                step = str(asset or attributes.get("step") or attributes.get("dagster_op") or "")
                last_step_failed[(run_id, step)] = failed
                stepped.add(run_id)
    for (run_id, _step), failed in last_step_failed.items():
        if failed:
            runs[run_id].failed = True
    for run_id in verdicts:
        runs[run_id].has_verdict = True
    now = datetime.now(UTC)
    for run_id in runs.keys() - verdicts:
        quiet = quiet_for(runs[run_id].ended_at, now)
        runs[run_id].silent = quiet >= SILENT_AFTER
        runs[run_id].finished = (
            run_id in stepped and not open_spans.get(run_id) and quiet >= SETTLES_AFTER
        )
    _note_lost(runs, {key: value for key, value in lost.items() if key not in verdicts})
    for run_id in on_a_copy & runs.keys():
        runs[run_id].private = True
    return sorted(
        (run for run in runs.values() if run.run_id in worked and (private or not run.private)),
        key=lambda r: r.started_at,
        reverse=True,
    )


def short_run_id(run_id: str) -> str:
    """Eight characters that name a run in lists and hints.

    Most ids (Dagster's UUIDs) shorten to their first eight characters. Ids
    shaped ``<kind>__<detail>``, as Airflow names its runs (``manual__<time>``,
    ``scheduled__<time>``, behind ``<dag>~`` since two DAGs can use one name), all start alike, so they shorten to the start of
    their hash instead and each still names one run.
    """
    if not _KIND_PREFIXED_ID.match(run_id):
        return run_id[:8]
    return hashlib.sha1(run_id.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]


_KIND_PREFIXED_ID = re.compile(r"(?:[^~]+~)?[a-z_]+__\S")


def resolve_run(root: Path, reference: str) -> RunSummary | None:
    """Find a run by full id, unique prefix, ``last`` or ``last-failed``.

    Only an id finds a run on a private copy.
    """
    everything = list_runs(root, private=True)
    runs = [run for run in everything if not run.private]
    if reference in {"last", "latest"}:
        return runs[0] if runs else None
    if reference in {"last-failed", "failed"}:
        return next((run for run in runs if run.failed), None)
    matches = [
        run
        for run in everything
        if run.run_id.startswith(reference) or short_run_id(run.run_id).startswith(reference)
    ]
    if len(matches) == 1:
        return matches[0]
    exact = [run for run in matches if run.run_id == reference]
    return exact[0] if exact else None


def none_like(reference: str) -> str | None:
    """What it means that ``last`` or ``last-failed`` finds no run; None for any other name."""
    if reference in {"last", "latest"}:
        return "no run is recorded yet"
    return "no recorded run has failed" if reference in {"last-failed", "failed"} else None


def follow(
    root: Path,
    *,
    session: str | None,
    stop: Callable[[], bool],
    poll_seconds: float = 0.2,
    from_now: bool = False,
    beat_seconds: float | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield a session's events as they are written, until ``stop()`` is true.

    One more pass runs after ``stop()`` so the last lines are not missed.
    With no session every process's events are followed. ``from_now`` skips
    what is already written. ``beat_seconds`` yields an empty event whenever
    that long passes, so a caller can do periodic work while nothing happens.
    """
    offsets: dict[Path, int] = {}
    since_day = _day(datetime.now(UTC) - timedelta(days=1))
    if from_now:
        for path in files(root, since_day=since_day, session=session):
            with contextlib.suppress(OSError):
                offsets[path] = path.stat().st_size
    final = False
    last_beat = time.monotonic()
    while True:
        if beat_seconds is not None and time.monotonic() - last_beat >= beat_seconds:
            last_beat = time.monotonic()
            yield {}
        for path in files(root, since_day=since_day, session=session):
            try:
                with path.open("rb") as handle:
                    handle.seek(offsets.get(path, 0))
                    while True:
                        line = handle.readline()
                        if not line.endswith(b"\n"):
                            break
                        offsets[path] = handle.tell()
                        event = parse_line(line)
                        if event is not None:
                            yield event
            except OSError:
                continue
        if final:
            return
        if stop():
            final = True
            continue
        time.sleep(poll_seconds)
