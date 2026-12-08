"""Runs whose worker process died are failed, never live ones."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from types import SimpleNamespace

import dagster as dg
from dagster._core.launcher.base import WorkerStatus

from phlo_dagster import run_worker_health
from phlo_dagster.run_worker_health import (
    RUN_WORKER_TAG,
    PhloRunLauncher,
    cli_worker_id,
    fail_orphaned_cli_runs,
)


@dg.asset
def orders() -> None:
    return None


def _job():
    return dg.Definitions(assets=[orders]).resolve_implicit_global_asset_job_def()


def _started_run(instance, worker: str | None):
    tags = {RUN_WORKER_TAG: worker} if worker else {}
    run = instance.create_run_for_job(_job(), tags=tags, status=dg.DagsterRunStatus.STARTED)
    assert instance.get_run_by_id(run.run_id).status == dg.DagsterRunStatus.STARTED
    return run.run_id


def _dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def test_cli_runs_of_dead_processes_on_this_host_are_failed() -> None:
    host = socket.gethostname()
    with dg.DagsterInstance.ephemeral() as instance:
        alive = _started_run(instance, cli_worker_id(host))
        dead = _started_run(instance, f"cli:{host}:{_dead_pid()}:12345")
        reused = _started_run(instance, f"cli:{host}:{os.getpid()}:1")
        elsewhere = _started_run(instance, f"cli:another-host:{_dead_pid()}:1")
        launched = _started_run(instance, None)

        failed = fail_orphaned_cli_runs(instance, hostname=host)

        assert sorted(failed) == sorted([dead, reused])
        status = {run_id: instance.get_run_by_id(run_id).status for run_id in failed}
        assert set(status.values()) == {dg.DagsterRunStatus.FAILURE}
        for run_id in (alive, elsewhere, launched):
            assert instance.get_run_by_id(run_id).status == dg.DagsterRunStatus.STARTED


def test_cleanup_failure_never_raises() -> None:
    broken = SimpleNamespace(get_run_records=lambda **_: (_ for _ in ()).throw(OSError("db")))
    assert fail_orphaned_cli_runs(broken) == []


class _Client:
    def __init__(self, can_cancel: bool | None) -> None:
        self.can_cancel = can_cancel

    def can_cancel_execution(self, request, timeout=None):
        if self.can_cancel is None:
            raise ConnectionError("code server down")
        from dagster._grpc.types import CanCancelExecutionResult
        from dagster._serdes import serialize_value

        return serialize_value(CanCancelExecutionResult(can_cancel=self.can_cancel))


def _health(monkeypatch, client) -> WorkerStatus:
    launcher = PhloRunLauncher()
    monkeypatch.setattr(launcher, "_get_grpc_client_for_termination", lambda _run_id: client)
    return launcher.check_run_worker_health(SimpleNamespace(run_id="run")).status


def test_launched_run_is_failed_only_when_its_code_server_forgot_it(monkeypatch) -> None:
    assert PhloRunLauncher().supports_check_run_worker_health
    assert _health(monkeypatch, _Client(True)) == WorkerStatus.RUNNING
    assert _health(monkeypatch, _Client(False)) == WorkerStatus.FAILED
    # Unreachable server or no code-server origin: never fail a possibly live run.
    assert _health(monkeypatch, _Client(None)) == WorkerStatus.RUNNING
    assert _health(monkeypatch, None) == WorkerStatus.RUNNING


def test_worker_id_names_host_process_and_start() -> None:
    host, pid, ticks = cli_worker_id("box").removeprefix("cli:").rsplit(":", 2)
    assert (host, int(pid)) == ("box", os.getpid())
    assert ticks == str(run_worker_health._start_ticks(os.getpid()))
