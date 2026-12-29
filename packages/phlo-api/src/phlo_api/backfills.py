"""The runs of one backfill taken together, as the one job that someone asked for.

Loading two years of days is hundreds of runs. Listed one by one they hide
everything else and say nothing about how far the load is. An `Entry` is one
line of what the lakehouse has been doing: a run by itself, or a whole backfill.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cached_property

from phlo.orchestrators.backfill_stops import BackfillNote, read_note
from phlo.orchestrators.backfills import BackfillIdentity

from phlo_api.activity import (
    LISTED_TABLES,
    ActivityRun,
    BackfillProgress,
    RunState,
    Scene,
    SeenRun,
    load_of,
)
from phlo_api.api.operation_controls import project_root

# Between two runs of a command that starts them one by one, nothing runs for a moment.
_BETWEEN_RUNS = timedelta(minutes=10)
# A command that is told to stop cancels its run first.
_TO_STOP = timedelta(minutes=1)
# The pace is that of the latest ones, since the first can wait for a source to wake up.
_PACE_OF = 30
_PACE_AT_LEAST = 3


@dataclass(slots=True)
class Part:
    """One day or other partition of a backfill."""

    partition: str
    state: RunState
    # Its latest run first. None while it has none.
    runs: list[SeenRun] = field(default_factory=list)


def _together(states: Iterable[RunState]) -> RunState:
    """How something stands that several tables or runs make up."""
    found = set(states)
    if "running" in found:
        return "running"
    if "waiting" in found:
        return "waiting" if found == {"waiting"} else "running"
    for state in ("failed", "cancelled"):
        if state in found:
            return state
    return "worked"


def _outcomes(runs: Iterable[SeenRun]) -> dict[str, tuple[RunState, SeenRun]]:
    """How the latest try at each table went; a job without tables counts as one."""
    latest: dict[str, tuple[RunState, SeenRun]] = {}
    for seen in sorted(runs, key=lambda seen: seen.run.created_at):
        for asset in seen.tables or (seen.run.job_id,):
            latest[asset] = (load_of(seen.run, seen.record, asset), seen)
    return latest


def _days_between(whole: BackfillIdentity) -> list[str]:
    """Every day of it, when it is each day from the first to the last."""
    try:
        first, last = date.fromisoformat(whole.first or ""), date.fromisoformat(whole.last or "")
    except ValueError:
        return []
    count = (last - first).days + 1
    if count != whole.size:
        return []
    return [(first + timedelta(days=number)).isoformat() for number in range(count)]


@dataclass
class Entry:
    """A run by itself, or the runs of a backfill."""

    # The newest first.
    runs: list[SeenRun]
    whole: BackfillIdentity | None
    observed_at: datetime
    # Whether someone stopped the command that starts its runs, or it went on after that.
    note: BackfillNote = BackfillNote()

    @cached_property
    def id(self) -> str:
        return self.whole.id if self.whole else self.runs[0].run.run_id

    @cached_property
    def created_at(self) -> datetime:
        if self.whole and self.whole.started_at:
            return self.whole.started_at
        return min(seen.run.created_at for seen in self.runs)

    @cached_property
    def parts(self) -> list[Part]:
        """Its days, in order. Those without a run are listed where it is known which they are."""
        runs: dict[str, list[SeenRun]] = defaultdict(list)
        for seen in self.runs:
            if seen.partition:
                runs[seen.partition].append(seen)
        unknown = (
            [day for day in _days_between(self.whole) if day not in runs] if self.whole else []
        )
        parts = [
            Part(partition, _together(state for state, _ in _outcomes(its).values()), its)
            for partition, its in runs.items()
        ]
        return sorted(
            [*parts, *(Part(day, "waiting") for day in unknown)], key=lambda part: part.partition
        )

    @cached_property
    def rest(self) -> dict[str, tuple[RunState, SeenRun]]:
        """The tables that it builds once and not for each day."""
        return _outcomes(seen for seen in self.runs if not seen.partition)

    @cached_property
    def total(self) -> int:
        return max(self.whole.size or 0 if self.whole else 0, len(self.parts), 1)

    @cached_property
    def unstarted(self) -> int:
        """How many days have no run yet, because runs are started one after the other."""
        return self.total - sum(bool(part.runs) for part in self.parts)

    @cached_property
    def last_moment(self) -> datetime:
        return max(seen.moment for seen in self.runs)

    @cached_property
    def goes_on_regardless(self) -> bool:
        """Whether another day began well after it was stopped, so nothing listened to that."""
        stopped = self.note.stopped_at
        firsts = [
            min(seen.run.created_at for seen in part.runs) for part in self.parts if part.runs
        ]
        return stopped is not None and any(first - stopped > _TO_STOP for first in firsts)

    @cached_property
    def given_up(self) -> bool:
        """Whether nothing starts the days that have no run, such as after Ctrl-C."""
        if not self.unstarted:
            return False
        if self.note.stopped_at is not None and not self.goes_on_regardless:
            return True
        return not self.unfinished and self.observed_at - self.last_moment > _BETWEEN_RUNS

    @cached_property
    def stopping(self) -> bool:
        """Whether it was stopped, and what was running then is not over yet."""
        if not self.unfinished:
            return False
        if all(seen.run.status == "CANCELING" for seen in self.unfinished):
            return True
        stopped = self.note.stopped_at
        # A day that is tried again later has nothing to do with that.
        return stopped is not None and self.given_up and self.observed_at - stopped < _TO_STOP

    @cached_property
    def state(self) -> RunState:
        if self.whole is None:
            return self.runs[0].state
        states = {part.state for part in self.parts if part.runs}
        states |= {state for state, _ in self.rest.values()}
        if self.unstarted:
            states |= {"cancelled" if self.given_up else "waiting"}
        return _together(states)

    @cached_property
    def over(self) -> bool:
        return self.state not in {"running", "waiting"}

    @cached_property
    def current(self) -> SeenRun:
        """The run it is on. Once it is over, one that failed, or the latest one."""
        running = [seen for seen in self.runs if seen.state == "running"]
        if running:
            return min(running, key=lambda seen: seen.partition or "~")
        if self.whole is not None and self.over and self.failed:
            return self.failed[-1]
        # Those that were cancelled while they waited have nothing to show.
        begun = [seen for seen in self.runs if seen.run.started_at]
        return max(begun or self.runs, key=lambda seen: seen.moment)

    def progress(self) -> BackfillProgress | None:
        if self.whole is None:
            return None
        counts = Counter(part.state for part in self.parts)
        waiting = self.total - sum(counts.values()) + counts["waiting"]
        given_up = waiting if self.given_up else 0
        days = [part.partition for part in self.parts]
        on = [part.partition for part in self.parts if part.state == "running"]
        return BackfillProgress(
            id=self.id,
            first=self.whole.first or (days[0] if days else None),
            last=self.whole.last or (days[-1] if days else None),
            total=self.total,
            worked=counts["worked"],
            failed=counts["failed"],
            running=counts["running"],
            waiting=waiting - given_up,
            cancelled=counts["cancelled"] + given_up,
            current=on[0] if on else None,
            left_seconds=self._left(counts["running"] + waiting),
        )

    def _left(self, days: int) -> float | None:
        if self.over or not days:
            return None
        ends = sorted(
            seen.run.ended_at
            for seen in self.runs
            if seen.partition
            and seen.run.ended_at
            and seen.state != "cancelled"
            and (self.note.resumed_at is None or seen.run.ended_at > self.note.resumed_at)
        )[-_PACE_OF:]
        if len(ends) < _PACE_AT_LEAST:
            return None
        pace = (ends[-1] - ends[0]).total_seconds() / (len(ends) - 1)
        since = (self.observed_at - ends[-1]).total_seconds()
        return max(days * pace - since, 0.0)

    @cached_property
    def tables(self) -> tuple[str, ...]:
        """What it is for: of a backfill, the tables that it loads day by day."""
        if self.whole is None:
            return self.runs[0].tables
        by_day = [asset for seen in self.runs if seen.partition for asset in seen.tables]
        return tuple(dict.fromkeys(by_day or [asset for run in self.runs for asset in run.tables]))

    def summary(self, scene: Scene) -> ActivityRun:
        """The entry as one line of the list."""
        shown = self.current
        failed = [seen for seen in self.runs if seen.why]
        reasons = {asset for seen in failed for asset in seen.reasons}
        # A failure that was made up for since is no longer what there is to say.
        standing = {seen.run.run_id for seen in self.failed}
        why = [seen for seen in failed if self.whole is None or seen.run.run_id in standing]
        reason = next((reason for seen in why for reason in seen.why), None)
        begun = [seen.run.started_at for seen in self.runs if seen.run.started_at]
        started = min(begun) if begun else None
        ended = shown.run.ended_at if self.whole is None else self.last_moment
        if self.whole is not None and not self.over:
            ended = None
        took = shown.run.duration_seconds
        if self.whole is not None:
            took = (ended - started).total_seconds() if ended and started else None
        tables = sorted(self.tables, key=lambda asset: asset not in reasons)
        return ActivityRun(
            run_id=shown.run.run_id,
            job_id=shown.run.job_id,
            state=self.state,
            created_at=self.created_at,
            started_at=started,
            ended_at=ended,
            duration_seconds=took,
            tables=tables[:LISTED_TABLES],
            table_count=len(tables),
            file_count=scene.files(tables),
            domains=scene.domains(asset for seen in self.runs for asset in seen.tables),
            partition=shown.partition if self.whole is None else None,
            reason_id=reason.id if reason else None,
            reason=reason.title if reason else None,
            backfill=self.progress(),
        )

    @cached_property
    def failed(self) -> list[SeenRun]:
        """The runs whose failure still stands, of the first day first."""
        outcomes = [
            *(found for part in self.parts for found in _outcomes(part.runs).values()),
            *self.rest.values(),
        ]
        standing = {seen.run.run_id: seen for state, seen in outcomes if state == "failed"}
        return list(standing.values())

    @cached_property
    def unfinished(self) -> list[SeenRun]:
        """What stopping it has to stop: those in line first, so that none of them starts."""
        going = [seen for seen in self.runs if seen.state in {"waiting", "running"}]
        return sorted(going, key=lambda seen: seen.state == "running")


def entries(scene: Scene) -> list[Entry]:
    """What the lakehouse did, newest first, with each backfill once."""
    alone: list[Entry] = []
    together: Mapping[str, list[SeenRun]] = defaultdict(list)
    for seen in scene.runs:
        whole = seen.backfill
        if whole is None:
            alone.append(Entry([seen], None, scene.observed_at))
        else:
            together[whole.id].append(seen)
    for seen in scene.earlier:
        if (whole := seen.backfill) is not None and whole.id in together:
            together[whole.id].append(seen)
    root = project_root()
    grouped = [
        Entry(runs, _identity(runs), scene.observed_at, read_note(root, backfill_id))
        for backfill_id, runs in together.items()
    ]
    return sorted([*alone, *grouped], key=place, reverse=True)


def _identity(runs: Sequence[SeenRun]) -> BackfillIdentity | None:
    """What the runs say of their backfill; trying a day again can leave some of it out."""
    said = [whole for seen in runs if (whole := seen.backfill) is not None]
    return max(said, key=lambda whole: whole.size or 0, default=None)


def place(entry: Entry) -> tuple[datetime, str, str]:
    """Where an entry stands in the list, newest first.

    Runs that were created together are in the order of their days. None of this changes
    when a run starts or ends, so that does not move the page someone is on.
    """
    partition = entry.runs[0].partition if entry.whole is None else None
    return entry.created_at, partition or "", entry.id
