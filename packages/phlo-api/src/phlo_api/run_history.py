"""The recent runs of each environment, kept in memory between requests.

The orchestrator says which runs an environment had and how they ended. A
lakehouse with a few hundred tables has thousands of runs a day, far too many
to page through each time a page is opened. This keeps the finished ones and
asks the orchestrator only for what is new and for what was still going.

The project's run journal says what happened inside each run: which tables it
built and why it failed. It holds every environment's runs, so it is only
ever read for a run the orchestrator placed in the environment asked about.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Protocol

from phlo.runs.index import RunIndex, RunRecord

TERMINAL = frozenset({"SUCCESS", "FAILURE", "CANCELED"})
MAX_RUNS = 20_000
_FIRST_PAGE = 100
_NEXT_PAGE = 500
_KEEP = timedelta(days=31)
# Requests this close together (a page opens several) share one answer.
_FRESH_SECONDS = 2.0
# At most this many runs are asked for one by one. Only what is far back is read that way.
_STILL_GOING_READS = 200
# Asking for a page of runs takes about as long as asking for this many one by one.
_PAGE_IS_WORTH = 10


class HistoryRun(Protocol):
    """What this needs to know of a run."""

    @property
    def run_id(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def created_at(self) -> datetime: ...


type ReadPage[R] = Callable[[int, str | None], Awaitable[tuple[list[R], str | None]]]
type ReadRun[R] = Callable[[str], Awaitable[R | None]]


@dataclass
class RunHistory[R: HistoryRun]:
    """The runs of one environment, newest first."""

    read_page: ReadPage[R]
    read_run: ReadRun[R]
    _runs: dict[str, R] = field(default_factory=dict)
    # Every run created since this moment is known.
    _known_since: datetime | None = None
    _read_at: float | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _full: bool = False

    async def since(self, moment: datetime) -> tuple[list[R], bool]:
        """Runs created since ``moment``, newest first, and whether that is all of them."""
        async with self._lock:
            covered = self._full or (self._known_since is not None and self._known_since <= moment)
            recent = self._read_at is not None and monotonic() - self._read_at < _FRESH_SECONDS
            if not (covered and recent):
                await self._refresh(moment, covered=covered)
            found = sorted(
                (run for run in self._runs.values() if run.created_at >= moment),
                key=lambda run: run.created_at,
                reverse=True,
            )
            known = self._known_since is not None and self._known_since <= moment
            return found, known or self._full

    def stale(self) -> None:
        """Ask the orchestrator again on the next request: something here has just changed."""
        self._read_at = None

    async def _refresh(self, moment: datetime, *, covered: bool) -> None:
        known = set(self._runs)
        going = {run_id for run_id, run in self._runs.items() if run.status not in TERMINAL}
        cursor: str | None = None
        scanned, limit = 0, _FIRST_PAGE
        oldest: datetime | None = None
        read_back_to = self._worth_paging_to(going)
        reached_end = met_known = False
        while scanned < MAX_RUNS:
            page, cursor = await self.read_page(limit, cursor)
            scanned += limit
            for run in page:
                self._runs[run.run_id] = run
                going.discard(run.run_id)
                oldest = run.created_at if oldest is None else min(oldest, run.created_at)
            if cursor is None:
                reached_end = True
                break
            met_known = met_known or any(run.run_id in known for run in page)
            if covered and met_known:
                # A load of many days has hundreds of runs still to go, and pages hold them all.
                if not going or read_back_to is None or (oldest and oldest < read_back_to):
                    break
                limit = _NEXT_PAGE
                continue
            if oldest is not None and oldest < moment:
                break
            limit = _NEXT_PAGE
        await self._reread(going)
        if reached_end:
            self._full = True
        if not (covered and met_known):
            self._known_since = datetime.min.replace(tzinfo=UTC) if reached_end else oldest
        self._read_at = monotonic()
        self._forget()

    def _worth_paging_to(self, going: Collection[str]) -> datetime | None:
        """The start of the oldest unfinished run, when pages back to it cost less than one by one."""
        if not going:
            return None
        oldest = min(self._runs[run_id].created_at for run_id in going)
        since = sum(run.created_at >= oldest for run in self._runs.values())
        pages = 1 + since // _NEXT_PAGE
        return oldest if pages * _PAGE_IS_WORTH < len(going) else None

    async def _reread(self, run_ids: Iterable[str]) -> None:
        """Ask again about runs that were still going and were in none of the pages."""
        slots = asyncio.Semaphore(8)

        async def read(run_id: str) -> tuple[str, R | None]:
            async with slots:
                return run_id, await self.read_run(run_id)

        # When there are too many, those that have begun are the ones that end next.
        waits = sorted(
            run_ids,
            key=lambda one: (self._runs[one].status == "QUEUED", self._runs[one].created_at),
        )
        chosen = waits[:_STILL_GOING_READS]
        for run_id, run in await asyncio.gather(*(read(run_id) for run_id in chosen)):
            if run is None:
                self._runs.pop(run_id, None)
            else:
                self._runs[run_id] = run

    def _forget(self) -> None:
        cutoff = datetime.now(UTC) - _KEEP
        for run_id in [run_id for run_id, run in self._runs.items() if run.created_at < cutoff]:
            del self._runs[run_id]


_indexes: dict[Path, RunIndex] = {}


def journal_index(root: Path) -> RunIndex:
    """This process's index of the run journal at ``root``."""
    return _indexes.setdefault(root, RunIndex(root))


def records_since(root: Path | None, moment: datetime) -> dict[str, RunRecord]:
    """What the journal holds about runs since ``moment``; nothing outside a project."""
    if root is None:
        return {}
    return {run_id: _as_listed(run) for run_id, run in journal_index(root).runs(moment).items()}


def _as_listed(run: RunRecord) -> RunRecord:
    """The run with its tables named as orchestrators list them: ``a/b`` for phlo's ``a.b``."""
    if not any("." in table.asset for table in run.tables):
        return run
    return replace(
        run,
        tables=tuple(replace(table, asset=table.asset.replace(".", "/")) for table in run.tables),
        reasons={asset.replace(".", "/"): reason for asset, reason in run.reasons.items()},
    )
