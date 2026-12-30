"""phlo's default executor: warm step workers, and one-step runs in the run's process."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import TYPE_CHECKING

import dagster as dg
import pytest
from dagster._core.code_pointer import ModuleCodePointer
from dagster._core.definitions.reconstruct import ReconstructableJob, ReconstructableRepository
from dagster._core.events import DagsterEventType
from dagster._core.execution.retries import RetryMode
from dagster._core.executor.in_process import InProcessExecutor
from dagster._core.executor.multiprocess import MultiprocessExecutor

from phlo_dagster import step_workers

if TYPE_CHECKING:
    from pathlib import Path


@dg.op
def first() -> int:
    return os.getpid()


@dg.op(config_schema={"fail": dg.Field(bool, default_value=False)})
def second(context, first_pid: int) -> tuple[int, int]:
    # Run config, not the environment: workers fork from a server started
    # earlier, so they do not see variables a test sets afterwards.
    if context.op_config["fail"]:
        raise RuntimeError("broken")
    return first_pid, os.getpid()


@dg.op
def only() -> int:
    return os.getpid()


_EXECUTOR = step_workers.step_worker_executor.configured({"max_concurrent": 2})


@dg.job(executor_def=_EXECUTOR)
def two_steps() -> None:
    second(first())


@dg.job(executor_def=_EXECUTOR)
def one_step() -> None:
    only()


def _two_steps() -> dg.JobDefinition:
    return two_steps


def _one_step() -> dg.JobDefinition:
    return one_step


def _reconstructable(function: str) -> ReconstructableJob:
    """The job loaded by file path, so worker processes find it from any directory."""
    return ReconstructableJob.for_file(__file__, function)


def _step_pids(result: dg.ExecuteJobResult) -> dict[str, int]:
    """The process each step ran in, from its STEP_START event."""
    return {
        event.step_key: event.pid
        for event in result.all_events
        if event.event_type == DagsterEventType.STEP_START
    }


def test_a_run_of_several_steps_runs_them_in_worker_processes() -> None:
    with dg.instance_for_test() as instance:
        result = dg.execute_job(_reconstructable("_two_steps"), instance=instance)

    assert result.success
    pids = _step_pids(result)
    assert set(pids) == {"first", "second"}
    assert os.getpid() not in pids.values()
    assert pids["first"] != pids["second"]


def test_a_one_step_run_runs_the_step_in_the_run_process() -> None:
    with dg.instance_for_test() as instance:
        result = dg.execute_job(_reconstructable("_one_step"), instance=instance)

    assert result.success
    assert _step_pids(result) == {"only": os.getpid()}


def test_a_failed_worker_step_fails_the_run() -> None:
    with dg.instance_for_test() as instance:
        result = dg.execute_job(
            _reconstructable("_two_steps"),
            instance=instance,
            run_config={"ops": {"second": {"config": {"fail": True}}}},
            raise_on_error=False,
        )

    assert not result.success
    failed = [
        e.step_key for e in result.all_events if e.event_type == DagsterEventType.STEP_FAILURE
    ]
    assert failed == ["second"]


def test_a_step_selection_of_one_step_runs_in_process() -> None:
    with dg.instance_for_test() as instance:
        result = dg.execute_job(
            _reconstructable("_two_steps"), instance=instance, op_selection=["first"]
        )

    assert result.success
    assert _step_pids(result) == {"first": os.getpid()}


def test_workers_default_to_a_forkserver_that_preloads_the_libraries() -> None:
    config = step_workers._with_warm_workers({"max_concurrent": 2})

    assert config["max_concurrent"] == 2
    preload = config["start_method"]["forkserver"]["preload_modules"]
    assert "dagster" in preload
    assert "dlt" in preload
    # Never phlo or the project's definitions: importing those can start threads.
    assert not any(module.split(".")[0].startswith("phlo") for module in preload)


def test_workers_for_phlos_definitions_start_with_collection_paused() -> None:
    config = step_workers._with_warm_workers({"max_concurrent": 2}, resumes_collection=True)

    preload = config["start_method"]["forkserver"]["preload_modules"]
    assert preload[0] == step_workers.WORKER_GC_MODULE
    # The pause module is the only phlo module, and it imports no logging.
    assert [m for m in preload if m.startswith("phlo")] == [step_workers.WORKER_GC_MODULE]


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        (SimpleNamespace(get_module=lambda: "phlo_dagster.framework.definitions"), True),
        (SimpleNamespace(get_module=lambda: "my_project.definitions"), False),
        (SimpleNamespace(get_module=lambda: None), False),
        (object(), False),
    ],
)
def test_only_phlos_definitions_resume_collection(job, expected) -> None:
    assert step_workers._loads_resuming_definitions(job) is expected


def test_the_executor_sees_the_reconstructable_job_it_checks(monkeypatch) -> None:
    seen = []
    check = step_workers._loads_resuming_definitions

    def spy(job):
        seen.append(job)
        return check(job)

    monkeypatch.setattr(step_workers, "_loads_resuming_definitions", spy)
    with dg.instance_for_test() as instance:
        result = dg.execute_job(_reconstructable("_two_steps"), instance=instance)

    assert result.success
    assert seen and all(isinstance(job, ReconstructableJob) for job in seen)


def test_phlos_definitions_loaded_by_module_resume_collection() -> None:
    # How tagged_materialize points Dagster at phlo's definitions (-m ...).
    pointer = ModuleCodePointer(step_workers.RESUMING_DEFINITIONS, "defs", working_directory=None)
    job = ReconstructableJob(ReconstructableRepository(pointer), "__ASSET_JOB")

    assert step_workers._loads_resuming_definitions(job) is True


def test_a_worker_collects_again_once_phlos_definitions_resume(tmp_path: Path) -> None:
    """A forkserver child starts paused and collects after the resume."""
    import subprocess
    import sys

    script = (
        "import gc, multiprocessing as mp\n"
        "def child(q):\n"
        "    paused = not gc.isenabled()\n"
        "    from phlo_dagster import startup_gc\n"
        "    startup_gc.resume()\n"
        "    q.put((paused, gc.isenabled(), gc.get_freeze_count() > 0))\n"
        "if __name__ == '__main__':\n"
        "    ctx = mp.get_context('forkserver')\n"
        "    ctx.set_forkserver_preload(['phlo_dagster.worker_gc'])\n"
        "    q = ctx.Queue()\n"
        "    p = ctx.Process(target=child, args=(q,))\n"
        "    p.start(); print(q.get(timeout=60)); p.join()\n"
    )
    path = tmp_path / "fork_child.py"
    path.write_text(script)
    out = subprocess.run(
        [sys.executable, str(path)], capture_output=True, text=True, check=True, cwd=tmp_path
    )
    assert out.stdout.strip().splitlines()[-1] == "(True, True, True)"


def test_a_configured_start_method_wins() -> None:
    chosen = {"spawn": {}}
    assert step_workers._with_warm_workers({"start_method": chosen})["start_method"] is chosen


def test_a_platform_without_forkserver_keeps_dagsters_default(monkeypatch) -> None:
    monkeypatch.setattr(step_workers.multiprocessing, "get_all_start_methods", lambda: ["spawn"])
    assert step_workers._with_warm_workers({"max_concurrent": 2}) == {"max_concurrent": 2}


def test_only_installed_libraries_are_preloaded(monkeypatch) -> None:
    monkeypatch.setattr(step_workers, "PRELOADED_MODULES", ("dagster", "no_such_library_x"))
    assert step_workers.preloaded_modules() == ["dagster"]


def test_importing_the_preloaded_libraries_starts_no_threads(tmp_path: Path) -> None:
    """Forking from the forkserver is only safe while it runs one thread."""
    import subprocess
    import sys

    script = (
        "import importlib, logging, sys, threading\n"
        "logging.basicConfig(level=logging.DEBUG)\n"
        "for name in sys.argv[1:]: importlib.import_module(name)\n"
        "print([t.name for t in threading.enumerate()])\n"
    )
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            step_workers.WORKER_GC_MODULE,
            *step_workers.preloaded_modules(),
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    )
    assert out.stdout.strip().splitlines()[-1] == "['MainThread']"


def test_the_executor_keeps_the_multiprocess_name_and_config() -> None:
    assert step_workers.step_worker_executor.name == "multiprocess"
    assert two_steps.executor_def.name == "multiprocess"


def test_one_step_plans_choose_the_in_process_executor() -> None:
    workers = MultiprocessExecutor(retries=RetryMode.DISABLED, max_concurrent=2)
    in_process = InProcessExecutor(retries=RetryMode.DISABLED, marker_to_close=None)
    chooser = step_workers.OneStepInProcessExecutor(workers, in_process)

    class Plan:
        def __init__(self, steps: list[str]) -> None:
            self.step_keys_to_execute = steps

    seen = []
    in_process.execute = lambda _context, plan: iter(seen.append(("in_process", plan)) or [])
    workers.execute = lambda _context, plan: iter(seen.append(("workers", plan)) or [])

    list(chooser.execute(None, Plan(["a"])))
    list(chooser.execute(None, Plan(["a", "b"])))

    assert [name for name, _plan in seen] == ["in_process", "workers"]
    assert chooser.retries == workers.retries
