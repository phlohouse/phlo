"""Run one launch as a DBOS workflow, in this process.

One launch is one process and one DBOS executor. The executor's id and
application version are the launch's id, so when a process starts the same
launch again DBOS recovers exactly that launch, reusing every step that
finished, and no other process ever picks its work up.

The launch workflow takes its runs in order. Each run starts one child
workflow per unit (an asset, or a provider group) at once; a unit waits for
the units upstream of it, then builds its assets and runs their checks, each
as a DBOS step. A unit downstream of a failed one is skipped, the others go on.

A launch planned with ``parallel`` starts some runs ahead of their turn. Only
units that stage their source before they write do anything then; each waits
for every earlier run to end before it touches a table, so tables change in
the same order as they would one run at a time.

DBOS replays a workflow by position, so the workflows here only branch on what
steps and child workflows returned. Waiting (for upstream units, for a place,
for an asset another launch is writing) happens between steps and is not
recorded: a resumed launch simply waits again.
"""

from __future__ import annotations

import math
import os
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable, Collection, Generator, Mapping
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import Any

import phlo.telemetry as phlo_observe
from dbos import DBOS, DBOSConfig, SetWorkflowID
from dbos import error as dbos_error
from phlo.capabilities.write_turn import write_turn
from phlo.exceptions import PhloInfrastructureError
from phlo.logging import get_logger
from phlo.orchestrators.asset_selection import reachable
from sqlalchemy.exc import OperationalError

from phlo_dbos import reporting, steps, wap
from phlo_dbos.calls import Calls, GroupFailed, LaunchStopped, StepFailed, not_counted
from phlo_dbos.locks import FileLocks, Locks, PostgresLocks, acquire_within
from phlo_dbos.project import Project
from phlo_dbos.settings import DbosSettings, get_settings
from phlo_dbos.store import Store

logger = get_logger(__name__)

Emit = Callable[[dict[str, Any]], None]

DEFAULT_RETRY_DELAY_SECONDS = 30
SUCCESS, FAILED, SKIPPED, CANCELLED = "success", "failed", "skipped", "cancelled"
# How soon a launch notices that someone asked for it to be cancelled.
CANCEL_CHECK_SECONDS = 1.0
# How long a runner waits for a contested launch lock before reporting LaunchBusy.
CLAIM_WAIT_SECONDS = 2.0
# How soon a run that started ahead notices that it may write.
TURN_CHECK_SECONDS = 0.05
# How often a resumed launch polls DBOS for a recovered workflow's result.
RESULT_POLL_SECONDS = 0.2
# How often it does so for a unit that is known to have ended, and how long it waits to hear that.
JUST_ENDED_POLL_SECONDS = 0.01
HEARD_WITHIN_SECONDS = 60.0
# How often a launch waiting for its staging ref judges what is in its way.
SETTLE_SECONDS = 15.0
EXIT_CANCELLED = 130
EXIT_INTERRUPTED = 143


def launch_lock(launch_id: str) -> str:
    """The lock the runner of a launch holds for its whole life."""
    return f"launch:{launch_id}"


def open_store(settings: DbosSettings | None = None) -> Store:
    """The project's run database, with its tables created."""
    store = Store((settings or get_settings()).database_url, _scope())
    try:
        store.create()
    except OperationalError as error:
        store.close()
        raise PhloInfrastructureError(
            message=f"The run database did not answer: {error.orig}",
            suggestions=["Check that the database is up and that PHLO_DBOS_DATABASE_URL is right."],
        ) from error
    return store


def _scope() -> str:
    """What tells this project's records and locks from another's on the same database."""
    from phlo.config.env import resolve_project_root

    return reporting.project_name() or str(resolve_project_root(None))


def open_locks(store: Store, on_lost: Callable[[], None] = lambda: None) -> Locks:
    """The project's locks, kept where the run database is."""
    if store.is_sqlite:
        database = store.engine.url.database
        return FileLocks(Path(database).parent / "locks" if database else Path(".phlo/dbos/locks"))
    return PostgresLocks(store.engine, store.schema, on_lost)


class Session:
    """The launch this process is running."""

    def __init__(
        self,
        *,
        launch: Mapping[str, Any],
        project: Project,
        store: Store,
        locks: Locks,
        emit: Emit,
        concurrency: int,
        signals: Collection[int] = (),
    ) -> None:
        self.launch_id: str = launch["launch_id"]
        self.plan: dict[str, Any] = launch["plan"]
        self.project = project
        self.store = store
        self.locks = locks
        self.calls = Calls(signals)
        # Whether DBOS has the launch; until then it may be waiting for its turn.
        self.begun = False
        # When it was last looked up whether someone asked to cancel it.
        self.looked = 0.0
        self._emit = emit
        self._emit_guard = threading.Lock()
        self._places = threading.Semaphore(concurrency)
        self._outcomes: dict[tuple[int, int], Future[str]] = {}
        self._runs_ended = [threading.Event() for _ in self.plan["runs"]]
        self._broke = threading.Event()
        self._outcomes_guard = threading.Lock()

    def emit(self, event: str, **values: Any) -> None:
        """Tell whoever started this process what happened."""
        with self._emit_guard, suppress(OSError, ValueError):
            # A terminal that closed must not end the launch it was watching.
            self._emit({"event": event, "launch_id": self.launch_id, **values})

    def label(self, run: int, assets: list[str]) -> str:
        """What a unit is called to whoever watches: by its day too, where days overlap."""
        day = self.plan["runs"][run]["partition"]
        named = ", ".join(assets)
        return f"{named} for {day}" if self.plan.get("parallel", 1) > 1 and day else named

    def outcome(self, run: int, unit: int) -> Future[str]:
        """Where a unit's outcome appears."""
        with self._outcomes_guard:
            return self._outcomes.setdefault((run, unit), Future())

    def run_ended(self, run: int) -> None:
        """Let the next run write."""
        self._runs_ended[run].set()

    def give_up(self) -> None:
        """Let no run write any more: the launch broke before it came to them."""
        self._broke.set()

    def wait_for_turn(self, run: int) -> None:
        """Return once every earlier run has ended."""
        while run and not self._runs_ended[run - 1].is_set():
            if self._broke.is_set():
                raise LaunchStopped("its launch broke off before its turn")
            self.calls.pause()
            self._runs_ended[run - 1].wait(TURN_CHECK_SECONDS)

    def remember_finished_units(self) -> None:
        """Take over the outcomes of units an earlier process finished."""
        by_run = {run["run_id"]: number for number, run in enumerate(self.plan["runs"])}
        states: dict[tuple[int, int], set[str]] = {}
        for row in self.store.assets_of(self.launch_id):
            states.setdefault((by_run[row["run_id"]], row["unit"]), set()).add(row["state"])
        for (run, unit), ended in states.items():
            # A group whose record was only half written is finished first.
            if ended <= {SUCCESS, FAILED, SKIPPED}:
                self.outcome(run, unit).set_result(FAILED if FAILED in ended else SUCCESS)

    def _needed(self, run: int, unit: int) -> dict[str, dict[str, dict[str, Any]]]:
        """For each asset of the unit, how the assets that it needs ended.

        An asset without partitions is built by a run of its own, and the later
        runs of the launch need it too.
        """
        planned = self.plan["runs"][run]
        edges = {key: set(spec.deps) for key, spec in self.project.assets.items()}
        assets = planned["units"][unit]["assets"]
        earlier = {ran["run_id"] for ran in self.plan["runs"][:run]}
        ended = {
            row["asset"]: row
            for row in self.store.assets_of(self.launch_id)
            if row["asset"] not in assets
            and (
                row["run_id"] == planned["run_id"]
                or (row["run_id"] in earlier and self._unpartitioned(row["asset"]))
            )
        }
        return {
            asset: {key: ended[key] for key in reachable({asset}, edges) if key in ended}
            for asset in assets
        }

    def missing_upstream(self, run: int, unit: int) -> dict[str, str]:
        """The unit's assets that cannot be built, and why: one they need was not built.

        The rest of a group does not need it, and is built without them.
        """
        missing: dict[str, str] = {}
        for asset, needed in self._needed(run, unit).items():
            states = {row["state"] for row in needed.values()}
            if states - {SUCCESS, SKIPPED}:
                missing[asset] = "an asset upstream of it failed"
            elif SKIPPED in states:
                missing[asset] = "an asset upstream of it was skipped"
        return missing

    def failed_before(self, run: int, unit: int) -> bool:
        """Whether an earlier run failed to build something the unit needs."""
        own = self.plan["runs"][run]["run_id"]
        return any(
            row["state"] == FAILED and row["run_id"] != own
            for needed in self._needed(run, unit).values()
            for row in needed.values()
        )

    def _unpartitioned(self, asset: str) -> bool:
        spec = self.project.assets.get(asset)
        return spec is not None and spec.partitions is None

    def work(self, run: int, unit: int) -> dict[str, Any]:
        """The unit as it can be built, once everything upstream of it has ended."""
        planned = self.plan["runs"][run]["units"][unit]
        missing = self.missing_upstream(run, unit)
        return {**planned, "assets": [key for key in planned["assets"] if key not in missing]}

    @contextmanager
    def writing(self, run: int, assets: list[str], label: str) -> Generator[Writing]:
        """Hold one of the launch's places, and from its turn on the assets' locks."""
        writing = Writing(self, run, assets, label)
        try:
            yield writing
        finally:
            writing.end()

    def take_place(self) -> bool:
        """Take one of the places for units that run at the same time, if one comes free soon."""
        return self._places.acquire(timeout=TURN_CHECK_SECONDS)

    def give_place(self) -> None:
        """Give a place back."""
        self._places.release()


class Writing:
    """What a unit holds while it is built."""

    def __init__(self, session: Session, run: int, assets: list[str], label: str) -> None:
        self._session = session
        self._run = run
        # Sorted, so two launches never wait for each other's assets.
        self._assets = sorted(assets)
        self._label = label
        self._locked: list[str] = []
        self._placed = False
        self._begun = False

    def fetch(self) -> None:
        """Let the unit read its source, which needs a place only."""
        while not self._placed:
            self._session.calls.pause()
            self._placed = self._session.take_place()

    def begin(self) -> None:
        """Let the unit write, after every earlier run and any other launch that writes it."""
        if self._begun:
            return
        with not_counted():
            # The runs that it waits for need the place more.
            self._give_place()
            self._session.wait_for_turn(self._run)
            told = False
            for asset in self._assets:
                while not self._session.locks.acquire(f"asset:{asset}"):
                    if not told:
                        told = True
                        self._session.emit("waiting", unit=self._label, asset=asset)
                    self._session.calls.pause(0.5)
                self._locked.append(asset)
            self.fetch()
            self._begun = True

    def _give_place(self) -> None:
        if self._placed:
            self._placed = False
            self._session.give_place()

    def end(self) -> None:
        """Give everything back."""
        self._give_place()
        while self._locked:
            self._session.locks.release(f"asset:{self._locked.pop()}")


_session: Session | None = None


def _current() -> Session:
    if _session is None:
        raise RuntimeError("No phlo launch is running in this process")
    return _session


def _retryable(error: BaseException) -> bool:
    return isinstance(error, StepFailed) and error.retryable


def _step(name: str, function: Callable[..., Any], *args: Any, **options: Any) -> Any:
    """Run a checkpointed step; its failure comes back as :class:`StepFailed`."""
    try:
        return DBOS.run_step({"name": name, **options}, function, *args)
    except dbos_error.DBOSMaxStepRetriesExceeded as exhausted:
        last = exhausted.errors[-1] if exhausted.errors else exhausted
        if isinstance(last, StepFailed):
            raise last from exhausted
        raise StepFailed(str(last)) from exhausted


def database_lost() -> None:
    """End this process: without its locks another one may take over its work."""
    print(
        "Lost the run database. The launch stopped and can be carried on with: phlo run --resume",
        file=sys.stderr,
    )
    _leave(EXIT_INTERRUPTED)


def _needs_database(function: Callable[..., Any]) -> Callable[..., Any]:
    """End the process when the run database fails under ``function``.

    Raised further, the error would be checkpointed as the launch's own
    failure, and no resume would try that piece again.
    """

    @wraps(function)
    def guarded(*args: Any) -> Any:
        try:
            return function(*args)
        except OperationalError as error:
            logger.error("dbos_run_database_failed", error=str(error))
            database_lost()

    return guarded


def _note_reported(session: Session, run_id: str, reported: list[dict[str, Any]]) -> None:
    """Keep what assets reported before they failed: a write that happened stays one."""
    for summary in reported:
        session.store.update_assets(
            run_id,
            [summary["asset"]],
            moment="materialized_at" if summary["materializations"] else None,
            result=summary,
        )
        if summary["materializations"]:
            _note_loads(session, run_id, [summary["asset"]])


def _note_loads(session: Session, run_id: str, assets: list[str]) -> None:
    """Count the data as loaded; a staged launch's counts once it is published."""
    if not steps.is_staged(session.plan["tags"]):
        session.store.note_loads(run_id, assets)


@_needs_database
def _materialize(run: int, unit: int, writing: Writing) -> list[dict[str, Any]]:
    session = _current()
    planned = session.plan["runs"][run]
    work = session.work(run, unit)
    label = session.label(run, work["assets"])
    spec = session.project.assets.get(work["assets"][0])
    limit = spec.run.max_runtime_seconds if spec is not None and spec.run is not None else None
    attempt = session.store.start_try(planned["run_id"], work["assets"])
    try:
        with write_turn(writing.begin):
            return session.calls.run(
                lambda: steps.materialize(
                    session.launch_id, session.project, session.plan, planned, work, attempt
                ),
                name=label,
                limit=limit,
            )
    except StepFailed as failed:
        _note_reported(session, planned["run_id"], failed.reported)
        session.emit("attempt_failed", unit=label, attempt=attempt, message=str(failed))
        raise


@_needs_database
def _check(run: int, unit: int, number: int) -> dict[str, Any]:
    session = _current()
    planned = session.plan["runs"][run]
    work = planned["units"][unit]
    check = work["checks"][number]
    attempt = session.store.tries(planned["run_id"], check["asset"])
    return session.calls.run(
        lambda: steps.run_check(
            session.launch_id, session.project, session.plan, planned, work, check, attempt
        ),
        name=f"{check['asset']} / {check['name']}",
    )


def _retry_options(session: Session, work: Mapping[str, Any]) -> dict[str, Any]:
    spec = session.project.assets.get(work["assets"][0])
    if spec is None or spec.run is None or not spec.run.max_retries:
        return {}
    delay = spec.run.retry_delay_seconds
    if delay is None:
        delay = DEFAULT_RETRY_DELAY_SECONDS
    return {
        "retries_allowed": True,
        "max_attempts": spec.run.max_retries + 1,
        "interval_seconds": delay,
        # DBOS would cut a longer wait short at an hour.
        "max_interval_seconds": delay,
        "backoff_rate": 1.0,
        "should_retry": _retryable,
    }


def _is_blocking(session: Session, check: Mapping[str, str]) -> bool:
    declared = session.project.checks.get(check["asset"], [])
    return next((c.blocking for c in declared if c.name == check["name"]), True)


def _build(session: Session, run: int, unit: int, work: Mapping[str, Any], writing: Writing) -> str:
    """Build a unit and run its checks; record and return how it ended."""
    planned = session.plan["runs"][run]
    assets, run_id = work["assets"], planned["run_id"]
    label = session.label(run, assets)
    session.store.update_assets(run_id, assets, moment="started_at", state="running")
    session.emit("started", run_id=run_id, unit=label, partition=work["partition"])
    try:
        summaries = _step(
            "materialize", _materialize, run, unit, writing, **_retry_options(session, work)
        )
        reasons: dict[str, str] = {}
    except GroupFailed as partly:
        summaries, reasons = partly.built, partly.failed
    except StepFailed as failed:
        summaries, reasons = [], dict.fromkeys(assets, str(failed))
    if summaries:
        # A source without rows wrote nothing, yet its checks read the table.
        writing.begin()
    results = {summary["asset"]: summary for summary in summaries}
    built = [asset for asset in assets if asset in results]
    left_out = [asset for asset in assets if asset not in results and asset not in reasons]
    if built:
        session.store.update_assets(run_id, built, moment="materialized_at")
        _note_loads(session, run_id, built)
    for asset, reason in reasons.items():
        session.store.update_assets(
            run_id, [asset], state=FAILED, finished_at=time.time(), error=reason
        )
    if left_out:
        session.store.update_assets(
            run_id,
            left_out,
            state=SKIPPED,
            finished_at=time.time(),
            error="its group left it out" + (" after another asset failed" if reasons else ""),
        )

    blocked: dict[str, list[str]] = {}
    for number, check in enumerate(work["checks"]):
        asset, name = check["asset"], check["name"]
        if asset not in results:
            continue
        try:
            entry = _step(f"check:{asset}:{name}", _check, run, unit, number)
        except StepFailed as failed:
            entry = {
                "asset": asset,
                "check": name,
                "passed": False,
                "severity": "error",
                "metadata": {},
                "error": str(failed),
                "blocked": _is_blocking(session, check),
            }
        results[asset]["checks"].append(entry)
        session.emit(
            "check",
            run_id=run_id,
            asset=asset,
            check=name,
            passed=entry["passed"],
            blocked=entry["blocked"],
            message=entry.get("error"),
        )
        if entry["blocked"]:
            blocked.setdefault(asset, []).append(name)

    for asset in built:
        failed_checks = blocked.get(asset)
        session.store.update_assets(
            run_id,
            [asset],
            state=FAILED if failed_checks else SUCCESS,
            finished_at=time.time(),
            error=f"blocking check {', '.join(failed_checks)} failed" if failed_checks else None,
            result=results[asset],
        )
    state = FAILED if blocked or reasons else SUCCESS
    message = "; ".join(
        [f"{asset}: {reason}" for asset, reason in reasons.items()]
        + [f"blocking check {', '.join(names)} failed on {key}" for key, names in blocked.items()]
    )
    session.emit(
        "finished",
        run_id=run_id,
        unit=label,
        state=state,
        message=message or None,
        results=[results[asset] for asset in built],
        skipped=left_out,
    )
    return state


@DBOS.workflow(name="phlo_unit")
@_needs_database
def unit_workflow(launch_id: str, run: int, unit: int) -> str:
    """Build one unit once everything upstream of it was built."""
    state = FAILED
    try:
        state = _build_unit(launch_id, run, unit)
    finally:
        # Whatever ended this unit, those that wait for it must not wait for ever.
        # When the launch is being stopped they are not to go on either.
        session = _current()
        future = session.outcome(run, unit)
        if not future.done() and not session.calls.stopping.is_set():
            future.set_result(state)
    return state


def _build_unit(launch_id: str, run: int, unit: int) -> str:
    session = _current()
    planned = session.plan["runs"][run]
    work = planned["units"][unit]
    for upstream in work["upstream"]:
        session.outcome(run, upstream).result()
    if not work.get("fetches_first"):
        session.wait_for_turn(run)
    missing = session.missing_upstream(run, unit)
    for reason in dict.fromkeys(missing.values()):
        skipped = [asset for asset in work["assets"] if missing.get(asset) == reason]
        session.store.update_assets(
            planned["run_id"], skipped, state=SKIPPED, finished_at=time.time(), error=reason
        )
        session.emit(
            "finished",
            run_id=planned["run_id"],
            unit=session.label(run, skipped),
            state=SKIPPED,
            message=reason,
        )
    # A day that lacks what an earlier run should have built is still to be built.
    state = FAILED if missing and session.failed_before(run, unit) else SKIPPED
    work = session.work(run, unit)
    if work["assets"]:
        with session.writing(run, work["assets"], session.label(run, work["assets"])) as writing:
            if work.get("fetches_first"):
                writing.fetch()
            else:
                writing.begin()
            built = _build(session, run, unit, work, writing)
        _step("report_failures", _report_failures, run, unit)
        state = FAILED if state == FAILED else built
    return state


@_needs_database
def _finish_run(run: int, state: str) -> None:
    session = _current()
    reporting.run_ended(session.store.finish_run(session.plan["runs"][run]["run_id"], state))


@_needs_database
def _report_failures(run: int, unit: int) -> None:
    """Send a unit's alerts now: the rest of its launch may take hours."""
    session = _current()
    run_id = session.plan["runs"][run]["run_id"]
    assets = [row for row in session.store.assets_of(session.launch_id) if row["unit"] == unit]
    reporting.report_failures({"run_id": run_id, "job": session.plan["job"]}, assets)


def _start_run(session: Session, number: int) -> list[Any]:
    """Start a run's units; those that may not begin yet wait by themselves."""
    run = session.plan["runs"][number]
    if session.store.start_run(run["run_id"]):
        session.emit(
            "run_started",
            run_id=run["run_id"],
            partition=run["partition"],
            assets=[asset for unit in run["units"] for asset in unit["assets"]],
        )
    handles = []
    for unit in range(len(run["units"])):
        with SetWorkflowID(f"{run['run_id']}:{unit}"):
            handles.append(DBOS.start_workflow(unit_workflow, session.launch_id, number, unit))
    return handles


def _state_of(session: Session, run: int, unit: int, handle: Any) -> str:
    """How a unit ended, soon after it did: this process hears of most before DBOS is asked."""
    interval = RESULT_POLL_SECONDS
    with suppress(TimeoutError):
        session.outcome(run, unit).result(HEARD_WITHIN_SECONDS)
        interval = JUST_ENDED_POLL_SECONDS
    return handle.get_result(polling_interval_sec=interval)


def fetches(run: Mapping[str, Any]) -> bool:
    """Whether the run holds a load that may read its source ahead of the run's turn."""
    return any(unit.get("fetches_first") for unit in run["units"])


@DBOS.workflow(name="phlo_launch")
@_needs_database
def launch_workflow(launch_id: str) -> str:
    """Take the launch's runs in order; stop at a failed one unless told to go on."""
    session = _current()
    try:
        return _take_runs(session)
    except BaseException:
        session.give_up()
        raise


def _take_runs(session: Session) -> str:
    ended = SUCCESS
    runs = session.plan["runs"]
    started: dict[int, list[Any]] = {}
    ahead = 1
    for number, run in enumerate(runs):
        for later in range(number, min(number + ahead, len(runs))):
            if later in started:
                continue
            if later > number and not fetches(runs[later]):
                break
            started[later] = _start_run(session, later)
        states = [
            _state_of(session, number, unit, handle) for unit, handle in enumerate(started[number])
        ]
        # A unit is skipped after a failure in this run, or because a group left
        # out what it needs; only the first makes the run a failed one.
        state = FAILED if FAILED in states else SUCCESS
        _step("finish_run", _finish_run, number, state)
        session.emit("run_finished", run_id=run["run_id"], state=state)
        session.run_ended(number)
        if state == FAILED:
            ended = FAILED
            if not session.plan["keep_going"]:
                break
        elif fetches(run) and session.plan["keep_going"]:
            # The first day makes the tables, whose columns the next ones are held against.
            ahead = session.plan.get("parallel", 1)
    return ended


def _config(settings: DbosSettings, launch: Mapping[str, Any]) -> DBOSConfig:
    units = sum(len(run["units"]) for run in launch["plan"]["runs"])
    return {
        "name": "phlo",
        "system_database_url": settings.database_url,
        "executor_id": launch["launch_id"],
        "application_version": launch["launch_id"],
        # DBOS's own lines (start-up banner, recovery notes, every step retry)
        # repeat what phlo reports in its own words.
        "log_level": "CRITICAL",
        # Every unit of a run waits on a thread of its own; fewer threads than
        # units could leave no thread for the unit the others wait for.
        "max_executor_threads": units + 8,
        # SQLite's notification listener sleeps on this interval rather than a
        # stop event, so DBOS.destroy() waits out the rest of it. phlo does
        # not use DBOS notifications, events or streams, so waking every 50 ms
        # runs no extra queries and avoids up to a 1 s pause on every launch.
        "notification_listener_polling_interval_sec": 0.05,
    }


def _leave(code: int) -> None:
    """End the process now, past threads that will not end by themselves."""
    phlo_observe.flush()
    for stream in (sys.stdout, sys.stderr):
        with suppress(OSError, ValueError):
            stream.flush()
    os._exit(code)


class LaunchBusy(RuntimeError):
    """Another process is running the launch, or it already ended."""


@contextmanager
def claimed(locks: Locks, launch_id: str) -> Generator[None]:
    """Make this process the launch's runner, or refuse when another one is."""
    lock = launch_lock(launch_id)
    # A worker looking for interrupted launches may hold it for an instant.
    if not acquire_within(locks, lock, CLAIM_WAIT_SECONDS):
        raise LaunchBusy(f"Launch {launch_id} is already running")
    try:
        yield
    finally:
        locks.release(lock)


@contextmanager
def _stop_signals(requested: list[int]) -> Generator[None]:
    """Collect stop signals instead of dying in the middle of a write."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
    previous = {
        getattr(signal, name): signal.signal(
            getattr(signal, name), lambda number, _frame: requested.append(number)
        )
        for name in names
    }
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _stop(session: Session, number: int, reason: str | None = None) -> None:
    """Stop the launch: Ctrl-C cancels it, any other signal leaves it to be resumed.

    ``reason`` is given when someone else asked for the cancellation.
    """
    cancel = number == signal.SIGINT
    session.emit("stopping", cancelled=cancel)
    session.calls.stop()
    if not session.begun:
        with suppress(Exception):
            wap.leave_line(session.launch_id, session.plan)
    if cancel:
        if session.begun:
            DBOS.cancel_workflow(session.launch_id, cancel_children=True)
        end_cancelled(session.store, session.launch_id, reason)
    else:
        with suppress(OperationalError):
            session.store.note_stop(session.launch_id)
    session.emit("stopped", cancelled=cancel)
    session.locks.close()
    _leave(EXIT_CANCELLED if cancel else EXIT_INTERRUPTED)


def end_cancelled(store: Store, launch_id: str, reason: str | None = None) -> None:
    """Record a launch as cancelled; the caller holds its lock."""
    store.finish_launch(launch_id, CANCELLED, reason)
    for row in store.runs_of(launch_id):
        if row["state"] == CANCELLED and row["started_at"]:
            reporting.run_ended(row)


@contextmanager
def interrupt_kept() -> Generator[None]:
    """Raise a Ctrl-C again at the end of the block, if something in it swallowed it.

    Loading a project runs other tools in this process, and some catch every
    exception (dbt's runner does), which would let a launch start that was cancelled.
    """
    interrupted = False

    def interrupt(_number: int, _frame: Any) -> None:
        nonlocal interrupted
        interrupted = True
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
    if interrupted:
        raise KeyboardInterrupt


@contextmanager
def stopping_at_once(store: Store, launch_id: str) -> Generator[None]:
    """Until :func:`run_launch` watches for signals, let one end the process as a stop.

    Importing a project takes seconds, and dying of the signal would read as a crash.
    """

    def leave(_number: int, _frame: Any) -> None:
        with suppress(OperationalError):
            store.note_stop(launch_id)
        _leave(EXIT_INTERRUPTED)

    numbers = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    previous = {number: signal.signal(number, leave) for number in numbers}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def note_start(store: Store, launch_id: str) -> int:
    """Record this process as the launch's runner; returns how many it has had."""
    return store.start_launch(launch_id, host=socket.gethostname(), pid=os.getpid())


def run_launch(
    launch_id: str,
    *,
    project: Project,
    store: Store,
    locks: Locks,
    emit: Emit,
    settings: DbosSettings | None = None,
    starts: int | None = None,
) -> str:
    """Run (or resume) a :func:`claimed` launch in this process; returns its state.

    ``starts`` is what :func:`note_start` returned, when the caller already noted it.
    """
    global _session
    settings = settings or get_settings()
    launch = store.launch(launch_id)
    if launch is None:
        raise LaunchBusy(f"There is no launch {launch_id}")
    if launch["finished_at"] is not None:
        raise LaunchBusy(f"Launch {launch_id} already ended ({launch['state']})")
    if launch["cancel_requested"]:
        end_cancelled(store, launch_id, launch["cancel_requested"])
        emit({"event": "stopped", "launch_id": launch_id, "cancelled": True})
        return CANCELLED
    requested: list[int] = []
    session = Session(
        launch=launch,
        project=project,
        store=store,
        locks=locks,
        emit=emit,
        concurrency=settings.phlo_dbos_max_concurrency,
        signals=requested,
    )
    try:
        with _stop_signals(requested):
            if starts is None:
                starts = note_start(store, launch_id)
            if starts > 1:
                session.remember_finished_units()
                session.emit("resumed", starts=starts)
            _session = session
            error = _stage(session, launch, requested)
            if error is None:
                state, error = _execute(session, _config(settings, launch), requested)
            else:
                state = FAILED
                reporting.launch_given_up(store, launch_id, error)
        store.finish_launch(launch_id, state, error)
        session.emit("launch_finished", state=state, message=error)
        _publish(session)
        return state
    finally:
        _session = None


def _stop_if_asked(session: Session, requested: list[int]) -> None:
    """End this process when a signal came or someone asked for the launch to be cancelled."""
    if requested:
        _stop(session, requested[0])
    if time.monotonic() - session.looked >= CANCEL_CHECK_SECONDS:
        session.looked = time.monotonic()
        with suppress(OperationalError):  # The locks notice a lost database.
            if reason := session.store.cancel_requested(session.launch_id):
                _stop(session, signal.SIGINT, reason)


def _stage(session: Session, launch: Mapping[str, Any], requested: list[int]) -> str | None:
    """With write-audit-publish, give the launch its staging ref; returns why it has none."""
    if not (wap.enabled() or wap.WAP_RUN_ID_TAG in session.plan["tags"]):
        return None
    settled = -math.inf

    def pause(seconds: float) -> None:
        nonlocal settled
        if time.monotonic() - settled >= SETTLE_SECONDS:
            # What is in the way may have ended with nobody there to judge it.
            _settle(session, wait=0.0)
            settled = time.monotonic()
            return
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            _stop_if_asked(session, requested)
            time.sleep(0.2)

    try:
        session.plan["tags"] = wap.stage(
            session.store,
            launch,
            on_wait=lambda runs: session.emit("wap_waiting", waiting_for=runs),
            sleep=pause,
        )
    except Exception as error:
        logger.exception("dbos_wap_stage_failed", launch_id=session.launch_id)
        with suppress(Exception):
            wap.could_not_stage(launch, error)
        return f"write-audit-publish could not stage this launch, so nothing ran: {error}"
    session.emit("wap_staged", ref=session.plan["tags"][wap.WAP_BRANCH_TAG])
    return None


def _settle(session: Session, *, wait: float) -> None:
    """Judge staged launches that ended and publish those that passed."""
    now = datetime.now(UTC).isoformat()
    try:
        wap.publish(session.store, session.locks, session.project, cursor=now, wait=wait)
    except Exception:
        # They stay staged; the worker, or whoever comes next, tries again.
        logger.exception("dbos_wap_publish_failed", launch_id=session.launch_id)


def _publish(session: Session) -> None:
    if wap.WAP_RUN_ID_TAG not in session.plan["tags"]:
        return
    _settle(session, wait=60.0)
    launch = session.store.launch(session.launch_id)
    outcome = wap.outcome(launch) if launch else None
    session.emit("wap_outcome", outcome=outcome.to_dict() if outcome else None)


def _execute(session: Session, config: DBOSConfig, requested: list[int]) -> tuple[str, str | None]:
    """Hand the launch to DBOS and wait for it, watching for stop signals."""
    ended = threading.Event()
    result: dict[str, Any] = {}

    def follow(handle: Any) -> None:
        try:
            result["state"] = handle.get_result(polling_interval_sec=RESULT_POLL_SECONDS)
        except BaseException as error:  # reason: reported as the launch's error
            result["error"] = error
        session.calls.end(ended)

    DBOS(config=config)
    try:
        session.calls.will_watch()
        # Recovers this launch when an earlier process started it.
        DBOS.launch()
        session.begun = True
        if DBOS.get_workflow_status(session.launch_id) is None:
            with SetWorkflowID(session.launch_id):
                handle = DBOS.start_workflow(launch_workflow, session.launch_id)
        else:
            handle = DBOS.retrieve_workflow(session.launch_id)
        threading.Thread(target=follow, args=(handle,), daemon=True).start()
        session.calls.watch(ended, lambda: _stop_if_asked(session, requested), every=0.2)
    finally:
        DBOS.destroy()
    if "error" in result:
        error = result["error"]
        logger.error("dbos_launch_broke", launch_id=session.launch_id, error=str(error))
        return FAILED, f"{type(error).__name__}: {error}"
    return result["state"], None


def forget_expired(store: Store, settings: DbosSettings | None = None) -> int:
    """Drop launches past the history setting, with their DBOS checkpoints."""
    from dbos import DBOSClient

    launch_ids = store.expired((settings or get_settings()).phlo_dbos_history_days)
    if not launch_ids:
        return 0
    client = DBOSClient(system_database_url=store.url)
    try:
        client.delete_workflows(launch_ids, delete_children=True)
    finally:
        client.destroy()
    store.delete_launches(launch_ids)
    return len(launch_ids)
