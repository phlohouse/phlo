"""What a lakehouse has been doing lately, put together from its orchestrator and its journal.

Runs come from the project's orchestrator; what happened inside them comes from
the run journal. A `Scene` is one stretch of time with every run in it, why each
failure happened, and the state each table that failed is in now. The activity,
run and log routes all read from it.
"""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import chain
from pathlib import Path
from typing import Annotated, Any, Literal

from anyio.to_thread import run_sync
from fastapi import Query, Request
from phlo.capabilities.asset_roles import DESCRIPTION_TAG, GENERATED, tag_list_declares
from phlo.descriptions import Described, described, project_descriptions
from phlo.domains import NO_DOMAIN, same_domain
from phlo.load_sizes import LoadSize, sizes
from phlo.logging import get_logger
from phlo.orchestrators.backfills import BackfillIdentity, backfill_of
from phlo.runs import journal, normal
from phlo.runs.causes import Reason, reason_for
from phlo.runs.index import RunRecord, TableResult
from phlo.runs.tree import Cause
from pydantic import AwareDatetime, Field

from phlo_api.api import v1_assets, v1_jobs
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _target
from phlo_api.api.v1_jobs import Run
from phlo_api.errors import BackendUnavailableError, BadGatewayError, NotFoundError
from phlo_api.kept import Kept
from phlo_api.run_history import RunHistory, records_since
from phlo_api.v1_contract import Environment, EnvironmentTarget, WireModel

logger = get_logger(__name__)

Hours = Annotated[int, Query(ge=1, le=720)]
RunState = Literal["worked", "failed", "running", "waiting", "cancelled"]
ReasonKind = Literal[
    "unreachable",
    "refused",
    "stopped",
    "table",
    "column",
    "new_column",
    "file",
    "check",
    "row",
    "code",
    "error",
]
# "replaced" is what failed again since, for another reason.
TableState = Literal["failed", "held", "retrying", "replaced", "recovered"]
OVER: frozenset[TableState] = frozenset({"replaced", "recovered"})
# "off" is what someone turned off: nothing loads it, so nothing is wrong with it either.
TableStanding = Literal["off", "stopped", "late", "never_loaded", "up_to_date"]
Layer = Literal["bronze", "silver", "gold"]
# A table in the lakehouse, or files that an export writes and sends out of it.
AssetKind = Literal["table", "file"]

STATES: Mapping[str, RunState] = {
    "SUCCESS": "worked",
    "FAILURE": "failed",
    "CANCELED": "cancelled",
    "QUEUED": "waiting",
    "NOT_STARTED": "waiting",
    "MANAGED": "waiting",
    "STARTING": "running",
    "STARTED": "running",
    "CANCELING": "running",
}
LISTED_TABLES = 5
LATEST_LOADS = 24
LOADS_HOURS = 168
_ORCHESTRATOR_REASONS = 50
USUAL_RUNS = 30
# As far back as runs are kept.
_LONGEST_BACKFILL = timedelta(days=30)
USUAL_AT_LEAST = 3


# -- wire models -------------------------------------------------------------------------


class MissingPart(WireModel):
    """A day or other partition that a table still lacks, with the run that shows its latest try."""

    partition: str
    run_id: str


class ReasonTable(WireModel):
    """One table a reason stopped, with the run that shows its latest try."""

    asset_id: str
    kind: AssetKind
    domain: str
    state: TableState
    run_id: str
    failed_at: AwareDatetime
    last_worked_at: AwareDatetime | None = None
    # Which days it lacks, for a table that loads by day. Other days can have loaded since.
    missing: list[MissingPart]
    layer: Layer | None = None
    description: str | None = None
    # Times it was queried or opened in Observatory in the last seven days.
    uses: int = Field(ge=0)


class ReasonJob(WireModel):
    """A job that builds no table and failed, with the run that shows its latest try."""

    job_id: str
    state: TableState
    run_id: str


class DomainCount(WireModel):
    domain: str
    count: int = Field(ge=0)
    # Those of them that are exported files, and not tables.
    files: int = Field(ge=0)
    # A few of them, for naming them when there are few.
    names: list[str]


class ActivityBucket(WireModel):
    runs: int = Field(ge=0)
    failed: int = Field(ge=0)


class FailureReason(WireModel):
    """Everything that failed for one reason."""

    id: str
    kind: ReasonKind
    title: str
    detail: str
    subject: str | None
    error_type: str | None
    file: str | None
    line: int | None
    stage: str | None
    first_failed_at: AwareDatetime
    last_failed_at: AwareDatetime
    latest_run_id: str
    run_count: int = Field(ge=1)
    # Tables that still have not loaded since, and those that have.
    stopped_count: int = Field(ge=0)
    recovered_count: int = Field(ge=0)
    # Those that failed again since for another reason, which says how they are now.
    replaced_count: int = Field(ge=0)
    # Those that it stopped and that the project no longer has, so nothing waits for them.
    gone_count: int = Field(ge=0)
    # Those of the stopped tables that are being loaded again.
    retrying_count: int = Field(ge=0)
    # Those of the stopped tables that have nothing to show, because they never loaded.
    never_loaded_count: int = Field(ge=0)
    domains: list[DomainCount]
    # A few of the tables, for naming them when there are few.
    affected: list[str]
    # Days, or other partitions, that the stopped tables lack: a few of them, and how many.
    missing: list[str]
    missing_count: int = Field(ge=0)
    # Failed jobs that build no table, or stopped before saying which.
    jobs: list[ReasonJob]
    # The runs of what it stopped, by when they were asked for: all, and those it failed.
    buckets: list[ActivityBucket]


class ReasonDetail(FailureReason):
    env: Environment
    buckets_since: AwareDatetime
    bucket_seconds: int = Field(ge=1)
    # When a schedule tries one of the stopped tables again, if one does.
    next_at: AwareDatetime | None
    # The most used first.
    tables: list[ReasonTable]
    # The failed runs to start again for every table and job that is still stopped.
    retry_run_ids: list[str]
    # Tables built from the stopped ones, which still show their last good data.
    downstream_count: int = Field(ge=0)
    # Exported files made from them, which still hold the last good data.
    downstream_files: int = Field(ge=0)


class UsualRows(WireModel):
    """The rows a table usually has in a load, as phlo learned it from the loads before."""

    low: int = Field(ge=0)
    high: int = Field(ge=0)


class TableLoad(WireModel):
    """One try at loading a table, as a mark in its history."""

    run_id: str
    state: RunState
    at: AwareDatetime
    # How many rows it wrote, where the load said so.
    rows: int | None = Field(ge=0)
    # All the rows the table had after it, where only those are known.
    rows_after: int | None = Field(ge=0)
    # None while phlo is still learning what is usual.
    usual_rows: UsualRows | None
    # Whether it had far more or fewer rows than usual, other than a peak that comes often.
    unusual: bool
    # Its checks in that run, as the run says they went.
    checks_passed: int = Field(ge=0)
    checks_failed: int = Field(ge=0)


class BackfillProgress(WireModel):
    """How far a load of many days, or other partitions, is. Each of them counts once."""

    id: str
    first: str | None
    last: str | None
    total: int = Field(ge=1)
    worked: int = Field(ge=0)
    failed: int = Field(ge=0)
    running: int = Field(ge=0)
    # Those that wait for their turn, with those that have no run yet.
    waiting: int = Field(ge=0)
    cancelled: int = Field(ge=0)
    # The one it is on.
    current: str | None
    # How long the rest takes at the pace of the latest ones, once a few are done.
    left_seconds: float | None = Field(ge=0)


class ActivityRun(WireModel):
    """A run, or all the runs of one backfill together."""

    run_id: str
    job_id: str
    state: RunState
    created_at: AwareDatetime
    started_at: AwareDatetime | None
    ended_at: AwareDatetime | None
    duration_seconds: float | None = Field(ge=0)
    tables: list[str]
    table_count: int = Field(ge=0)
    # Those of them that are exported files, and not tables.
    file_count: int = Field(ge=0)
    domains: list[str]
    partition: str | None
    reason_id: str | None = None
    reason: str | None = None
    # Set when this is a whole backfill. ``run_id`` is then the run it is on, or its latest.
    backfill: BackfillProgress | None = None


# -- reading -------------------------------------------------------------------------------


@dataclass(slots=True)
class Table:
    """One table or export of the environment, for counting, finding and mapping."""

    domain: str
    # Who looks after it.
    owner: str | None
    late: bool
    loaded: bool
    # Tables built from this one, and the tables and outside sources it is built from.
    feeds: list[str]
    built_from: list[str] = field(default_factory=list)
    description: str | None = None
    # Someone wrote the description; phlo did not make it up from the file's name.
    described: bool = False
    layer: Layer | None = None
    relation: str | None = None
    updated_at: datetime | None = None
    columns: tuple[str, ...] = ()
    reports: tuple[str, ...] = ()
    kind: AssetKind = "table"
    # It loads one day, or another partition, at a time.
    partitioned: bool = False
    # It is late after this long without a load, and where that is written.
    late_after_seconds: float | None = None
    late_after_from: v1_assets.LimitPlace | None = None
    turned_off: bool = False

    @property
    def owned(self) -> bool:
        return self.owner is not None


# A run's partition, by the names that orchestrators tag it with.
_PARTITION_TAGS = ("phlo/partition", "dagster/partition")


@dataclass(slots=True)
class SeenRun:
    """A run with what the journal knows about it."""

    run: Run
    record: RunRecord | None
    tables: tuple[str, ...]
    # Why each table failed; ``None`` when a run failed and nothing says why yet.
    reasons: dict[str, Reason] = field(default_factory=dict)
    held: dict[str, Reason] = field(default_factory=dict)
    # Why a run failed that has no tables to hold the reason against.
    job_reason: Reason | None = None

    @property
    def state(self) -> RunState:
        return STATES[self.run.status]

    @property
    def partition(self) -> str | None:
        recorded = self.record.partition if self.record is not None else None
        tagged = (self.run.tags.get(tag) for tag in _PARTITION_TAGS)
        return recorded or next((partition for partition in tagged if partition), None)

    @property
    def backfill(self) -> BackfillIdentity | None:
        """The backfill it is a part of."""
        native = self.run.tags.get("dagster/backfill")
        return backfill_of(self.run.tags) or (BackfillIdentity(native) if native else None)

    @property
    def moment(self) -> datetime:
        return self.run.ended_at or self.run.started_at or self.run.created_at

    @property
    def why(self) -> list[Reason]:
        """Every reason the run failed."""
        return [*self.reasons.values(), *([self.job_reason] if self.job_reason else [])]


@dataclass(slots=True)
class Stop:
    """A table or job that a reason stopped, and what has happened to it since."""

    reason: Reason
    seen: SeenRun
    state: TableState


# A table, and the partition of it that a run was for when it loads one at a time.
Part = tuple[str, str | None]


def worst(stops: Iterable[Stop]) -> Stop:
    """What says most about a table that stopped more than once: what still waits, then the latest."""
    order: tuple[TableState, ...] = ("recovered", "replaced", "retrying", "held", "failed")
    return max(stops, key=lambda stop: (order.index(stop.state), stop.seen.moment))


@dataclass(slots=True)
class Scene:
    env: Environment
    observed_at: datetime
    since: datetime
    complete: bool
    runs: list[SeenRun]
    tables: dict[str, Table]
    # How each table that failed is doing now.
    stops: dict[str, Stop] = field(default_factory=dict)
    # Everything that each reason stopped, by the id of the reason.
    parts: dict[str, dict[Part, Stop]] = field(default_factory=lambda: defaultdict(dict))
    # Jobs that failed in a run without tables.
    jobs: dict[str, Stop] = field(default_factory=dict)
    last_worked: dict[str, datetime] = field(default_factory=dict)
    # Runs from before ``since`` that belong to a backfill with a run after it.
    earlier: list[SeenRun] = field(default_factory=list)
    # What failed and is no longer in the project, by the id of the reason.
    gone: Counter[str] = field(default_factory=Counter)
    # Since when each reason stops something without a break, by its id.
    began: dict[str, datetime] = field(default_factory=dict)

    def stands(self, reason_id: str) -> bool:
        """Whether a reason still stops a table or a job."""
        its_jobs = (stop for stop in self.jobs.values() if stop.reason.id == reason_id)
        return any(
            stop.state not in OVER for stop in chain(self.parts[reason_id].values(), its_jobs)
        )

    def note_failure(self, reason: Reason, seen: SeenRun) -> None:
        """Remember when a reason began to stop things. A failure while it does is no news."""
        if not self.stands(reason.id):
            self.began[reason.id] = seen.moment

    def part(self, seen: SeenRun, asset: str) -> Part:
        """What a run was to load of a table."""
        known = self.tables.get(asset)
        return asset, seen.partition if known is not None and known.partitioned else None

    def domain(self, asset: str) -> str:
        known = self.tables.get(asset)
        return known.domain if known is not None else NO_DOMAIN

    def is_in(self, domain: str, assets: Iterable[str]) -> bool:
        """Whether some of these are in a domain, however someone wrote it."""
        return any(same_domain(domain, self.domain(asset)) for asset in assets)

    def kind(self, asset: str) -> AssetKind:
        known = self.tables.get(asset)
        return known.kind if known is not None else "table"

    def files(self, assets: Iterable[str]) -> int:
        """How many of these are exported files."""
        return count_files(self.tables, assets)

    def only_tables(self) -> dict[str, Table]:
        """What the environment holds, without the files that leave it."""
        return {asset: table for asset, table in self.tables.items() if table.kind == "table"}

    def never_loaded(self, asset: str) -> bool:
        table = self.tables.get(asset)
        return table is not None and not table.loaded and asset not in self.last_worked

    def standing(self, asset: str) -> TableStanding:
        """How a table is doing now."""
        if self.tables[asset].turned_off:
            return "off"
        stop = self.stops.get(asset)
        if stop is not None and stop.state not in OVER:
            return "stopped"
        if self.tables[asset].late:
            return "late"
        if self.never_loaded(asset):
            return "never_loaded"
        return "up_to_date"

    def updated_at(self, asset: str) -> datetime | None:
        """When a table was last loaded."""
        moments = (self.tables[asset].updated_at, self.last_worked.get(asset))
        return max((moment for moment in moments if moment is not None), default=None)

    def domains(self, assets: Iterable[str]) -> list[str]:
        return sorted({self.domain(asset) for asset in assets}, key=domain_order) or [NO_DOMAIN]


@dataclass(frozen=True, slots=True)
class Grid:
    """The columns runs are counted in: whole hours, quarters of a day, or days."""

    start: datetime
    width: int
    count: int

    @classmethod
    def over(cls, scene: Scene) -> Grid:
        # The first column starts before ``since``, so every run is in the
        # column its clock time says: a whole day touches 25 clock hours.
        hours = (scene.observed_at - scene.since) / timedelta(hours=1)
        width = 3600 if hours <= 24 else 6 * 3600 if hours <= 168 else 24 * 3600
        first = scene.since.timestamp() // width * width
        last = scene.observed_at.timestamp() // width * width
        return cls(datetime.fromtimestamp(first, UTC), width, int((last - first) // width) + 1)

    def column(self, moment: datetime) -> int:
        # A run may have been created just after the scene was observed.
        # A backfill that goes on may have been asked for before the first column.
        column = int((moment - self.start).total_seconds() // self.width)
        return min(max(column, 0), self.count - 1)

    def count_runs(self, runs: Iterable[tuple[datetime, bool]]) -> list[ActivityBucket]:
        """How many runs each column has by when they were asked for, and how many failed."""
        found = [ActivityBucket(runs=0, failed=0) for _ in range(self.count)]
        for created_at, failed in runs:
            bucket = found[self.column(created_at)]
            bucket.runs += 1
            bucket.failed += failed
        return found


# How many seconds old the list of tables can be.
_INVENTORY_KEPT = 300
_histories: dict[tuple[str, str], RunHistory[Run]] = {}
_inventories: Kept[dict[str, Table]] = Kept(fresh=30, kept=_INVENTORY_KEPT)
# What the kept lists of tables were read with. It is another object once a file changed.
_descriptions: Mapping[str, Described] | None = None
# The name in the store of each table that was ever read, which a file can call it by.
_relations: dict[str, str | None] = {}
# A finished run's error does not change, so each is asked for once.
_orchestrator_reasons: dict[tuple[str, str, str], Reason] = {}


def forget_tables() -> None:
    """Read the list of tables again on the next request: it has just changed."""
    _inventories.forget()


def forget() -> None:
    """Drop everything remembered between requests."""
    _histories.clear()
    _inventories.forget()
    _orchestrator_reasons.clear()


def history(target: EnvironmentTarget) -> RunHistory[Run]:
    location, ref = target.dagster_location, target.nessie_ref

    async def read_run(run_id: str) -> Run | None:
        try:
            run, _ = await v1_jobs._scoped_run(run_id, location, ref)
        except NotFoundError:
            return None
        return run

    async def read_page(limit: int, cursor: str | None) -> tuple[list[Run], str | None]:
        return await v1_jobs._run_page(location, ref, limit, cursor)

    key = (location, ref)
    if key not in _histories:
        _histories[key] = RunHistory(read_page=read_page, read_run=read_run)
    return _histories[key]


def _column_names(node: dict[str, Any], ref: str) -> tuple[str, ...]:
    try:
        return tuple(column.name for column in v1_assets.node_columns(node, ref)[0])
    except BadGatewayError:
        # One table with a schema nobody can read must not hide all the others.
        logger.warning("table_columns_unreadable", asset=node.get("id"), exc_info=True)
        return ()


async def _read_inventory(
    request: Request, env: Environment, allowed: frozenset[str]
) -> dict[str, Table]:
    target = _target(request, env, allowed_query=allowed)
    nodes = await v1_assets._asset_nodes(request, env, allowed_query=allowed)
    assets = [v1_assets._asset_view(node, target.nessie_ref) for node in nodes]
    columns = {
        asset.id: _column_names(node, target.nessie_ref)
        for asset, node in zip(assets, nodes, strict=True)
    }
    try:
        policies, defaults = await run_sync(v1_assets._freshness_policy_inputs, request, env)
    except BackendUnavailableError:
        # How often each table should load is declared with it. Limits changed in Observatory are
        # in a database that may be down, and what failed must be readable then most of all.
        logger.warning("freshness_limits_unavailable", exc_info=True)
        policies, defaults = {}, None
    moment = datetime.now(UTC)
    feeds: dict[str, list[str]] = defaultdict(list)
    for asset in assets:
        for parent in asset.dependencies:
            feeds["/".join(parent)].append(asset.id)
    limits = {asset.id: v1_assets.freshness_limit(asset, policies, defaults) for asset in assets}
    return {
        asset.id: Table(
            domain=asset.domain or NO_DOMAIN,
            owner=asset.owner,
            late=v1_assets._freshness_state(asset, policies, defaults, moment)[0] == "stale",
            # Some engines keep no history an environment can be shown; the
            # table's own latest snapshot also says that it has been loaded.
            loaded=(asset.last_materialization_at or asset.freshness_observed_at) is not None,
            feeds=feeds[asset.id],
            built_from=["/".join(parent) for parent in asset.dependencies],
            description=asset.description,
            described=bool(asset.description)
            and not tag_list_declares(node.get("tags"), DESCRIPTION_TAG, GENERATED),
            layer=asset.layer,
            relation=asset.relation,
            updated_at=asset.last_materialization_at or asset.freshness_observed_at,
            columns=columns[asset.id],
            reports=tuple(asset.reports),
            kind="file" if asset.exported is not None else "table",
            partitioned=node.get("isPartitioned") is True,
            late_after_seconds=limits[asset.id][0],
            late_after_from=limits[asset.id][1],
            turned_off=asset.turned_off,
        )
        for asset, node in sorted(zip(assets, nodes, strict=True), key=lambda found: found[0].id)
        if not asset.is_source
    }


async def inventory(
    request: Request, env: Environment, target: EnvironmentTarget, allowed: frozenset[str]
) -> dict[str, Table]:
    """The environment's tables, and the files it exports.

    Listing hundreds of tables takes the orchestrator seconds. A list a few
    minutes old still says which domain a table belongs to, so it is used while
    a newer one is read. What the project's ``descriptions/`` say counts at once,
    also when a command or an editor wrote it: a table that was turned off must
    not be called stopped until the list is read again.
    """
    global _descriptions  # noqa: PLW0603  # Reason: what the kept lists were read with.
    said = await run_sync(project_descriptions, project_root())
    if said is not _descriptions:
        _descriptions = said
        _inventories.forget()
    tables = await _inventories.get(
        (target.dagster_location, target.nessie_ref), lambda: _read_inventory(request, env, allowed)
    )
    _relations.update((asset, table.relation) for asset, table in tables.items())
    return tables


def turned_off_when_last_read(root: Path) -> set[str]:
    """What the project turns off now, by the tables that were last read.

    For when the orchestrator cannot be asked which table goes by which name.
    """
    return {
        asset
        for asset, relation in _relations.items()
        if (said := described(root, relation, asset)) is not None and said.turned_off
    }


def is_gone(tables: Mapping[str, Table], run: Run, asset: str) -> bool:
    """Whether a run was for something that is no longer in the project.

    ``asset`` is one that the run was asked for or recorded, so it was in the project then.
    What is newer than the list can be is not in it yet. With no list at all, the project
    did not load.
    """
    return (
        bool(tables)
        and asset not in tables
        and datetime.now(UTC) - run.created_at > timedelta(seconds=_INVENTORY_KEPT)
    )


def _deepest(error: v1_jobs.RunError) -> v1_jobs.RunError:
    while error.causes:
        error = error.causes[0]
    return error


async def orchestrator_reason(run: Run, target: EnvironmentTarget) -> Reason:
    """Why a run failed, from the orchestrator's own events.

    A run whose process died, or that never got as far as a step, left nothing
    in the journal.
    """
    key = (target.dagster_location, target.nessie_ref, run.run_id)
    known = _orchestrator_reasons.get(key)
    if known is not None:
        return known
    found: v1_jobs.RunError | None = None
    said = ""
    cursor: str | None = None
    try:
        for _ in range(5):
            _, value = await v1_jobs._scoped_run(
                run.run_id, target.dagster_location, target.nessie_ref, 1000, cursor
            )
            events, more, cursor = v1_jobs._events(value, 1000)
            for event in events:
                if event.error is not None and found is None:
                    found = event.error
                if "FAILURE" in event.event_type and event.message:
                    said = event.message
            if not more or not cursor:
                break
    except (BackendUnavailableError, BadGatewayError, NotFoundError):
        return _reason_from(None, "", run)
    reason = _reason_from(found, said, run)
    if len(_orchestrator_reasons) > 5000:
        _orchestrator_reasons.clear()
    _orchestrator_reasons[key] = reason
    return reason


def _reason_from(error: v1_jobs.RunError | None, said: str, run: Run) -> Reason:
    names = ["/".join(path) for path in run.selected_assets]
    deepest = _deepest(error) if error is not None else None
    message = (deepest.message if deepest else said).strip()
    return reason_for(
        Cause(
            step=names[0] if len(names) == 1 else run.job_id,
            stage=None,
            error_type=deepest.class_name if deepest else None,
            message=message or "The run failed without saying why",
        ),
        names,
    )


async def _explain(scene: Scene, target: EnvironmentTarget) -> None:
    """Give every failed run its reasons."""
    unexplained = [
        seen
        for seen in scene.runs
        if seen.state == "failed" and not (seen.record and seen.record.reasons)
    ]
    asked = unexplained[:_ORCHESTRATOR_REASONS]
    slots = asyncio.Semaphore(8)

    async def ask(seen: SeenRun) -> Reason:
        async with slots:
            return await orchestrator_reason(seen.run, target)

    answers = await asyncio.gather(*(ask(seen) for seen in asked))
    asked_about = {seen.run.run_id: answer for seen, answer in zip(asked, answers, strict=True)}
    for seen in scene.runs:
        if seen.state != "failed":
            continue
        if seen.record and seen.record.reasons:
            recorded = seen.record.reasons
            reported = {table.asset for table in seen.record.tables}
            first = next(iter(recorded.values()))
            seen.reasons = {
                asset: reason
                for asset, reason in recorded.items()
                if asset in reported or asset in seen.tables
            }
            if not seen.reasons:
                # A failure outside any table is recorded under the step it was in. It
                # stopped the tables that were still to load, or only the job.
                loaded = {table.asset for table in seen.record.tables if table.status == "ok"}
                waiting = (asset for asset in seen.tables if asset not in loaded)
                seen.reasons = dict.fromkeys(waiting, first)
            seen.job_reason = None if seen.reasons else first
            # Asked for, but never tried: an earlier table in the run failed.
            seen.held = {
                asset: first
                for asset in seen.tables
                if asset not in reported and asset not in seen.reasons
            }
        else:
            reason = asked_about.get(seen.run.run_id) or _reason_from(None, "", seen.run)
            seen.reasons = dict.fromkeys(seen.tables, reason)
            seen.job_reason = None if seen.tables else reason


def _covers(worked: Part, stopped: Part) -> bool:
    """Whether a load made up for a failed one. Another day of the same table does not."""
    return worked[0] == stopped[0] and (
        worked[1] == stopped[1] or worked[1] is None or stopped[1] is None
    )


def _worked(seen: SeenRun) -> Iterable[str]:
    """The tables that a finished run loaded, which can be some of those it was for."""
    if seen.state == "worked":
        return seen.tables
    if seen.record is not None and seen.state in {"failed", "cancelled"}:
        return [table.asset for table in seen.record.tables if table.status == "ok"]
    return ()


# What each table still lacks, by table.
Current = dict[str, dict[Part, Stop]]


def _stop(scene: Scene, current: Current, part: Part, stop: Stop) -> None:
    """Note that a load failed, or had no turn. What it failed for before is over by that."""
    scene.note_failure(stop.reason, stop.seen)
    for stops in scene.parts.values():
        if (earlier := stops.get(part)) is not None:
            earlier.state = "replaced"
    scene.parts[stop.reason.id][part] = current[part[0]][part] = stop


def _make_up(scene: Scene, current: Current, loaded: Part) -> None:
    """Note that a load worked, and which failed ones it makes up for."""
    for part in [part for part in current[loaded[0]] if _covers(loaded, part)]:
        del current[part[0]][part]
        for stops in scene.parts.values():
            if part in stops:
                stops[part].state = "recovered"


def _follow(scene: Scene) -> None:
    """Say what state each table and job that failed is in now."""
    current: Current = defaultdict(dict)
    for seen in sorted(scene.runs, key=lambda item: item.moment):
        for asset in _worked(seen):
            scene.last_worked[asset] = seen.moment
            _make_up(scene, current, scene.part(seen, asset))
        for asset, reason in seen.held.items():
            part = scene.part(seen, asset)
            if part not in current[asset]:
                _stop(scene, current, part, Stop(reason, seen, "held"))
        for asset, reason in seen.reasons.items():
            _stop(scene, current, scene.part(seen, asset), Stop(reason, seen, "failed"))
        if seen.job_reason is not None:
            scene.note_failure(seen.job_reason, seen)
            scene.jobs[seen.run.job_id] = Stop(seen.job_reason, seen, "failed")
        elif seen.state == "worked" and seen.run.job_id in scene.jobs:
            scene.jobs[seen.run.job_id].state = "recovered"
    for seen in scene.runs:
        if seen.state in {"running", "waiting"}:
            _retry(scene, seen, current)


def _retry(scene: Scene, seen: SeenRun, current: Current) -> None:
    """Note what a run at work, or in line, is loading again."""
    results = seen.record.tables if seen.record is not None else ()
    failed_again = {table.asset for table in results if table.status == "failed"}
    again = [
        stop
        for asset in seen.tables
        if asset not in failed_again
        for part, stop in current.get(asset, {}).items()
        if _covers(scene.part(seen, asset), part)
    ]
    if (job := scene.jobs.get(seen.run.job_id)) is not None:
        again.append(job)
    for stop in again:
        if stop.state in {"failed", "held"} and seen.run.created_at >= stop.seen.run.created_at:
            stop.state = "retrying"


def _sum_up(scene: Scene) -> None:
    """Say how each table is.

    Nothing is held against what is no longer in the project, or what someone turned off.
    """
    off = {asset for asset, table in scene.tables.items() if table.turned_off}
    stops: dict[str, list[Stop]] = defaultdict(list)
    for reason_id, parts in scene.parts.items():
        gone = {
            asset
            for (asset, _), stop in parts.items()
            if is_gone(scene.tables, stop.seen.run, asset)
        }
        scene.gone[reason_id] += len(gone)
        for part, stop in list(parts.items()):
            if part[0] in gone or part[0] in off:
                del parts[part]
            else:
                stops[part[0]].append(stop)
    scene.stops = {asset: worst(found) for asset, found in stops.items()}


def _seen(runs: Iterable[Run], records: Mapping[str, RunRecord]) -> list[SeenRun]:
    found = []
    for run in runs:
        record = records.get(run.run_id)
        selected = tuple("/".join(path) for path in run.selected_assets)
        found.append(
            SeenRun(
                run=run,
                record=record,
                tables=selected
                or (tuple(table.asset for table in record.tables) if record is not None else ()),
            )
        )
    return found


async def _earlier_parts(
    scene: Scene, target: EnvironmentTarget, root: Path | None
) -> list[SeenRun]:
    """The runs from before the scene of backfills that go on in it, so that none looks undone."""
    begun = {
        whole.id: whole.started_at
        for seen in scene.runs
        if (whole := seen.backfill) is not None
        and whole.started_at is not None
        and whole.started_at < scene.since
    }
    if not begun:
        return []
    since = max(min(begun.values()), scene.observed_at - _LONGEST_BACKFILL)
    (runs, _), records = await asyncio.gather(
        history(target).since(since), run_sync(records_since, root, since)
    )
    return [
        seen
        for seen in _seen((run for run in runs if run.created_at < scene.since), records)
        if (whole := seen.backfill) is not None and whole.id in begun
    ]


async def read_scene(
    request: Request, env: Environment, target: EnvironmentTarget, hours: int, allowed: frozenset
) -> Scene:
    observed = datetime.now(UTC)
    since = observed - timedelta(hours=hours)
    root = journal.journal_root(project_root())
    (runs, complete), tables, records = await asyncio.gather(
        history(target).since(since),
        inventory(request, env, target, allowed),
        run_sync(records_since, root, since),
    )
    scene = Scene(env, observed, since, complete, _seen(runs, records), tables)
    scene.earlier = await _earlier_parts(scene, target, root)
    await _explain(scene, target)
    _follow(scene)
    _sum_up(scene)
    return scene


def load_of(run: Run, record: RunRecord | None, asset: str) -> RunState:
    """How a run went for one of its tables, which can differ from how the run ended."""
    status = next((t.status for t in record.tables if t.asset == asset), None) if record else None
    if status == "ok":
        return "worked"
    return "failed" if status == "failed" else STATES[run.status]


def _result_of(record: RunRecord | None, asset: str) -> TableResult | None:
    return next((t for t in record.tables if t.asset == asset), None) if record else None


Tries = Mapping[str, list[tuple[Run, RunRecord | None]]]


def _sizes_of(target: EnvironmentTarget, latest: Tries) -> dict[str, dict[str, LoadSize]]:
    root = project_root()
    return {
        # Runs note them by phlo's own name of the asset, with dots.
        asset: sizes(
            root, target.nessie_ref, asset.replace("/", "."), {run.run_id for run, _ in tries}
        )
        for asset, tries in latest.items()
    }


def _table_load(
    seen: Run, record: RunRecord | None, asset: str, size: LoadSize | None
) -> TableLoad:
    result = _result_of(record, asset)
    usual = None
    if size is not None and size.low is not None and size.high is not None:
        usual = UsualRows(low=size.low, high=size.high)
    return TableLoad(
        run_id=seen.run_id,
        state=load_of(seen, record, asset),
        at=seen.ended_at or seen.started_at or seen.created_at,
        rows=result.rows if result else None,
        rows_after=size.rows if size is not None and size.counted else None,
        usual_rows=usual,
        unusual=size is not None and size.odd is not None,
        checks_passed=result.checks_passed if result else 0,
        checks_failed=result.checks_failed if result else 0,
    )


async def latest_loads(target: EnvironmentTarget) -> dict[str, list[TableLoad]]:
    """The latest tries at loading each table in the last week, oldest first."""
    since = datetime.now(UTC) - timedelta(hours=LOADS_HOURS)
    (runs, _), records = await asyncio.gather(
        history(target).since(since),
        run_sync(records_since, journal.journal_root(project_root()), since),
    )
    latest: dict[str, list[tuple[Run, RunRecord | None]]] = defaultdict(list)
    # Those that wait have not been tried. The runs of a backfill are all created at once, so
    # which of them are the latest shows only from when they ran.
    tried = [run for run in runs if STATES[run.status] != "waiting"]
    for run in sorted(tried, key=lambda run: run.started_at or run.created_at, reverse=True):
        record = records.get(run.run_id)
        tables = ["/".join(path) for path in run.selected_assets] or [
            table.asset for table in (record.tables if record else ())
        ]
        for asset in dict.fromkeys(tables):
            if len(latest[asset]) < LATEST_LOADS:
                latest[asset].append((run, record))
    found = await run_sync(_sizes_of, target, latest)
    return {
        asset: sorted(
            (_table_load(run, record, asset, found[asset].get(run.run_id)) for run, record in seen),
            key=lambda load: load.at,
        )
        for asset, seen in latest.items()
    }


def downstream(tables: Mapping[str, Table], start: set[str]) -> set[str]:
    """Every table built from these ones, however far on."""
    found: set[str] = set()
    waiting = list(start)
    while waiting:
        table = tables.get(waiting.pop())
        for asset in table.feeds if table is not None else ():
            if asset not in found and asset not in start:
                found.add(asset)
                waiting.append(asset)
    return found


# -- summaries ---------------------------------------------------------------------------------


def domain_order(domain: str) -> tuple[bool, str]:
    """By name, and what has no domain last."""
    return domain == NO_DOMAIN, domain.casefold()


def count_files(tables: Mapping[str, Table], assets: Iterable[str]) -> int:
    return sum(asset in tables and tables[asset].kind == "file" for asset in assets)


def domain_counts(scene: Scene, assets: set[str]) -> list[DomainCount]:
    counts = Counter(scene.domain(asset) for asset in assets)
    files = Counter(scene.domain(asset) for asset in assets if scene.kind(asset) == "file")
    names: dict[str, list[str]] = defaultdict(list)
    for asset in sorted(assets):
        names[scene.domain(asset)].append(asset)
    return [
        DomainCount(
            domain=domain, count=count, files=files[domain], names=names[domain][:LISTED_TABLES]
        )
        for domain, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def _by_table(parts: Mapping[Part, Stop]) -> dict[str, Stop]:
    stops: dict[str, list[Stop]] = defaultdict(list)
    for (asset, _), stop in parts.items():
        stops[asset].append(stop)
    return {asset: worst(found) for asset, found in stops.items()}


def missing_parts(parts: Mapping[Part, Stop], asset: str | None = None) -> dict[str, Stop]:
    """The partitions that a table, or all of them, still lack, oldest first."""
    return {
        partition: stop
        for (table, partition), stop in sorted(
            parts.items(), key=lambda item: (item[0][1] or "", item[0][0])
        )
        if partition and stop.state not in OVER and asset in {None, table}
    }


def failure_reasons(scene: Scene) -> list[tuple[FailureReason, dict[str, Stop]]]:
    """The reasons runs failed, those still stopping the most first."""
    runs: dict[str, list[SeenRun]] = defaultdict(list)
    shown: dict[str, Reason] = {}
    for seen in scene.runs:
        for reason in {reason.id: reason for reason in seen.why}.values():
            runs[reason.id].append(seen)
            shown.setdefault(reason.id, reason)
    stops = {reason_id: _by_table(parts) for reason_id, parts in scene.parts.items()}
    columns = Grid.over(scene)
    by_table: dict[str, dict[str, SeenRun]] = defaultdict(dict)
    by_job: dict[str, dict[str, SeenRun]] = defaultdict(dict)
    for seen in scene.runs:
        by_job[seen.run.job_id][seen.run.run_id] = seen
        for asset in seen.tables:
            by_table[asset][seen.run.run_id] = seen
    found = []
    for reason_id, failed in runs.items():
        reason, stopped = shown[reason_id], stops.get(reason_id, {})
        moments = [seen.moment for seen in failed]
        standing = [asset for asset, stop in stopped.items() if stop.state not in OVER]
        lacking = list(missing_parts(scene.parts.get(reason_id, {})))
        affected = standing or [
            asset
            for seen in failed
            for asset in seen.reasons
            if seen.reasons[asset].id == reason_id and not is_gone(scene.tables, seen.run, asset)
        ]
        its_jobs = {job: stop for job, stop in scene.jobs.items() if stop.reason.id == reason_id}
        failed_ids = {seen.run.run_id for seen in failed}
        tried = {seen.run.run_id: seen for seen in failed}
        for asset in affected:
            tried |= by_table[asset]
        for job in its_jobs:
            tried |= by_job[job]
        found.append(
            (
                FailureReason(
                    id=reason.id,
                    kind=reason.kind,
                    title=reason.title,
                    detail=reason.detail,
                    subject=reason.subject,
                    error_type=reason.error_type,
                    file=reason.file,
                    line=reason.line,
                    stage=reason.stage,
                    first_failed_at=min(moments),
                    last_failed_at=max(moments),
                    latest_run_id=max(failed, key=lambda seen: seen.moment).run.run_id,
                    run_count=len(failed),
                    stopped_count=len(standing),
                    recovered_count=sum(stop.state == "recovered" for stop in stopped.values()),
                    replaced_count=sum(stop.state == "replaced" for stop in stopped.values()),
                    gone_count=scene.gone[reason_id],
                    retrying_count=sum(stopped[asset].state == "retrying" for asset in standing),
                    never_loaded_count=sum(scene.never_loaded(asset) for asset in standing),
                    domains=domain_counts(scene, set(affected)),
                    affected=sorted(set(affected))[:LISTED_TABLES],
                    missing=lacking[:LISTED_TABLES],
                    missing_count=len(lacking),
                    jobs=[
                        ReasonJob(job_id=job, state=stop.state, run_id=stop.seen.run.run_id)
                        for job, stop in sorted(its_jobs.items())
                    ],
                    buckets=columns.count_runs(
                        (seen.run.created_at, run_id in failed_ids)
                        for run_id, seen in tried.items()
                    ),
                ),
                stopped,
            )
        )
    found.sort(
        key=lambda item: (
            item[0].stopped_count + sum(job.state != "recovered" for job in item[0].jobs),
            item[0].run_count,
            item[0].last_failed_at,
        ),
        reverse=True,
    )
    return found


def moment_of(stamp: str) -> datetime | None:
    """A journal time as a moment."""
    return normal.parse_time(stamp) if stamp else None


def journal_root() -> Path | None:
    """Where this project's run journal is, if it keeps one."""
    return journal.journal_root(project_root())
