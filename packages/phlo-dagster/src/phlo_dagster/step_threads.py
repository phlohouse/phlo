"""Run a run's steps on threads, spread over a few warm worker processes.

Dagster's multiprocess executor (and phlo's warm variant in
:mod:`phlo_dagster.step_workers`) gives every step its own process, and every
one of those processes imports phlo and loads every definition again before
the step's own work begins. In a fresh lakehouse, 25 small ingestion assets
spent about 40 of the run's 70 CPU seconds reloading definitions.

phlo's steps mostly wait on services (the catalogue, the object store, the
query engine, the run storage), so many can share one process: this executor
runs steps on threads. One process alone is held to one CPU by Python's GIL,
so ready steps are split into batches: the run's own process (which has its
definitions loaded already) runs one batch on threads, and up to
``workers - 1`` warm worker processes (forked from a server that preloaded
the heavy libraries, see :mod:`phlo_dagster.step_workers`) each load the
definitions once and run another batch on threads. A run of one step, or of
steps that become ready a few at a time, runs entirely in the run's process.

Each step still runs through Dagster's own step execution
(:func:`dagster_event_sequence_for_step`), so retries, events, asset checks
and failures are recorded as they are by Dagster's executors. What differs:

* A step that raises outside Dagster's step handling (a framework error) is
  reported as that step's failure, as a crashed worker is.
* A worker process that dies fails the steps of its batch that had not
  finished, as Dagster's multiprocess executor does for its one step.
* A thread cannot be killed. On an interrupt (a cancelled run) no new steps
  start, worker processes are told to stop, and each step on a thread gets
  the interrupt raised inside it, which stops Python code at once. A step
  blocked in a call that does not return (a sleep, a slow request) is given
  :data:`INTERRUPT_GRACE_SECONDS`, then failed as interrupted and left
  behind, so the run ends and its process exit stops the thread, as
  Dagster's multiprocess executor ends a step by ending its process.
"""

from __future__ import annotations

import ctypes
import math
import multiprocessing
import os
import queue
import sys
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import dagster as dg
from dagster._core.errors import DagsterExecutionInterruptedError
from dagster._core.events import DagsterEvent, EngineEventData
from dagster._core.execution.api import ExecuteRunWithPlanIterable, create_execution_plan
from dagster._core.execution.context_creation_job import PlanExecutionContextManager
from dagster._core.execution.plan.execute_plan import _trigger_hook, dagster_event_sequence_for_step
from dagster._core.execution.plan.instance_concurrency_context import (
    InstanceConcurrencyContext,
)
from dagster._core.execution.plan.objects import ErrorSource, StepFailureData
from dagster._core.execution.retries import RetryMode, get_retries_config
from dagster._core.execution.step_dependency_config import StepDependencyConfig
from dagster._core.executor.base import Executor
from dagster._core.executor.child_process_executor import (
    ChildProcessCommand,
    ChildProcessCrashException,
    ChildProcessEvent,
    ChildProcessSystemErrorEvent,
    execute_child_process_command,
)
from dagster._core.instance import DagsterInstance
from dagster._utils import start_termination_thread
from dagster._utils.error import SerializableErrorInfo, serializable_error_info_from_exc_info

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from dagster._core.execution.context.system import (
        PlanExecutionContext,
        PlanOrchestrationContext,
    )
    from dagster._core.execution.plan.active import ActiveExecution
    from dagster._core.execution.plan.plan import ExecutionPlan

#: Steps one run executes at once, over all its processes. Steps mostly wait
#: on services, so this is well above the CPU count.
DEFAULT_MAX_CONCURRENT = 16

#: A worker process is worth its start (about a second of loading definitions)
#: only for a batch of at least this many steps.
MIN_WORKER_BATCH = 3

#: Seconds a step on a thread has to stop after its run is interrupted before
#: it is failed as interrupted and left for the process exit to end.
INTERRUPT_GRACE_SECONDS = 10.0

_DONE = object()


def _complete(active: ActiveExecution) -> bool:
    """Whether the plan is done (a property before Dagster 1.13.33, a method since)."""
    value = active.is_complete
    return bool(value() if callable(value) else value)


def default_workers() -> int:
    """Processes a run uses at most: one per CPU (up to 8), the run's own included."""
    return max(1, min(os.cpu_count() or 1, 8))


def split_batches(
    keys: Sequence[str], slots: int, min_batch: int = MIN_WORKER_BATCH
) -> list[list[str]]:
    """Split ready steps into at most ``slots`` near-equal batches of ``min_batch`` or more.

    The first batch is the one the run's own process takes; another batch is
    only worth a worker process when it has enough steps to repay its start.
    """
    if not keys:
        return []
    count = max(1, min(slots, len(keys) // max(1, min_batch)))
    size = math.ceil(len(keys) / count)
    return [list(keys[i : i + size]) for i in range(0, len(keys), size)]


# ---------------------------------------------------------------------------
# Steps on threads of one process


class _StepError:
    """An exception a step thread raised outside Dagster's step handling."""

    def __init__(self, error: SerializableErrorInfo) -> None:
        self.error = error


def _raise_in_thread(thread: threading.Thread) -> None:
    """Raise Dagster's interrupt inside ``thread`` at its next Python instruction."""
    if thread.ident is None or not thread.is_alive():
        return
    ident = ctypes.c_ulong(thread.ident)
    hit = ctypes.pythonapi.PyThreadState_SetAsyncExc(
        ident, ctypes.py_object(DagsterExecutionInterruptedError)
    )
    if hit > 1:  # never expected: undo rather than interrupt other threads
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ident, None)


def _run_step(events: queue.Queue[Any], key: str, step_context: Any) -> None:
    """Execute one step and hand its events, then a done marker, to the loop."""
    step_events: list[DagsterEvent] = []
    try:
        for event in dagster_event_sequence_for_step(step_context):
            step_events.append(event)
            events.put((key, event))
        for event in _trigger_hook(step_context, step_events):
            events.put((key, event))
    except BaseException:  # noqa: BLE001  # reason: reported as the step failure
        # An interrupt is re-raised after Dagster recorded it as the step failure.
        if not any(event.is_step_failure for event in step_events):
            error = serializable_error_info_from_exc_info(sys.exc_info())
            events.put((key, _StepError(error)))
    finally:
        events.put((key, _DONE))


class _LocalSteps:
    """Steps running on threads of this process, against one execution context."""

    def __init__(self, job_context: PlanExecutionContext) -> None:
        self.job_context = job_context
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.running: dict[str, threading.Thread] = {}
        self.interrupted_at: float | None = None

    def interrupt(self) -> None:
        """Stop every running step: raise the interrupt inside each step's thread."""
        self.interrupted_at = time.monotonic()
        for thread in self.running.values():
            _raise_in_thread(thread)

    def abandon_overdue(self, active: ActiveExecution, plan_context: Any) -> Iterator[DagsterEvent]:
        """Fail the steps still running once the grace after an interrupt is over."""
        if self.interrupted_at is None:
            return
        if time.monotonic() - self.interrupted_at < INTERRUPT_GRACE_SECONDS:
            return
        for key in list(self.running):
            del self.running[key]
            step_context = plan_context.for_step(active.get_step_by_key(key))
            error = SerializableErrorInfo(
                message=(
                    f"Step {key} was still running {INTERRUPT_GRACE_SECONDS:g}s after the run"
                    " was interrupted; it is stopped with the run's process.\n"
                ),
                stack=[],
                cls_name=DagsterExecutionInterruptedError.__name__,
            )
            failure = DagsterEvent.step_failure_event(
                step_context=step_context,
                step_failure_data=StepFailureData(
                    error=error, user_failure_data=None, error_source=ErrorSource.INTERRUPT
                ),
            )
            yield failure
            active.handle_event(failure)
            active.verify_complete(plan_context, key)

    def start(self, step: Any, known_state: Any) -> None:
        step_context = self.job_context.for_step(step, known_state)
        thread = threading.Thread(
            target=_run_step,
            args=(self.events, step.key, step_context),
            name=f"phlo-step-{step.key}",
            daemon=True,
        )
        self.running[step.key] = thread
        thread.start()

    def drain(
        self, active: ActiveExecution, plan_context: Any, timeout: float
    ) -> Iterator[DagsterEvent]:
        """Handle what step threads reported, waiting up to ``timeout`` for the first item."""
        try:
            key, item = self.events.get(timeout=timeout) if timeout else self.events.get_nowait()
        except queue.Empty:
            return
        while True:
            if key not in self.running:
                pass  # a step abandoned after an interrupt: its run has moved on
            elif item is _DONE:
                self.running.pop(key).join()
                active.verify_complete(plan_context, key)
            elif isinstance(item, _StepError):
                step_context = plan_context.for_step(active.get_step_by_key(key))
                yield DagsterEvent.engine_event(
                    step_context,
                    f"Step {key} raised outside its step handling.",
                    EngineEventData.engine_error(item.error),
                )
                failure = DagsterEvent.step_failure_event(
                    step_context=step_context,
                    step_failure_data=StepFailureData(
                        error=item.error,
                        user_failure_data=None,
                        error_source=ErrorSource.FRAMEWORK_ERROR,
                    ),
                )
                yield failure
                active.handle_event(failure)
            else:
                yield item
                active.handle_event(item)
            try:
                key, item = self.events.get_nowait()
            except queue.Empty:
                return


def threaded_plan_iterator(
    job_context: PlanExecutionContext, execution_plan: ExecutionPlan, max_concurrent: int
) -> Iterator[DagsterEvent]:
    """Execute every step of ``execution_plan`` on threads of this process."""
    with ExitStack() as stack:
        concurrency = stack.enter_context(
            InstanceConcurrencyContext(job_context.instance, job_context.dagster_run)
        )
        active = stack.enter_context(
            execution_plan.start(
                retry_mode=job_context.retry_mode,
                max_concurrent=max_concurrent,
                instance_concurrency_context=concurrency,
                step_dependency_config=job_context.step_dependency_config,
            )
        )
        local = _LocalSteps(job_context)
        stopping = False
        while (not stopping and not _complete(active)) or local.running:
            if not stopping and active.check_for_interrupts():
                stopping = True
                active.mark_interrupted()
                local.interrupt()
            while not stopping:
                steps = active.get_steps_to_execute(limit=max_concurrent - len(local.running))
                yield from active.concurrency_event_iterator(job_context)
                if not steps:
                    break
                for step in steps:
                    local.start(step, active.get_known_state())
            if local.running:
                yield from local.drain(active, job_context, timeout=0.5)
                yield from local.abandon_overdue(active, job_context)
            elif not stopping and not _complete(active):
                active.sleep_til_ready()
            yield from active.plan_events_iterator(job_context)


# ---------------------------------------------------------------------------
# Batches of steps in worker processes


class _BatchCommand(ChildProcessCommand):
    """Run a batch of steps on threads of a worker process."""

    def __init__(
        self,
        *,
        run_config: Mapping[str, object],
        dagster_run: Any,
        step_keys: Sequence[str],
        instance_ref: Any,
        term_event: Any,
        recon_job: Any,
        retry_mode: RetryMode,
        known_state: Any,
        repository_load_data: Any,
        max_threads: int,
    ) -> None:
        self.run_config = run_config
        self.dagster_run = dagster_run
        self.step_keys = list(step_keys)
        self.instance_ref = instance_ref
        self.term_event = term_event
        self.recon_job = recon_job
        self.retry_mode = retry_mode
        self.known_state = known_state
        self.repository_load_data = repository_load_data
        self.max_threads = max_threads

    def execute(self) -> Iterator[DagsterEvent]:
        with DagsterInstance.from_ref(self.instance_ref) as instance:
            done = threading.Event()
            start_termination_thread(self.term_event, done)
            try:
                job = self.recon_job.with_repository_load_data(self.repository_load_data)
                plan = create_execution_plan(
                    job=job,
                    run_config=self.run_config,
                    step_keys_to_execute=self.step_keys,
                    known_state=self.known_state,
                    repository_load_data=self.repository_load_data,
                )
                threads = self.max_threads

                def iterator(
                    job_context: PlanExecutionContext, execution_plan: ExecutionPlan
                ) -> Iterator[DagsterEvent]:
                    return threaded_plan_iterator(job_context, execution_plan, threads)

                yield from ExecuteRunWithPlanIterable(
                    execution_plan=plan,
                    iterator=iterator,
                    execution_context_manager=PlanExecutionContextManager(
                        job=job,
                        retry_mode=self.retry_mode.for_inner_plan(),
                        execution_plan=plan,
                        run_config=self.run_config,
                        dagster_run=self.dagster_run,
                        instance=instance,
                    ),
                )
            finally:
                done.set()
                self.term_event.set()


@dataclass
class _Batch:
    """One worker process and the steps of its batch that have not finished."""

    keys: list[str]
    term_event: Any
    events: Iterator[Any] | None
    open: set[str] = field(default_factory=set)


@dataclass
class _RunState:
    """The orchestrating loop's view of one run: its plan, local threads and workers."""

    active: ActiveExecution
    local: _LocalSteps
    batches: list[_Batch] = field(default_factory=list)
    stopping: bool = False
    mp_context: Any = None

    @property
    def in_flight(self) -> int:
        return len(self.local.running) + sum(len(batch.open) for batch in self.batches)

    @property
    def busy(self) -> bool:
        return bool(self.local.running or self.batches)


class ThreadedStepExecutor(Executor):
    """Execute a run's steps on threads, over the run's process and worker processes."""

    def __init__(
        self,
        retries: RetryMode,
        max_concurrent: int = DEFAULT_MAX_CONCURRENT,
        workers: int | None = None,
        start_method: str | None = None,
        preload_modules: Sequence[str] = (),
        step_dependency_config: StepDependencyConfig | None = None,
    ) -> None:
        self._retries = retries
        self._max_concurrent = max(1, int(max_concurrent))
        self._workers = max(1, int(workers or default_workers()))
        self._start_method = start_method
        self._preload = list(preload_modules)
        self._step_dependency_config = step_dependency_config or StepDependencyConfig.default()

    @property
    def retries(self) -> RetryMode:
        return self._retries

    @property
    def step_dependency_config(self) -> StepDependencyConfig:
        return self._step_dependency_config

    def execute(
        self, plan_context: PlanOrchestrationContext, execution_plan: ExecutionPlan
    ) -> Iterator[DagsterEvent]:
        yield DagsterEvent.engine_event(
            plan_context,
            f"Executing steps on threads (up to {self._max_concurrent} at once) in this process"
            f" (pid: {os.getpid()}) and up to {self._workers - 1} worker processes.",
            event_specific_data=EngineEventData.in_process(
                os.getpid(), execution_plan.step_keys_to_execute
            ),
        )

        def iterator(
            job_context: PlanExecutionContext, execution_plan: ExecutionPlan
        ) -> Iterator[DagsterEvent]:
            return self._orchestrate(plan_context, job_context, execution_plan)

        yield from ExecuteRunWithPlanIterable(
            execution_plan=plan_context.execution_plan,
            iterator=iterator,
            execution_context_manager=PlanExecutionContextManager(
                job=plan_context.job,
                retry_mode=plan_context.retry_mode,
                execution_plan=plan_context.execution_plan,
                run_config=plan_context.run_config,
                dagster_run=plan_context.dagster_run,
                instance=plan_context.instance,
                raise_on_error=plan_context.raise_on_error,
                output_capture=plan_context.output_capture,
                step_dependency_config=self.step_dependency_config,
            ),
        )

    def _mp_context(self) -> Any:
        method = self._start_method
        if method is None:
            forkserver = "forkserver" in multiprocessing.get_all_start_methods()
            method = "forkserver" if forkserver else "spawn"
        context = multiprocessing.get_context(method)
        if method == "forkserver" and self._preload:
            context.set_forkserver_preload(["dagster._core.executor.multiprocess", *self._preload])
        return context

    def _orchestrate(
        self,
        plan_context: PlanOrchestrationContext,
        job_context: PlanExecutionContext,
        execution_plan: ExecutionPlan,
    ) -> Iterator[DagsterEvent]:
        with ExitStack() as stack:
            concurrency = stack.enter_context(
                InstanceConcurrencyContext(plan_context.instance, plan_context.dagster_run)
            )
            active = stack.enter_context(
                execution_plan.start(
                    retry_mode=self.retries,
                    max_concurrent=self._max_concurrent,
                    instance_concurrency_context=concurrency,
                    step_dependency_config=self._step_dependency_config,
                )
            )
            run = _RunState(active=active, local=_LocalSteps(job_context))
            while (not run.stopping and not _complete(active)) or run.busy:
                if not run.stopping and active.check_for_interrupts():
                    yield self._interrupt(run, plan_context)
                yield from self._start_ready(run, plan_context, execution_plan)
                yield from self._collect(run, plan_context)
                yield from active.plan_events_iterator(plan_context)

    def _interrupt(self, run: _RunState, plan_context: PlanOrchestrationContext) -> DagsterEvent:
        """Start no more steps and ask every worker process to stop."""
        run.stopping = True
        run.active.mark_interrupted()
        run.local.interrupt()
        for batch in run.batches:
            batch.term_event.set()
        return DagsterEvent.engine_event(
            plan_context,
            "Interrupted: starting no more steps and stopping running ones.",
            EngineEventData.interrupted(
                [*run.local.running, *(key for b in run.batches for key in b.open)]
            ),
        )

    def _start_ready(
        self, run: _RunState, plan_context: PlanOrchestrationContext, execution_plan: ExecutionPlan
    ) -> Iterator[DagsterEvent]:
        """Start every ready step: one batch on local threads, the rest in worker processes."""
        can_fork = self._workers > 1 and plan_context.reconstructable_job is not None
        while not run.stopping:
            steps = run.active.get_steps_to_execute(limit=self._max_concurrent - run.in_flight)
            yield from run.active.concurrency_event_iterator(plan_context)
            if not steps:
                return
            by_key = {step.key: step for step in steps}
            slots = 1 + (self._workers - 1 - len(run.batches) if can_fork else 0)
            known_state = run.active.get_known_state()
            for index, keys in enumerate(split_batches(list(by_key), max(1, slots))):
                if index == 0:
                    for key in keys:
                        run.local.start(by_key[key], known_state)
                    continue
                if run.mp_context is None:
                    run.mp_context = self._mp_context()
                for key in keys:
                    yield DagsterEvent.step_worker_starting(
                        plan_context.for_step(by_key[key]),
                        f'Executing step "{key}" in a worker process with'
                        f" {len(keys) - 1} other steps.",
                        metadata={},
                    )
                run.batches.append(
                    self._start_batch(
                        run.mp_context, plan_context, keys, known_state, execution_plan
                    )
                )

    def _collect(
        self, run: _RunState, plan_context: PlanOrchestrationContext
    ) -> Iterator[DagsterEvent]:
        """Handle what workers and local threads reported, waiting briefly when idle."""
        progressed = False
        for batch in list(run.batches):
            for event in self._poll_batch(batch, run.active, plan_context):
                progressed = True
                yield event
            if batch.events is None:
                run.batches.remove(batch)
        if run.local.running:
            wait = 0.0 if run.batches or progressed else 0.5
            yield from run.local.drain(run.active, plan_context, wait)
            yield from run.local.abandon_overdue(run.active, plan_context)
        elif not run.batches and not run.stopping and not _complete(run.active):
            run.active.sleep_til_ready()

    def _start_batch(
        self,
        mp_context: Any,
        plan_context: PlanOrchestrationContext,
        keys: list[str],
        known_state: Any,
        execution_plan: ExecutionPlan,
    ) -> _Batch:
        term_event = mp_context.Event()
        command = _BatchCommand(
            run_config=plan_context.run_config,
            dagster_run=plan_context.dagster_run,
            step_keys=keys,
            instance_ref=plan_context.instance.get_ref(),
            term_event=term_event,
            recon_job=plan_context.reconstructable_job,
            retry_mode=self.retries,
            known_state=known_state,
            repository_load_data=execution_plan.repository_load_data,
            max_threads=self._max_concurrent,
        )
        return _Batch(
            keys=keys,
            term_event=term_event,
            events=execute_child_process_command(mp_context, command),
            open=set(keys),
        )

    def _poll_batch(
        self, batch: _Batch, active: ActiveExecution, plan_context: PlanOrchestrationContext
    ) -> Iterator[DagsterEvent]:
        """Handle at most one item from a worker; close the batch when the worker ends."""
        assert batch.events is not None
        try:
            item = next(batch.events)
        except StopIteration:
            yield from self._close_batch(batch, active, plan_context, None)
            return
        except ChildProcessCrashException as crash:
            error = serializable_error_info_from_exc_info(sys.exc_info())
            yield DagsterEvent.engine_event(
                plan_context,
                f"Worker process {crash.pid} died (exit code {crash.exit_code}).",
                EngineEventData.engine_error(error),
            )
            yield from self._close_batch(batch, active, plan_context, error)
            return
        if isinstance(item, ChildProcessSystemErrorEvent):
            yield from self._close_batch(batch, active, plan_context, item.error_info)
            return
        if not isinstance(item, DagsterEvent) or isinstance(item, ChildProcessEvent):
            return  # nothing yet, the process object, or a start/done marker
        yield item
        active.handle_event(item)
        if item.step_key and (
            item.is_step_success
            or item.is_step_failure
            or item.is_step_skipped
            or item.is_step_up_for_retry
        ):
            batch.open.discard(item.step_key)

    def _close_batch(
        self,
        batch: _Batch,
        active: ActiveExecution,
        plan_context: PlanOrchestrationContext,
        error: SerializableErrorInfo | None,
    ) -> Iterator[DagsterEvent]:
        """Fail the batch's unfinished steps if its worker failed, then mark each step done."""
        for key in batch.keys:
            if error is not None and key in batch.open:
                step_context = plan_context.for_step(active.get_step_by_key(key))
                failure = self.log_failure_or_retry_event_after_error(
                    step_context, error, active.get_known_state()
                )
                yield failure
                active.handle_event(failure)
            active.verify_complete(plan_context, key)
        batch.open.clear()
        batch.events = None


@dg.executor(
    name="step_threads",
    config_schema={
        "max_concurrent": dg.Field(int, is_required=False, default_value=DEFAULT_MAX_CONCURRENT),
        "workers": dg.Field(int, is_required=False, default_value=0),
        "retries": get_retries_config(),
    },
)
def step_thread_executor(init_context: dg.InitExecutorContext) -> Executor:
    """phlo's threaded executor: steps on threads over a few warm processes."""
    from phlo_dagster.step_workers import (
        WORKER_GC_MODULE,
        _loads_resuming_definitions,
        preloaded_modules,
    )

    config = cast(dict[str, Any], init_context.executor_config)
    preload = preloaded_modules()
    if _loads_resuming_definitions(init_context.job):
        preload = [WORKER_GC_MODULE, *preload]
    return ThreadedStepExecutor(
        retries=RetryMode.from_config(config["retries"]) or RetryMode.DISABLED,
        max_concurrent=int(config["max_concurrent"]),
        workers=int(config["workers"]) or None,
        preload_modules=preload,
    )
