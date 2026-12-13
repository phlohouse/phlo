"""Phlo's default Linux executor: step worker processes that start warm.

Dagster's multiprocess executor starts every step in a new Python process
(``spawn``) that imports Dagster, phlo, dlt, pyiceberg and pandas before the
step's own work begins. In a medium lakehouse that start took about five of
the seven seconds a small ingestion step took.

:func:`step_worker_executor` is the multiprocess executor with two changes:

* Workers fork from a ``forkserver`` that has already imported the heavy
  third-party libraries (:data:`PRELOADED_MODULES`), so a worker starts in
  about a second. Only libraries that start no threads when imported are
  preloaded, so forking from the server is safe.
* In a run forked from the warm worker, which checked that loading the
  definitions leaves no thread running once run telemetry is released, the
  forkserver also loads phlo's definitions (:data:`DEFINITIONS_PRELOAD_MODULE`),
  so a worker starts with them loaded instead of loading them again.
* A run with exactly one step (one asset, or one dbt group of many models)
  runs it in the run's own process. A worker process would add only its
  start-up time to such a run.

A worker inherits the environment the forkserver started with, at the run's
first multi-step execution: phlo sets what steps read (for example
``PHLO_AUTO_REFRESH_CONTRACTS=0`` once contracts are refreshed) while loading
definitions, before that.

Platforms without ``forkserver`` (Windows) keep Dagster's ``spawn`` workers.
A ``start_method`` in the run's executor config still wins over the
forkserver default, and the forced executors in
:class:`~phlo_dagster.settings.DagsterSettings` still replace this one.
"""

from __future__ import annotations

import importlib.util
import multiprocessing
from collections.abc import Iterator
from typing import Any

import dagster as dg
from dagster._core.definitions.executor_definition import (
    _core_in_process_executor_creation,
    _core_multiprocess_executor_creation,
)
from dagster._core.executor.base import Executor

#: Third-party libraries every phlo step imports; the forkserver imports them
#: once. phlo's own packages are left out on purpose: importing them sets up
#: phlo's logging, whose exporters start a background thread on the first
#: event, and a process must not fork while another thread may hold a lock.
PRELOADED_MODULES = (
    "dagster",
    "dagster_postgres",
    "sqlalchemy",
    "structlog",
    "pydantic_settings",
    "pyarrow",
    "pandas",
    "dlt",
    "pyiceberg.catalog",
)


#: Imported first by the forkserver: pauses garbage collection for the workers
#: it forks until their definitions are loaded (see ``phlo_dagster.worker_gc``).
WORKER_GC_MODULE = "phlo_dagster.worker_gc"
#: The definitions module that resumes collection once it has loaded.
RESUMING_DEFINITIONS = "phlo_dagster.framework.definitions"


#: Imported last by the forkserver when the definitions are known to fork
#: safely: workers then start with them loaded (see ``phlo_dagster.worker_definitions``).
DEFINITIONS_PRELOAD_MODULE = "phlo_dagster.worker_definitions"

_definitions_fork_safely = False


def preload_definitions_in_workers() -> None:
    """Let this process's forkserver load phlo's definitions before forking workers.

    Only for a process that knows loading the definitions in this environment
    leaves no thread running once run telemetry is released: a run forked
    from the warm worker (``phlo_dagster.warm_worker``), which checked exactly
    that before serving. Without it, workers load the definitions themselves.
    """
    global _definitions_fork_safely
    _definitions_fork_safely = True


def _loads_resuming_definitions(job: Any) -> bool:
    """Whether a worker for ``job`` loads the definitions that resume collection."""
    # Only a reconstructable job knows its module; an in-memory one has no workers.
    get_module = getattr(job, "get_module", None)
    return get_module is not None and get_module() == RESUMING_DEFINITIONS


def preloaded_modules() -> list[str]:
    """The preloadable libraries installed in this environment (a missing one is skipped)."""
    installed = []
    for name in PRELOADED_MODULES:
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if found:
            installed.append(name)
    return installed


class OneStepInProcessExecutor(Executor):
    """Run a one-step plan in this process and anything larger in worker processes."""

    def __init__(self, workers: Executor, in_process: Executor) -> None:
        self._workers = workers
        self._in_process = in_process

    @property
    def retries(self) -> Any:
        return self._workers.retries

    @property
    def step_dependency_config(self) -> Any:
        return self._workers.step_dependency_config

    def execute(self, plan_context: Any, execution_plan: Any) -> Iterator[Any]:
        steps = execution_plan.step_keys_to_execute
        chosen = self._in_process if len(steps) == 1 else self._workers
        yield from chosen.execute(plan_context, execution_plan)


def _with_warm_workers(config: dict[str, Any], resumes_collection: bool = False) -> dict[str, Any]:
    """Default to forkserver workers that preload phlo's libraries.

    With ``resumes_collection`` (the job's definitions resume garbage
    collection once loaded) workers also start with collection paused.
    Platforms without ``forkserver`` (Windows) keep Dagster's own default.
    """
    if config.get("start_method"):
        return config
    if "forkserver" not in multiprocessing.get_all_start_methods():
        return config
    preload = preloaded_modules()
    if resumes_collection:
        preload = [WORKER_GC_MODULE, *preload]
        if _definitions_fork_safely:
            preload.append(DEFINITIONS_PRELOAD_MODULE)
    return {**config, "start_method": {"forkserver": {"preload_modules": preload}}}


@dg.executor(
    name="multiprocess",
    config_schema=dg.multiprocess_executor.config_schema.as_field(),
    requirements=dg.multiprocess_executor.get_requirements,
)
def step_worker_executor(init_context: dg.InitExecutorContext) -> Executor:
    """The multiprocess executor with warm workers and in-process single steps."""
    config = dict(init_context.executor_config)
    resumes = _loads_resuming_definitions(init_context.job)
    workers = _core_multiprocess_executor_creation(_with_warm_workers(config, resumes))
    in_process = _core_in_process_executor_creation(
        {
            "retries": config["retries"],
            "step_dependency_config": config.get("step_dependency_config"),
        }
    )
    return OneStepInProcessExecutor(workers, in_process)
