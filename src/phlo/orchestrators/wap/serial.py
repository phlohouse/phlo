"""Launch unattended WAP runs of the same assets one after another.

A WAP run publishes only if its target has not moved since it launched, or if
it can be rebased onto the moved target because the two changed different
tables. Two runs that write the same table cannot be combined: whichever
publishes second is held as ``target_hash_drift``. Schedules and watches whose
runs overlap (a slow run still going when the next tick fires, or a watched
source changing again mid-run) would block each other that way.

So unattended launches queue here first. A launch waits while an earlier run
of any of its assets is still unsettled (launched, running or waiting for
promotion) or an earlier queued launch of them has not started, then
prepares its launch against the target as it is once that run has settled.
Runs of different assets never wait for each other.

The queue is a directory of small JSON records under ``.phlo/wap-queue``, one
per logical run ID, read by every orchestrator. A record carries what its
orchestrator needs to launch it later.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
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
_QUEUE_DIRECTORY = Path(".phlo") / "wap-queue"


@dataclass(frozen=True)
class QueuedLaunch:
    """A launch waiting for earlier runs of its assets to settle."""

    logical_run_id: str
    assets: tuple[str, ...]
    queued_at: datetime
    launch: dict[str, Any]
    build: str | None = None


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
        now: datetime | None = None,
    ) -> QueuedLaunch:
        """Queue a launch, or return the launch already queued that covers it.

        A retried tick or a change seen twice keeps its first place in line.
        ``build`` names what the launch builds besides its assets (its
        partition): a launch still waiting to build the same assets and
        ``build`` is returned instead of queueing a second one, since it will
        read the sources when it starts. A schedule that fires faster than its
        runs finish therefore keeps one launch waiting, not a growing backlog.
        Callers compare the returned ID with their own to tell.
        """
        existing = self.get(logical_run_id)
        if existing is not None:
            return existing
        moment = now or datetime.now(UTC)
        key = sorted(set(assets))
        for other in self.queued():
            if (
                other.build == build
                and list(other.assets) == key
                and other.queued_at + STALE_AFTER > moment
                and not self._started(other.logical_run_id)
            ):
                return other
        record = {
            "logical_run_id": logical_run_id,
            "assets": key,
            "build": build,
            "queued_at": moment.isoformat(),
            "launch": launch or {},
        }
        self.directory.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(record, stream, sort_keys=True)
            Path(temporary).replace(self._path(logical_run_id))
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return self._from_record(record)

    def dequeue(self, logical_run_id: str) -> None:
        """Remove a launch from the queue once it started or gave up."""
        self._path(logical_run_id).unlink(missing_ok=True)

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
        """Runs and earlier queued launches this queued launch must wait for.

        Returns their logical run IDs; empty means it may launch now. A launch
        that is not queued waits for nothing.
        """
        own = self.get(logical_run_id)
        if own is None:
            return []
        moment = now or datetime.now(UTC)
        assets = set(own.assets)
        waiting_for = [
            other.logical_run_id
            for other in self.queued()
            if other.logical_run_id != logical_run_id
            and (other.queued_at, other.logical_run_id) < (own.queued_at, own.logical_run_id)
            and other.queued_at + STALE_AFTER > moment
            and assets & set(other.assets)
        ]
        waiting_for.extend(
            run for run in self._unsettled_runs(assets, moment) if run != logical_run_id
        )
        return sorted(set(waiting_for))

    def drop_stale(self, *, now: datetime | None = None) -> list[str]:
        """Remove queued launches that waited past ``STALE_AFTER``; return their IDs."""
        moment = now or datetime.now(UTC)
        dropped = [
            launch.logical_run_id
            for launch in self.queued()
            if launch.queued_at + STALE_AFTER <= moment
        ]
        for logical_run_id in dropped:
            logger.warning("wap_queued_launch_dropped_stale", logical_run_id=logical_run_id)
            self.dequeue(logical_run_id)
        return dropped

    def _started(self, logical_run_id: str) -> bool:
        return self.evidence.read_report(logical_run_id) is not None

    def _unsettled_runs(self, assets: set[str], now: datetime) -> Iterable[str]:
        if not self.evidence.directory.is_dir():
            return
        for path in self.evidence.directory.glob("*.json"):
            report = self.evidence.read_report(path.stem)
            if report is None or report.get("status") in SETTLED_STATES:
                continue
            deadline = _parse_time(report.get("airflow_batch_deadline"))
            if deadline is None:
                created = _parse_time(report.get("created_at"))
                deadline = created + STALE_AFTER if created else None
            if deadline is None or deadline <= now:
                continue
            run_assets = report.get("asset_selection") or report.get("airflow_batch_assets")
            # A run without a recorded selection ran every asset.
            if not run_assets or assets & {str(key) for key in run_assets}:
                yield path.stem

    def _read(self, path: Path) -> QueuedLaunch | None:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            return self._from_record(record)
        except (OSError, ValueError, KeyError, TypeError):
            return None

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
        )


def project_launch_queue() -> WapLaunchQueue:
    """The launch queue of the project this process runs (``PHLO_PROJECT_PATH``)."""
    from phlo.config.process import get_process_settings

    return WapLaunchQueue(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))
