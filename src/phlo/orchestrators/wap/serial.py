"""Launch unattended WAP runs of the same assets one after another.

A WAP run publishes only if its target has not moved since it launched, or if
it can be rebased onto the moved target because the two changed different
tables. Two runs that write the same table cannot be combined: whichever
publishes second is held as ``target_hash_drift``. Schedules and watches whose
runs overlap (a slow run still going when the next tick fires, or a watched
source changing again mid-run) would block each other that way.

So launches queue here first: schedules and watches (which return and are
started later by their orchestrator) and launches a person asked for (which
wait in line, see ``waiting_in_line``). A launch waits while an earlier run
of any of its assets is still unsettled (launched, running or waiting for
promotion) or an earlier queued launch of them has not started, then
prepares its launch against the target as it is once that run has settled.
Runs of different assets never wait for each other.

Looking for runs to wait for and marking a launch as starting is one step
under the queue's lock (``start``), since queue times alone do not order
launches: a record is written after its time was taken, and containers have
clocks of their own. A launcher that stopped answering while it prepared loses
its mark to the next one, so it confirms the mark before anything runs
(``confirm_start``). ``docs/architecture/formal/WapLaunchQueue.tla`` models this.

The queue is a directory of small JSON records under ``.phlo/wap-queue``, one
per logical run ID, read by every orchestrator. A record carries what its
orchestrator needs to launch it later.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from phlo.logging import get_logger
from phlo.wap_evidence import WapEvidence

logger = get_logger(__name__)

# Report states after which a run can no longer move the target, so later
# runs of its assets may launch. A blocked run (an approval hold, failed
# checks, drift) waits for a person, so it does not hold the schedule up.
SETTLED_STATES = frozenset(
    {
        "promoted",
        "promotion_blocked",
        "promotion_failed",
        "failed",
        "cancelled",
        "launch_rejected",
        "launch_ambiguous",
        "cleanup_complete",
    }
)
# A run or queued launch older than this no longer holds anything up, so a
# run whose report was never settled (its orchestrator lost it) cannot stop
# its assets' schedules for good. Runs that record their own deadline use it.
STALE_AFTER = timedelta(hours=6)
# Preparing and submitting a launch takes seconds; a claim this old was left
# by a process that died while launching.
CLAIM_STALE_AFTER = timedelta(minutes=10)
# A launch a person waits on is kept in line by the command that waits: it
# refreshes its queue record every few seconds. A record not refreshed for
# this long was left by a command that died (killed, its container restarted),
# so it no longer holds its place and nothing waits behind it.
WAITER_HEARTBEAT_SECONDS = 5.0
WAITER_STALE_AFTER = timedelta(seconds=60)
# How often a launch still waiting its turn is marked so (``keep_waiting``).
KEEP_WAITING_EVERY = timedelta(minutes=30)
_QUEUE_DIRECTORY = Path(".phlo") / "wap-queue"


@dataclass(frozen=True)
class QueuedLaunch:
    """A launch waiting for earlier runs of its assets to settle."""

    logical_run_id: str
    assets: tuple[str, ...]
    queued_at: datetime
    launch: dict[str, Any]
    build: str | None = None
    joinable: bool = True
    # Kept in line by a live process (``holding_place``); dropped once it stops.
    held: bool = False
    # Last time its consumer saw it still waiting its turn (``keep_waiting``).
    refreshed_at: datetime | None = None
    # Assets it reads: it also waits for the earlier launches of these.
    after: tuple[str, ...] = ()
    # Names the process preparing it right now, and since when (``start``).
    starting: str | None = None
    starting_at: datetime | None = None

    def is_starting(self, now: datetime) -> bool:
        """Whether a live process is preparing it, whatever its place in line."""
        if self.starting is None:
            return False
        # A held launch is only ever read while its holder is alive.
        return self.held or (
            self.starting_at is not None and self.starting_at + CLAIM_STALE_AFTER > now
        )


def _expired(launch: QueuedLaunch, now: datetime) -> bool:
    """Whether an unheld queued launch waited past ``STALE_AFTER``.

    Held launches live as long as their holder's heartbeat (see ``_read``).
    """
    if launch.held:
        return False
    alive_since = max(launch.queued_at, launch.refreshed_at or launch.queued_at)
    return alive_since + STALE_AFTER <= now


@dataclass(frozen=True)
class QueueLine:
    """One read of the queue and the reports it waits on.

    A consumer deciding about every queued launch (a backfill queues hundreds)
    reads the files once per pass instead of once per launch.
    """

    queued: list[QueuedLaunch]
    started: frozenset[str]
    unsettled: list[tuple[str, frozenset[str] | None]]
    now: datetime

    def blockers(self, own: QueuedLaunch) -> list[str]:
        """Runs, starting launches and earlier queued ones ``own`` must wait for."""
        assets = {*own.assets, *own.after}
        mine = (own.queued_at, own.logical_run_id)
        waiting_for = {
            other.logical_run_id
            for other in self.queued
            if other.logical_run_id != own.logical_run_id
            and (
                other.is_starting(self.now)
                or (
                    (other.queued_at, other.logical_run_id) < mine and not _expired(other, self.now)
                )
            )
            and assets & set(other.assets)
            # Started: its report stands for it below.
            and other.logical_run_id not in self.started
        }
        waiting_for.update(
            run
            for run, run_assets in self.unsettled
            if run != own.logical_run_id and (run_assets is None or assets & run_assets)
        )
        return sorted(waiting_for)


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class WapLaunchQueue:
    """The project's queue of unattended WAP launches and the runs they wait for."""

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.directory = project_root / _QUEUE_DIRECTORY
        self.evidence = WapEvidence(project_root)
        # The start marks this object set, by logical run ID.
        self._starts: dict[str, str] = {}

    def _path(self, logical_run_id: str) -> Path:
        # report_path validates the ID, so a queue file name is always safe.
        return self.directory / self.evidence.report_path(logical_run_id).name

    def enqueue(
        self,
        logical_run_id: str,
        assets: Sequence[str],
        launch: dict[str, Any] | None = None,
        *,
        build: str | None = None,
        joinable: bool = True,
        held: bool = False,
        after: Sequence[str] = (),
        now: datetime | None = None,
    ) -> QueuedLaunch:
        """Queue a launch, or return the launch already queued that covers it.

        A retried tick or a change seen twice keeps its first place in line.
        ``build`` names what the launch builds besides its assets (its
        partition): a launch still waiting to build the same assets and
        ``build`` is returned instead of queueing a second one, since it will
        read the sources when it starts. A schedule that fires faster than its
        runs finish therefore keeps one launch waiting, not a growing backlog.
        Callers compare the returned ID with their own to tell. A launch a
        person asked for (``joinable=False``) never joins another launch and
        no trigger joins it, so it stays theirs. A ``held`` launch belongs
        to a process that waits for it and keeps it fresh (``holding_place``);
        once that process stops, the launch leaves the line. ``after`` names
        assets the launch reads but does not build: it waits for their earlier
        launches too, and holds none of them up.
        """
        with self._locked():
            existing = self.get(logical_run_id)
            if existing is not None:
                return existing
            moment = now or datetime.now(UTC)
            key = tuple(sorted(set(assets)))
            for other in self.queued() if joinable else ():
                if (
                    other.joinable
                    and other.build == build
                    and other.assets == key
                    and not _expired(other, moment)
                    and not self._started(other.logical_run_id)
                ):
                    return other
            queued = QueuedLaunch(
                logical_run_id=logical_run_id,
                assets=key,
                queued_at=moment,
                launch=launch or {},
                build=build,
                joinable=joinable,
                held=held,
                after=tuple(sorted(set(after))),
            )
            # Launched already (a retried request): its report is its place now.
            if not self._started(logical_run_id):
                self._write(self._path(logical_run_id), self._to_record(queued))
            return queued

    def _write(self, path: Path, record: dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(record, stream, sort_keys=True)
            Path(temporary).replace(path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    @contextmanager
    def claim(self, logical_run_id: str, *, now: datetime | None = None) -> Generator[bool]:
        """Hold the right to launch a queued launch; yields False when another process has it.

        A trigger that queued a launch and the queued-launch sensor can both
        find it ready at the same moment; only the one holding the claim
        prepares it, so a launch is never prepared twice. A claim older than
        ``CLAIM_STALE_AFTER`` belonged to a process that died mid-launch and is
        taken over.
        """
        path = self.directory / f"{self._path(logical_run_id).stem}.claim"
        moment = now or datetime.now(UTC)
        token = f"{moment.isoformat()} {uuid.uuid4().hex}"
        claimed = False
        with self._locked():
            held_by = self._claim_text(path)
            held_since = _parse_time(held_by.partition(" ")[0]) if held_by is not None else None
            if held_since is None or held_since + CLAIM_STALE_AFTER <= moment:
                if held_by is not None:
                    logger.warning(
                        "wap_queued_launch_claim_taken_over", logical_run_id=logical_run_id
                    )
                path.write_text(token, encoding="utf-8")
                claimed = True
        try:
            yield claimed
        finally:
            if claimed:
                with self._locked():
                    # A claim held too long may belong to another process by now.
                    if self._claim_text(path) == token:
                        path.unlink(missing_ok=True)

    @contextmanager
    def _locked(self) -> Generator[None]:
        """Look at the queue and change it as one step, across processes.

        Not reentrant: nothing called inside may take it again.
        """
        from phlo.orchestrators.wap.launch import wap_lifecycle_lock

        with wap_lifecycle_lock(self.directory / "claims"):
            yield

    @staticmethod
    def _claim_text(path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None

    def start(self, place: QueuedLaunch, *, now: datetime | None = None) -> list[str]:
        """Mark a launch as starting unless it must wait; return what it waits for.

        Empty means it may be prepared now: until its report exists or it
        leaves the queue, no other launch of its assets starts. Call
        ``confirm_start`` once it is prepared, before its run is submitted.
        """
        logical_run_id = place.logical_run_id
        with self._locked():
            line = self.line(now=now)
            blockers = line.blockers(place)
            if blockers or logical_run_id in line.started or self._started(logical_run_id):
                return blockers
            own = self.get(logical_run_id) or place
            if own.is_starting(line.now) and own.starting != self._starts.get(logical_run_id):
                return [logical_run_id]  # Another process is preparing this very launch.
            # Whoever held these up stopped answering; it must not go on if it comes back.
            self._remove_lapsed(line.now, {*place.assets, *place.after})
            token = uuid.uuid4().hex
            self._write(
                self._path(logical_run_id),
                self._to_record(
                    replace(own, held=place.held, starting=token, starting_at=line.now)
                ),
            )
            self._starts[logical_run_id] = token
        return []

    def confirm_start(self, logical_run_id: str) -> None:
        """Make sure a prepared launch may still run; raises ``StartOvertaken`` when not.

        Its report exists by now, so from here on that holds later launches up.
        A launch overtaken before then gets its outcome here.
        """
        token = self._starts.get(logical_run_id)
        if token is None:
            return  # It had a report already, so ``start`` left it alone.
        with self._locked():
            record = self._read_record(self._path(logical_run_id)) or {}
            if record.get("starting") == token:
                return
        error = StartOvertaken(logical_run_id)
        report = self.evidence.read_report(logical_run_id)
        if report is not None:
            from phlo.orchestrators.wap.launch import write_wap_report

            # An Airflow batch says "launched" as soon as it is prepared.
            launched = report.get("status") == "launched"
            write_wap_report(
                logical_run_id,
                status="failed" if launched else "launch_rejected",
                failure_reason="launch_rejected",
                launch_error=str(error),
            )
        raise error

    def _remove_lapsed(self, now: datetime, assets: set[str] | None = None) -> None:
        """Take away places and start marks whose process stopped (under the lock).

        ``assets`` limits this to launches of those assets.
        """
        for path in self.directory.glob("*.json"):
            record = self._read_record(path)
            try:
                launch = self._from_record(record or {})
                lapsed = launch.held and self._holder_gone(path)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if assets is not None and not assets & set(launch.assets):
                continue
            if lapsed and launch.launch.get("kind") != REQUESTED_LAUNCH_KIND:
                logger.warning("wap_waiting_launch_abandoned", logical_run_id=launch.logical_run_id)
                path.unlink(missing_ok=True)
            elif lapsed or (launch.starting is not None and not launch.is_starting(now)):
                # Nobody asks again for a request, and a trigger is started by its
                # consumer: release these rather than drop them.
                self._write(
                    path,
                    self._to_record(
                        replace(
                            launch,
                            held=launch.held and not lapsed,
                            starting=None,
                            starting_at=None,
                        )
                    ),
                )

    def dequeue(self, logical_run_id: str) -> None:
        """Remove a launch from the queue once it started or gave up.

        A launch that another process is preparing stays: that process removes it.
        """
        path = self._path(logical_run_id)
        if not path.exists():
            self._starts.pop(logical_run_id, None)
            return
        with self._locked():
            launch = self.get(logical_run_id)
            token = self._starts.pop(logical_run_id, None)
            if (
                launch is not None
                and launch.is_starting(datetime.now(UTC))
                and launch.starting != token
            ):
                return
            path.unlink(missing_ok=True)

    def hold(self, logical_run_id: str) -> QueuedLaunch | None:
        """Mark a queued launch as held by this process (see ``holding_place``).

        The process that will start a requested launch takes it over; from
        then on the launch leaves the line soon after that process stops.
        Returns the launch, or None when it is no longer queued.
        """
        path = self._path(logical_run_id)
        with self._locked():
            record = self._read_record(path)
            if record is None:
                return None
            record["held"] = True
            self._write(path, record)
            return self.get(logical_run_id)

    def keep_waiting(self, logical_run_id: str, *, now: datetime | None = None) -> None:
        """Say a queued launch is still waiting its turn behind live runs.

        A launch queued long before its turn (a long backfill's last
        partitions) would otherwise pass ``STALE_AFTER`` and be dropped while
        the runs ahead of it are still going. Its place in line is unchanged.
        """
        path = self._path(logical_run_id)
        moment = now or datetime.now(UTC)
        waiting = self.get(logical_run_id)
        if waiting is None or (
            waiting.refreshed_at is not None and waiting.refreshed_at + KEEP_WAITING_EVERY > moment
        ):
            return  # Refreshed recently: spare the volume a rewrite per tick.
        with self._locked():
            record = self._read_record(path)
            if record is not None:
                record["refreshed_at"] = moment.isoformat()
                self._write(path, record)

    def heartbeat(self, logical_run_id: str) -> None:
        """Say the command waiting on this launch is still there."""
        # Dequeued meanwhile, or the volume hiccuped: the next beat retries.
        with contextlib.suppress(OSError):
            os.utime(self._path(logical_run_id))

    def keep_place(self, launch: QueuedLaunch) -> QueuedLaunch:
        """The waiting process's launch as it is in the line now.

        A computer that slept, or a container that was paused, stops the
        heartbeat, and others may drop the launch as abandoned. Its process is
        back, so the launch joins the end of the line: whoever was behind it
        may be launching by now.
        """
        self.heartbeat(launch.logical_run_id)
        waiting = self.get(launch.logical_run_id)
        if waiting is None:
            return self.enqueue(
                launch.logical_run_id,
                launch.assets,
                launch.launch,
                build=launch.build,
                joinable=False,
                held=launch.held,
                after=launch.after,
            )
        if launch.held and not waiting.held:
            return self.hold(launch.logical_run_id) or waiting
        return waiting

    def get(self, logical_run_id: str) -> QueuedLaunch | None:
        """The queued launch under this ID, if any."""
        return self._read(self._path(logical_run_id))

    def queued(self) -> list[QueuedLaunch]:
        """Every queued launch, oldest first."""
        if not self.directory.is_dir():
            return []
        launches = [self._read(path) for path in self.directory.glob("*.json")]
        return sorted(
            (launch for launch in launches if launch is not None),
            key=lambda launch: (launch.queued_at, launch.logical_run_id),
        )

    def blockers(self, logical_run_id: str, *, now: datetime | None = None) -> list[str]:
        """Runs, starting launches and earlier queued ones this launch must wait for.

        Returns their logical run IDs; empty means it may launch now. A launch
        that is not queued waits for nothing.
        """
        own = self.get(logical_run_id)
        if own is None:
            return []
        return self.line(now=now).blockers(own)

    def line(self, *, now: datetime | None = None) -> QueueLine:
        """The queue and the runs it waits for, read once (see ``QueueLine``)."""
        moment = now or datetime.now(UTC)
        queued = self.queued()
        return QueueLine(
            queued=queued,
            started=frozenset(
                launch.logical_run_id for launch in queued if self._started(launch.logical_run_id)
            ),
            unsettled=list(self._unsettled_reports(moment)),
            now=moment,
        )

    def drop_stale(self, *, now: datetime | None = None) -> list[str]:
        """Remove queued launches that waited past ``STALE_AFTER``; return their IDs.

        A held launch is never dropped here: its holder's heartbeat says it
        is still wanted, and it leaves the line soon after the holder stops.
        """
        moment = now or datetime.now(UTC)
        if self.directory.is_dir():
            with self._locked():
                self._remove_lapsed(moment)
        dropped = [launch.logical_run_id for launch in self.queued() if _expired(launch, moment)]
        for logical_run_id in dropped:
            logger.warning("wap_queued_launch_dropped_stale", logical_run_id=logical_run_id)
            self.dequeue(logical_run_id)
        return dropped

    def _started(self, logical_run_id: str) -> bool:
        return self.evidence.read_report(logical_run_id) is not None

    def _unsettled_reports(self, now: datetime) -> Iterable[tuple[str, frozenset[str] | None]]:
        """Each unsettled run with the assets it writes (None: every asset)."""
        if not self.evidence.directory.is_dir():
            return
        for path in self.evidence.directory.glob("*.json"):
            report = self.evidence.read_report(path.stem)
            if report is None or report.get("status") in SETTLED_STATES:
                continue
            if report.get("cleanup_state") == "cleanup_complete" and (
                report.get("merge_state") != "merged"
            ):
                # Discarded or cleaned up unpublished: its staging ref is gone.
                continue
            deadline = _parse_time(report.get("airflow_batch_deadline"))
            if deadline is None:
                created = _parse_time(report.get("created_at"))
                deadline = created + STALE_AFTER if created else None
            if deadline is None or deadline <= now:
                continue
            run_assets = report.get("asset_selection") or report.get("airflow_batch_assets")
            # A run without a recorded selection ran every asset.
            yield path.stem, frozenset(str(key) for key in run_assets) if run_assets else None

    @staticmethod
    def _read_record(path: Path) -> dict[str, Any] | None:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) else None

    def _read(self, path: Path) -> QueuedLaunch | None:
        """The launch as it counts now; its file changes only under the lock."""
        record = self._read_record(path)
        if record is None:
            return None
        try:
            launch = self._from_record(record)
            if not launch.held or not self._holder_gone(path):
                return launch
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if launch.launch.get("kind") == REQUESTED_LAUNCH_KIND:
            # Nobody asks again for a request: its orchestrator's consumer can
            # start it again or give it an outcome.
            return replace(launch, held=False, starting=None, starting_at=None)
        return None

    @staticmethod
    def _holder_gone(path: Path) -> bool:
        """Whether the process that holds this launch's place stopped refreshing it."""
        refreshed = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        return refreshed + WAITER_STALE_AFTER <= datetime.now(UTC)

    @staticmethod
    def _from_record(record: dict[str, Any]) -> QueuedLaunch:
        queued_at = _parse_time(record["queued_at"])
        if queued_at is None:
            raise ValueError("queued launch has no time")
        launch = record.get("launch")
        return QueuedLaunch(
            logical_run_id=str(record["logical_run_id"]),
            assets=tuple(str(key) for key in record["assets"]),
            queued_at=queued_at,
            launch=launch if isinstance(launch, dict) else {},
            build=record.get("build"),
            joinable=record.get("joinable", True) is not False,
            held=record.get("held") is True,
            refreshed_at=_parse_time(record.get("refreshed_at")),
            after=tuple(str(key) for key in record.get("after") or ()),
            starting=record.get("starting"),
            starting_at=_parse_time(record.get("starting_at")),
        )

    @staticmethod
    def _to_record(launch: QueuedLaunch) -> dict[str, Any]:
        def text(moment: datetime | None) -> str | None:
            return moment.isoformat() if moment else None

        return {
            "logical_run_id": launch.logical_run_id,
            "assets": list(launch.assets),
            "build": launch.build,
            "joinable": launch.joinable,
            "held": launch.held,
            "queued_at": text(launch.queued_at),
            "refreshed_at": text(launch.refreshed_at),
            "launch": launch.launch,
            "after": list(launch.after),
            "starting": launch.starting,
            "starting_at": text(launch.starting_at),
        }


# A launch a person asked for through the API (the Observatory's Materialize
# button): the orchestrator's queued-launch consumer prepares and starts it.
REQUESTED_LAUNCH_KIND = "request"


def queued_launch_id(kind: str, name: str, occurrence: str) -> str:
    """The logical run ID of a queued launch: one per trigger occurrence."""
    digest = hashlib.sha256(f"{kind}\0{name}\0{occurrence}".encode())
    return f"{kind}-{digest.hexdigest()[:32]}"


def request_launch(
    queue: WapLaunchQueue,
    *,
    assets: Sequence[str],
    requested_by: str,
    request_id: str,
    partition_key: str | None = None,
    partitioned_keys: Sequence[str] = (),
    tags: dict[str, str] | None = None,
    environment: str | None = None,
    after: Sequence[str] = (),
) -> QueuedLaunch:
    """Queue a WAP launch for the orchestrator to prepare and start.

    A process that cannot prepare a launch itself (the API: it neither
    writes WAP reports nor sees the orchestrator's catalogue routes) asks for
    one here. The orchestrator's queued-launch consumer starts it once no
    earlier run of its assets is unsettled, exactly as a scheduled launch.
    ``request_id`` (the caller's idempotency key) makes a retried request
    return the launch already queued or started. ``tags`` are added to the
    run's tags (who asked, what for); ``environment`` names the target it
    publishes to (the default environment when None). ``after`` names assets
    it reads, whose earlier launches it waits for as well.
    """
    logical_run_id = queued_launch_id(REQUESTED_LAUNCH_KIND, requested_by, request_id)
    return queue.enqueue(
        logical_run_id,
        assets,
        {
            "kind": REQUESTED_LAUNCH_KIND,
            "name": requested_by,
            "occurrence": request_id,
            "partition_key": partition_key,
            "partitioned_keys": sorted(partitioned_keys),
            "tags": dict(tags or {}),
            "environment": environment,
        },
        # A person's request is theirs: no schedule joins it, it joins none.
        joinable=False,
        after=after,
    )


def record_failed_request(logical_run_id: str, error: BaseException) -> None:
    """Give a requested launch that failed before its report existed an outcome.

    A cron tick or watched change fires again; nothing asks again for a
    request made through the API, so without a report it would look queued
    forever. A launch that got far enough to write its report keeps it.
    """
    from phlo.orchestrators.wap.launch import (
        WAP_STRATEGY_BRANCH,
        _evidence,
        write_wap_report,
    )

    if _evidence().read_report(logical_run_id) is not None:
        return
    # Preparation names the branch it created before failing (and the commit it
    # created it at); promotion's cleanup deletes it only while still there.
    created = getattr(error, "wap_created_branch", None)
    branch, created_at = created if isinstance(created, tuple) else (None, None)
    message = f"The requested launch could not be prepared, so nothing ran: {error}"
    if branch:
        write_wap_report(
            logical_run_id,
            status="launch_rejected",
            failure_reason="launch_failed",
            launch_error=message,
            branch=branch,
            strategy=WAP_STRATEGY_BRANCH,
            launch_source_hash=created_at,
        )
    else:
        write_wap_report(
            logical_run_id,
            status="launch_rejected",
            failure_reason="launch_failed",
            launch_error=message,
        )


def drop_stale_launches(queue: WapLaunchQueue) -> list[str]:
    """Drop launches past ``STALE_AFTER``; give dropped requests an outcome.

    A cron tick or watched change fires again, but nothing asks again for a
    request made through the API: without a report its logical run ID would
    never say what became of it. Called by each orchestrator's consumer.
    """
    dropped = queue.drop_stale()
    for logical_run_id in dropped:
        if logical_run_id.startswith(f"{REQUESTED_LAUNCH_KIND}-"):
            record_failed_request(
                logical_run_id, RuntimeError("it waited in line past the queue's limit")
            )
    return dropped


def project_launch_queue() -> WapLaunchQueue:
    """The launch queue of the project this process runs (``PHLO_PROJECT_PATH``)."""
    from phlo.config.process import get_process_settings

    return WapLaunchQueue(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


class WaitInLineTimeout(TimeoutError):
    """Earlier runs of a launch's assets did not settle in time."""

    def __init__(self, logical_run_id: str, waiting_for: Sequence[str]):
        self.logical_run_id = logical_run_id
        self.waiting_for = list(waiting_for)
        super().__init__(
            f"WAP run {logical_run_id} waited too long for earlier runs of its assets: "
            + ", ".join(self.waiting_for)
        )


class StartOvertaken(RuntimeError):
    """A launch's process stopped answering while it prepared, and a later one started."""

    def __init__(self, logical_run_id: str):
        self.logical_run_id = logical_run_id
        super().__init__(
            f"WAP run {logical_run_id} stopped answering while it was being prepared (the "
            "computer slept, or its container was paused), and another run of its assets "
            "started meanwhile. Nothing ran; start it again"
        )


@contextmanager
def waiting_in_line(
    logical_run_id: str,
    assets: Sequence[str],
    *,
    timeout_seconds: float,
    on_wait: Callable[[list[str]], None] | None = None,
    queue: WapLaunchQueue | None = None,
    poll_seconds: float = 5.0,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> Generator[None]:
    """Hold a launch a person asked for until earlier runs of its assets settled.

    Prepare the launch inside the block: it then stages on what those runs
    published, and later launches of the same assets queue behind it until
    its report exists. ``on_wait`` hears whenever the runs waited for change.
    Raises ``WaitInLineTimeout`` after ``timeout_seconds``; nothing was
    prepared then. Submit the run only after the block: leaving it raises
    ``StartOvertaken`` if this process slept and another run started meanwhile. While it waits the command keeps its queue record fresh;
    if it dies, the record goes stale and stops holding later launches up.
    """
    queue = queue or project_launch_queue()
    sleep = sleep or _sleep
    clock = clock or time.monotonic
    place = queue.enqueue(logical_run_id, assets, joinable=False, held=True)
    if not place.held:
        # A request of this name is still queued: this process starts it now.
        place = queue.hold(logical_run_id) or replace(place, held=True)
    try:
        # The place is kept while the launch is prepared in the block too.
        with holding_place(queue, logical_run_id):
            deadline = clock() + timeout_seconds
            reported: list[str] = []
            while True:
                place = queue.keep_place(place)
                blockers = queue.line().blockers(place) or queue.start(place)
                if not blockers:
                    break
                if blockers != reported:
                    logger.info(
                        "wap_launch_waiting_in_line",
                        logical_run_id=logical_run_id,
                        waiting_for=blockers,
                    )
                    if on_wait is not None:
                        on_wait(blockers)
                    reported = blockers
                if clock() >= deadline:
                    raise WaitInLineTimeout(logical_run_id, blockers)
                sleep(poll_seconds)
            yield
            queue.confirm_start(logical_run_id)
    finally:
        queue.dequeue(logical_run_id)


@contextmanager
def holding_place(queue: WapLaunchQueue, logical_run_id: str) -> Generator[None]:
    """Keep a ``held`` queued launch fresh while this process is alive.

    A process that waits in line refreshes its record every
    ``WAITER_HEARTBEAT_SECONDS``. If it dies (killed, its container
    restarted), the record goes stale after ``WAITER_STALE_AFTER`` and stops
    holding later launches of its assets up, instead of for ``STALE_AFTER``.
    """
    stopped = threading.Event()

    def keep_place() -> None:
        while not stopped.wait(WAITER_HEARTBEAT_SECONDS):
            queue.heartbeat(logical_run_id)

    threading.Thread(target=keep_place, name="phlo-wap-place", daemon=True).start()
    try:
        yield
    finally:
        stopped.set()
