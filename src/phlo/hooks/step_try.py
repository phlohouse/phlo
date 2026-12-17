"""Which try of an orchestrator step is running, for evidence identity.

An orchestrator retries a failed step inside the same run (Dagster's
``RetryPolicy``, Airflow's task ``retries``): the run's logical attempt does
not change, but the step runs again and reports its outcome again. Evidence
from the failed try and from the retry must not share identities, or the
retry's success is rejected as a replay of the failure and the run's evidence
stays failed for good. The orchestrator adapter wraps each step in
``step_try_scope``; event, stage and check identities include the try only
when it is a retry, so first tries keep their existing identities.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

_STEP_TRY: ContextVar[int] = ContextVar("phlo_step_try", default=0)


@contextmanager
def step_try_scope(retry_number: int | None) -> Generator[None]:
    """Run a step's work as its ``retry_number``-th retry (0 for the first try)."""
    token = _STEP_TRY.set(max(int(retry_number or 0), 0))
    try:
        yield
    finally:
        _STEP_TRY.reset(token)


def current_step_try() -> int:
    """The retry number of the running step: 0 on its first try."""
    return _STEP_TRY.get()


def step_try_identity() -> tuple[str, ...]:
    """Identity parts that set a retry's evidence apart; empty on a first try."""
    retry = _STEP_TRY.get()
    return (f"step_try:{retry}",) if retry > 0 else ()
