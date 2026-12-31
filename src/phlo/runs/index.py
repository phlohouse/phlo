"""The recent runs of a project, kept up to date from its run journal.

Reading the journal from the start each time a page is drawn takes seconds
once a project has a few hundred tables. This index reads each journal file
once and after that only what was added to it. A run that is over is reduced
to what a page shows about it; its events are read again only when someone
opens it.

One index serves one process. It holds no locks on the journal and writes
nothing.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.runs import journal
from phlo.runs.causes import Reason, run_reasons
from phlo.runs.journal import SETTLES_AFTER, SILENT_AFTER
from phlo.runs.lines import LoggedLine, logged_line
from phlo.runs.tree import build_run_tree

_DAY = timedelta(days=1)
# The newest lines kept for searching; a busy lakehouse writes more than fits.
LINES_KEPT = 200_000


@dataclass(frozen=True, slots=True)
class TableResult:
    """How one table of a run went."""

    asset: str
    status: str
    duration_ms: float | None = None
    # How many rows it wrote, where the load said so.
    rows: int | None = None
    # Its checks in the run by name, and whether each passed.
    checks: Mapping[str, bool] = field(default_factory=dict)

    @property
    def checks_passed(self) -> int:
        return sum(self.checks.values())

    @property
    def checks_failed(self) -> int:
        return sum(not passed for passed in self.checks.values())


@dataclass(frozen=True, slots=True)
class RunRecord:
    """A run reduced to what lists and groupings show."""

    run_id: str
    status: str
    started_at: str
    ended_at: str
    duration_ms: float | None
    partition: str | None
    private: bool
    tables: tuple[TableResult, ...] = ()
    reasons: Mapping[str, Reason] = field(default_factory=dict)
    # The step or stage a run without a result is in, and since when.
    doing: str | None = None
    doing_since: str | None = None


@dataclass
class _File:
    offset: int = 0
    rest: bytes = b""


def _rows_written(events: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """The rows each table was given, from the last thing said about each."""
    found = {}
    for event in events:
        rows = (event.get("attributes") or {}).get("rows_out")
        asset = (event.get("correlation") or {}).get("asset_key")
        if event.get("event") == "asset.materialize" and asset and isinstance(rows, int):
            found[asset] = rows
    return found


def _checked(events: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, bool]]:
    """How the checks of each table went. One that ran again counts as it went last."""
    found: dict[str, dict[str, bool]] = {}
    for event in events:
        said = event.get("attributes") or {}
        asset = (event.get("correlation") or {}).get("asset_key")
        name, passed = said.get("check_name"), said.get("passed")
        if event.get("event") == "quality.check" and asset and name and isinstance(passed, bool):
            found.setdefault(asset, {})[name] = passed
    return found


def _quiet_steps(record: RunRecord, now: datetime) -> int:
    """How many of the silences that change a run's status have passed since it last wrote."""
    quiet = journal.quiet_for(record.ended_at or record.started_at, now)
    return sum(quiet >= limit for limit in (SETTLES_AFTER, SILENT_AFTER))


def record_of(run_id: str, events: Sequence[Mapping[str, Any]], now: datetime) -> RunRecord:
    """One run, reduced from its events."""
    tree = build_run_tree(run_id, events, now=now)
    rows, checked = _rows_written(events), _checked(events)
    tables = tuple(
        TableResult(
            asset,
            part.status,
            part.last.node.duration_ms,
            rows.get(asset),
            checks=checked.get(asset, {}),
        )
        for step in tree.steps
        for asset in step.assets
        # A step of a job that builds no table goes by its own name.
        if asset in tree.assets and (part := step.about(asset)) is not None
    )
    under_way = [] if tree.finished else tree.open_work()
    stages = [note for note in under_way if note.kind == "stage"]
    note = (stages or under_way)[-1] if under_way else None
    return RunRecord(
        run_id=run_id,
        status=tree.status,
        started_at=tree.started_at,
        ended_at=tree.ended_at,
        duration_ms=tree.duration_ms,
        partition=tree.partition,
        private=tree.private,
        tables=tables,
        reasons=run_reasons(tree) if tree.failed else {},
        doing=note.name if note else None,
        doing_since=note.at if note else None,
    )


class RunIndex:
    """Recent runs by id, read from the journal at ``root`` as it grows."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()
        self._files: dict[Path, _File] = {}
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._records: dict[str, RunRecord] = {}
        # Runs whose events were dropped once they had settled.
        self._settled: set[str] = set()
        # How quiet each run was when its record was made: silence ends a run too.
        self._quiet: dict[str, int] = {}
        # Which files hold each run, so opening one does not read them all.
        self._paths: dict[str, set[Path]] = {}
        self._lines: deque[LoggedLine] = deque(maxlen=LINES_KEPT)
        self._from: str | None = None

    def runs(self, since: datetime, *, now: datetime | None = None) -> dict[str, RunRecord]:
        """The runs with anything recorded since ``since``."""
        now = now or datetime.now(UTC)
        floor = journal.stamp(since)
        with self._lock:
            self._read((since - _DAY).astimezone(UTC).strftime("%Y-%m-%d"), now)
            return {
                run_id: record
                for run_id, record in self._records.items()
                if (record.ended_at or record.started_at) >= floor
            }

    def events(self, run_id: str) -> list[dict[str, Any]]:
        """Every event of one run, in time order."""
        with self._lock:
            within = set(self._paths.get(run_id, ()))
        return journal.run_events(self.root, run_id, within=within or None)

    def lines(self, since: datetime, *, now: datetime | None = None) -> list[LoggedLine]:
        """What runs have logged since ``since``, oldest first."""
        self.runs(since, now=now)
        floor = journal.stamp(since)
        with self._lock:
            return sorted(
                (line for line in self._lines if line.at >= floor), key=lambda line: line.at[:23]
            )

    def _read(self, since_day: str, now: datetime) -> None:
        if self._from is None or since_day < self._from:
            # Older days than were read so far: a run may span them, so start over.
            self._files.clear()
            self._events.clear()
            self._records.clear()
            self._settled.clear()
            self._quiet.clear()
            self._paths.clear()
            self._lines.clear()
            self._from = since_day
        touched: set[str] = set()
        reread: set[str] = set()
        present = journal.files(self.root, since_day=self._from)
        for path in present:
            for event in self._new_events(path):
                run_id = journal.event_run_id(event)
                if run_id is None:
                    continue
                self._paths.setdefault(run_id, set()).add(path)
                if (line := logged_line(event)) is not None:
                    self._lines.append(line)
                if run_id in self._settled:
                    reread.add(run_id)
                else:
                    self._events.setdefault(run_id, []).append(event)
                touched.add(run_id)
        for run_id in reread:
            # Something was added to a run that was over: read it whole, now
            # that every file with something of it is known.
            self._settled.discard(run_id)
            self._events[run_id] = journal.run_events(self.root, run_id, within=self._paths[run_id])
        for run_id, events in self._events.items():
            record = self._records.get(run_id)
            quiet = _quiet_steps(record, now) if record is not None else 0
            if run_id not in touched and quiet == self._quiet.get(run_id, 0):
                continue
            if journal.worked(events):
                record = self._records[run_id] = record_of(run_id, events, now)
                self._quiet[run_id] = _quiet_steps(record, now)
        self._settle(now)
        gone = self._files.keys() - set(present)
        for path in gone:
            del self._files[path]
        if gone:
            for paths in self._paths.values():
                paths -= gone

    def _new_events(self, path: Path) -> list[dict[str, Any]]:
        known = self._files.setdefault(path, _File())
        try:
            if path.stat().st_size == known.offset:
                return []
            with path.open("rb") as handle:
                handle.seek(known.offset)
                read = handle.read()
        except OSError:
            return []
        known.offset += len(read)
        lines = (known.rest + read).split(b"\n")
        # The last line may still be being written.
        known.rest = lines.pop()
        return [event for line in lines if line and (event := journal.parse_line(line)) is not None]

    def _settle(self, now: datetime) -> None:
        """Forget the events of runs that are over, and runs that never were."""
        floor, abandoned = journal.stamp(now - SILENT_AFTER), journal.stamp(now - _DAY)
        for run_id, events in list(self._events.items()):
            record = self._records.get(run_id)
            last = max(journal.event_time(event) for event in events)
            over = record is None or record.status != "running"
            if last < (floor if over else abandoned):
                del self._events[run_id]
                self._settled.add(run_id)
