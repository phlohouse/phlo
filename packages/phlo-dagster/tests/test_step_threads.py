"""phlo's threaded executor: steps on threads, batches of ready steps in worker processes."""

from __future__ import annotations

import _thread
import os
import threading
import time
from typing import Any

import dagster as dg
import pytest
from dagster._core.definitions.reconstruct import ReconstructableJob
from dagster._core.events import DagsterEventType

from phlo_dagster import step_threads

# Steps that overlap only if they truly run at once.
_OVERLAP_SECONDS = 0.05
_SPINS_STARTED = threading.Event()
_CALL_RETURNS = threading.Event()


@dg.op
def first() -> int:
    return os.getpid()


@dg.op(config_schema={"fail": dg.Field(bool, default_value=False)})
def second(context, first_pid: int) -> tuple[int, int]:
    if context.op_config["fail"]:
        raise RuntimeError("broken")
    return first_pid, os.getpid()


def _sleeper(name: str) -> dg.OpDefinition:
    @dg.op(name=name)
    def _op() -> tuple[int, int, float, float]:
        started = time.monotonic()
        time.sleep(_OVERLAP_SECONDS)
        return os.getpid(), threading.get_ident(), started, time.monotonic()

    return _op


_WIDE = [_sleeper(f"wide_{index}") for index in range(9)]

# In one process, each step waits until all of them have started. Only steps
# that truly run at once can pass the barrier; a fixed sleep instead made the
# test depend on how quickly a loaded runner starts nine threads.
_ALL_STARTED = threading.Barrier(len(_WIDE))
_BARRIER_TIMEOUT_SECONDS = 30


def _meeter(name: str) -> dg.OpDefinition:
    @dg.op(name=name)
    def _op() -> tuple[int, int, float, float]:
        started = time.monotonic()
        _ALL_STARTED.wait(timeout=_BARRIER_TIMEOUT_SECONDS)
        return os.getpid(), threading.get_ident(), started, time.monotonic()

    return _op


_MEETING = [_meeter(op.name) for op in _WIDE]


@dg.op
def z_crash() -> None:
    # Sorts last, so it lands in a worker batch, not in the test's own process.
    os._exit(3)


@dg.op
def survivor() -> None:
    time.sleep(0.05)  # reason: keeps sibling steps running while z_crash exits its worker process


@dg.op
def cancels_then_blocks() -> None:
    _SPINS_STARTED.wait(timeout=5)  # let the other step start
    _thread.interrupt_main()  # what cancelling a run does to the run's process
    _CALL_RETURNS.wait(20)  # a call that does not return until it is done


@dg.op
def spins() -> None:
    _SPINS_STARTED.set()
    while True:
        pass


def _executor(**config: int) -> dg.ExecutorDefinition:
    return step_threads.step_thread_executor.configured(config)


@dg.job(executor_def=_executor(workers=1))
def chain_in_process() -> None:
    second(first())


@dg.job(executor_def=_executor(workers=1))
def wide_in_process() -> None:
    for op in _MEETING:
        op()


@dg.job(executor_def=_executor(workers=3))
def wide_in_workers() -> None:
    for op in _WIDE:
        op()


@dg.job(executor_def=_executor(workers=2))
def crashing_batch() -> None:
    z_crash()
    survivor()
    survivor.alias("survivor_2")()
    survivor.alias("survivor_3")()
    survivor.alias("survivor_4")()
    survivor.alias("survivor_5")()


@dg.job(executor_def=_executor(workers=1))
def cancelled_mid_step() -> None:
    cancels_then_blocks()
    spins()


def _cancelled_mid_step() -> dg.JobDefinition:
    return cancelled_mid_step


def _chain_in_process() -> dg.JobDefinition:
    return chain_in_process


def _wide_in_process() -> dg.JobDefinition:
    return wide_in_process


def _wide_in_workers() -> dg.JobDefinition:
    return wide_in_workers


def _crashing_batch() -> dg.JobDefinition:
    return crashing_batch


def _reconstructable(function: str) -> ReconstructableJob:
    if function == "_cancelled_mid_step":
        # Loaded from its file, the job would wait on events of a second copy of this module.
        return ReconstructableJob.for_module(__name__, function)
    return ReconstructableJob.for_file(__file__, function)


class _Run:
    """What a finished run reported: success, events and the outputs of steps that succeeded."""

    def __init__(self, function: str, **kwargs: object) -> None:
        with (
            dg.instance_for_test() as instance,
            dg.execute_job(
                _reconstructable(function), instance=instance, raise_on_error=False, **kwargs
            ) as result,
        ):
            self.success = result.success
            self.all_events = list(result.all_events)
            self.outputs = {
                key: result.output_for_node(key)
                for key in _events(self, DagsterEventType.STEP_SUCCESS)
                if key != "z_crash" and not key.startswith("survivor")
            }


def _events(result: Any, kind: DagsterEventType) -> list[str]:
    return [e.step_key for e in result.all_events if e.event_type == kind]


def test_dependent_steps_run_in_order_on_threads_of_the_run_process() -> None:
    result = _Run("_chain_in_process")

    assert result.success
    assert result.outputs["second"] == (os.getpid(), os.getpid())
    assert _events(result, DagsterEventType.STEP_START) == ["first", "second"]


def test_independent_steps_run_at_the_same_time_in_one_process() -> None:
    result = _Run("_wide_in_process")

    assert result.success
    outputs = [result.outputs[op.name] for op in _WIDE]
    assert {pid for pid, *_ in outputs} == {os.getpid()}
    assert len({thread for _, thread, *_ in outputs}) == len(_WIDE)
    latest_start = max(start for *_, start, _ in outputs)
    earliest_end = min(end for *_, end in outputs)
    assert latest_start < earliest_end


def test_a_wide_run_spreads_batches_over_worker_processes() -> None:
    result = _Run("_wide_in_workers")

    assert result.success
    pids = {result.outputs[op.name][0] for op in _WIDE}
    assert os.getpid() in pids
    assert len(pids) == 3
    assert sorted(_events(result, DagsterEventType.STEP_SUCCESS)) == sorted(op.name for op in _WIDE)


def test_a_failed_step_fails_only_itself() -> None:
    result = _Run("_chain_in_process", run_config={"ops": {"second": {"config": {"fail": True}}}})

    assert not result.success
    assert _events(result, DagsterEventType.STEP_FAILURE) == ["second"]
    assert _events(result, DagsterEventType.STEP_SUCCESS) == ["first"]


def test_a_worker_process_that_dies_fails_its_unfinished_steps() -> None:
    result = _Run("_crashing_batch")

    assert not result.success
    failed = set(_events(result, DagsterEventType.STEP_FAILURE))
    succeeded = set(_events(result, DagsterEventType.STEP_SUCCESS))
    assert "z_crash" in failed
    # Every step finished one way or the other: none is left running.
    assert failed | succeeded == {
        "z_crash",
        "survivor",
        "survivor_2",
        "survivor_3",
        "survivor_4",
        "survivor_5",
    }


def test_a_cancelled_run_stops_its_steps_on_threads(monkeypatch: pytest.MonkeyPatch) -> None:
    _SPINS_STARTED.clear()
    _CALL_RETURNS.clear()
    monkeypatch.setattr(step_threads, "INTERRUPT_GRACE_SECONDS", 0.2)
    started = time.monotonic()

    try:
        result = _Run("_cancelled_mid_step")
    finally:
        _CALL_RETURNS.set()

    # Ends with the grace, not when the blocked step's call returns.
    assert time.monotonic() - started < 15
    assert not result.success
    failures = {
        event.step_key: event.step_failure_data
        for event in result.all_events
        if event.event_type == DagsterEventType.STEP_FAILURE
    }
    assert set(failures) == {"cancels_then_blocks", "spins"}
    assert {failure.error_source.value for failure in failures.values()} == {"INTERRUPT"}
    # Python code stops at once; only the blocked call needs the grace.
    assert "still running" not in failures["spins"].error.message
    assert "still running" in failures["cancels_then_blocks"].error.message


@pytest.mark.parametrize(
    ("ready", "slots", "expected"),
    [
        (0, 4, []),
        (1, 4, [1]),
        (5, 4, [5]),
        (6, 4, [3, 3]),
        (25, 4, [7, 7, 7, 4]),
        (25, 1, [25]),
    ],
)
def test_ready_steps_split_into_batches_worth_a_worker(
    ready: int, slots: int, expected: list[int]
) -> None:
    keys = [f"step_{index}" for index in range(ready)]

    batches = step_threads.split_batches(keys, slots)

    assert [len(batch) for batch in batches] == expected
    assert [key for batch in batches for key in batch] == keys


def test_split_batches_property_preserves_all_keys_and_bounds_workers() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    @given(
        ready=st.integers(min_value=0, max_value=120),
        slots=st.integers(min_value=1, max_value=16),
    )
    def check(ready: int, slots: int) -> None:
        keys = [f"step_{index}" for index in range(ready)]
        batches = step_threads.split_batches(keys, slots)
        assert [key for batch in batches for key in batch] == keys
        assert all(batch for batch in batches)
        assert len(batches) <= slots
        if ready == 0:
            assert batches == []

    check()
