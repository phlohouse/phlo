"""What an orchestrator tells the Observatory: assets, runs, jobs, schedules and actions.

The Observatory reads and drives a project through whichever orchestrator runs
it. An orchestrator package declares an ``orchestrator_read_model`` capability
whose provider implements :class:`OrchestratorReadModel`, and phlo-api builds
every asset, run, job and schedule page from these records. The records use
phlo's own vocabulary (asset keys, run statuses, run tags), never an
orchestrator's wire format, so a new orchestrator only implements this protocol.

Each provider declares which optional parts it supports in
:attr:`OrchestratorReadModel.features`; phlo-api refuses an action whose feature
is missing with one shared message instead of checking orchestrator names.

Failures use the three exceptions below: the orchestrator could not be reached
(:class:`OrchestratorUnavailable`, HTTP 503), it answered with something that
does not match its contract (:class:`OrchestratorInvalid`, HTTP 502), or it
refused an action for a reason the caller can act on
(:class:`OrchestratorActionRefused`, HTTP 409).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

from phlo.capabilities.support import CapabilitySupport

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

RunStatus = Literal[
    "QUEUED",
    "NOT_STARTED",
    "MANAGED",
    "STARTING",
    "STARTED",
    "SUCCESS",
    "FAILURE",
    "CANCELING",
    "CANCELED",
]
CheckStatus = Literal["SUCCEEDED", "FAILED", "IN_PROGRESS", "SKIPPED"]

# Optional parts of the protocol. A provider lists the ones it implements.
FEATURE_LAUNCH = "launch"
FEATURE_RETRY = "retry"
FEATURE_CANCEL = "cancel"
FEATURE_SCHEDULE_TOGGLE = "schedule_toggle"
FEATURE_RUN_LOGS = "run_logs"
FEATURE_PARTITIONS = "partitions"
FEATURE_BACKFILL = "backfill"
FEATURE_CHECK_HISTORY = "check_history"
# Starts a write-audit-publish launch queued for it (``start_queued_launch``).
# Without it, the orchestrator must pick queued launches up on its own.
FEATURE_WAP_QUEUE = "wap_queue"

ALL_FEATURES = frozenset(
    {
        FEATURE_LAUNCH,
        FEATURE_RETRY,
        FEATURE_CANCEL,
        FEATURE_SCHEDULE_TOGGLE,
        FEATURE_RUN_LOGS,
        FEATURE_PARTITIONS,
        FEATURE_BACKFILL,
        FEATURE_CHECK_HISTORY,
        FEATURE_WAP_QUEUE,
    }
)


class OrchestratorUnavailable(RuntimeError):
    """The orchestrator could not be reached or refused the request."""


class OrchestratorInvalid(RuntimeError):
    """The orchestrator answered with a payload that does not match its contract."""


class OrchestratorActionRefused(RuntimeError):
    """The orchestrator cannot do this now; the message says why and what to do."""


AssetKey = tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OrchestratorCheck:
    """An asset check the orchestrator runs."""

    name: str
    description: str | None = None
    blocking: bool = True


@dataclass(frozen=True, slots=True)
class OrchestratorAsset:
    """One asset as the orchestrator defines it.

    ``metadata`` and ``tags`` are the asset spec's own (``phlo/relation``,
    ``phlo/layer``, ``owner``, ``sla``...), so readers interpret them the same way
    for every orchestrator. ``job_ids`` name the jobs that can run the asset, best first:
    a launch that names no job uses the first one that runs everything it selects.
    """

    key: AssetKey
    description: str | None = None
    group: str | None = None
    kinds: tuple[str, ...] = ()
    deps: tuple[AssetKey, ...] = ()
    tags: Mapping[str, str] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)
    job_ids: tuple[str, ...] = ()
    checks: tuple[OrchestratorCheck, ...] = ()
    partition_kind: str | None = None
    freshness_fail_seconds: int | None = None
    materializable: bool = True


@dataclass(frozen=True, slots=True)
class OrchestratorRun:
    """One run, in phlo's run vocabulary.

    ``tags`` carry phlo's run tags (``phlo/ref``, ``phlo/wap_branch``...). A run
    the orchestrator started on its own (a schedule) carries the ref it wrote
    to, so every run can be attributed to an environment. ``location`` is the
    code location (environment ``dagster_location``) the run belongs to.
    ``launch_run_id`` is set when one write-audit-publish launch may start
    several runs: the ID the launch was registered with, which its runs share.
    """

    run_id: str
    job_id: str
    status: RunStatus
    created_at: datetime
    location: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    assets: tuple[AssetKey, ...] = ()
    tags: Mapping[str, str] = field(default_factory=dict)
    launch_run_id: str | None = None


@dataclass(frozen=True, slots=True)
class OrchestratorMaterialization:
    """One successful write of an asset, with the metadata the write reported."""

    asset_key: AssetKey
    run_id: str
    timestamp: datetime
    run: OrchestratorRun | None = None
    partition: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OrchestratorCheckExecution:
    """One evaluation of an asset check."""

    asset_key: AssetKey
    check_name: str
    run_id: str
    timestamp: datetime
    status: CheckStatus
    run: OrchestratorRun | None = None
    passed: bool | None = None
    severity: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OrchestratorRunEvent:
    """One entry in a run's timeline (a step starting, succeeding or failing)."""

    event_type: str
    message: str
    timestamp: datetime
    step_key: str | None = None
    level: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class OrchestratorStepLog:
    """The captured output of one step of a run."""

    step_key: str
    text: str | None
    available: bool = True
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class OrchestratorJob:
    """Something the orchestrator can run: a set of assets launched together."""

    job_id: str
    assets: tuple[AssetKey, ...] = ()
    # What people call it, where phlo made the id. None when the project named the job.
    name: str | None = None
    description: str | None = None
    tags: Mapping[str, str] = field(default_factory=dict)
    owners: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OrchestratorSchedule:
    """A schedule that starts a job; ``running`` is whether it starts runs now."""

    schedule_id: str
    job_id: str
    running: bool
    cron: str | None = None
    # Whose clock the cron goes by; None when the orchestrator does not say.
    timezone: str | None = None


@dataclass(frozen=True, slots=True)
class OrchestratorRunPage:
    """A page of runs, newest first, with the cursor of the next page."""

    runs: Sequence[OrchestratorRun]
    next_cursor: str | None = None


@runtime_checkable
class OrchestratorReadModel(Protocol):
    """Read and drive the assets and runs of the orchestrator that runs the project."""

    @property
    def features(self) -> frozenset[str]:
        """The optional parts of this protocol the provider implements."""
        ...

    async def locations(self) -> set[str]:
        """The code locations this orchestrator serves (environment ``dagster_location``)."""
        ...

    async def list_assets(self) -> list[OrchestratorAsset]:
        """Every asset the orchestrator runs."""
        ...

    async def list_materializations(
        self, asset_keys: Sequence[AssetKey] | None, *, limit_per_asset: int
    ) -> list[OrchestratorMaterialization]:
        """Recent successful writes, newest first, at most ``limit_per_asset`` per asset."""
        ...

    async def list_runs(
        self,
        *,
        limit: int,
        cursor: str | None = None,
        job_id: str | None = None,
        statuses: Sequence[RunStatus] | None = None,
    ) -> OrchestratorRunPage:
        """Runs newest first, optionally of one job or in the given statuses."""
        ...

    async def get_run(self, run_id: str) -> OrchestratorRun | None:
        """One run, or None when the orchestrator has no run with this id."""
        ...

    async def run_events(self, run_id: str) -> list[OrchestratorRunEvent]:
        """The run's timeline, oldest first."""
        ...

    async def run_logs(self, run_id: str) -> list[OrchestratorStepLog]:
        """The captured output of each step of the run (feature ``run_logs``)."""
        ...

    async def list_jobs(self) -> list[OrchestratorJob]:
        """Every job of the project."""
        ...

    async def list_schedules(self) -> list[OrchestratorSchedule]:
        """Every schedule of the project."""
        ...

    async def list_check_executions(
        self, asset_key: AssetKey, *, limit: int
    ) -> list[OrchestratorCheckExecution]:
        """Recent check evaluations of one asset, newest first (feature ``check_history``)."""
        ...

    async def list_partitions(self, asset_key: AssetKey) -> list[str]:
        """The asset's partition keys, newest first (feature ``partitions``)."""
        ...

    async def launch(
        self,
        job_id: str,
        *,
        assets: Sequence[AssetKey] = (),
        partition: str | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> OrchestratorRun:
        """Start a run of ``job_id`` (feature ``launch``)."""
        ...

    async def retry(self, run_id: str, *, tags: Mapping[str, str] | None = None) -> OrchestratorRun:
        """Run a failed run's failed steps again (feature ``retry``)."""
        ...

    async def cancel(self, run_id: str, *, reason: str | None = None) -> OrchestratorRun:
        """Stop a run that is in progress (feature ``cancel``)."""
        ...

    async def set_schedule_running(self, schedule_id: str, running: bool) -> OrchestratorSchedule:
        """Start or stop a schedule (feature ``schedule_toggle``)."""
        ...

    async def start_queued_launch(self, logical_run_id: str) -> None:
        """Start the WAP launch queued under this ID (feature ``wap_queue``).

        ``phlo.orchestrators.wap.serial.request_launch`` queued it; the
        orchestrator prepares it once no earlier run of its assets is
        unsettled, then runs it. Starting the same ID twice starts it once.
        """
        ...


@runtime_checkable
class ProjectReadTimes(Protocol):
    """A read model of an orchestrator that watches the files and tells when it read them."""

    async def project_read_at(self) -> datetime | None:
        """When the files were read that everything here is from. None when that is not known."""
        ...


@dataclass(frozen=True, slots=True)
class OrchestratorReadModelSpec:
    """Read-model capability of one orchestrator; ``name`` is the orchestrator's name."""

    name: str
    provider: OrchestratorReadModel
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)
