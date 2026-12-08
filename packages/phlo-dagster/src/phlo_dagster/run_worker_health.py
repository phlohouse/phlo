"""Fail Dagster runs whose worker process died, so a crash does not leave them running.

Dagster marks a run finished from inside its worker process. When that process
dies with its container, as the run worker does when the code server or the
webserver container is killed, nothing ever finishes the run: it shows as
running forever, and a WAP run's audit branch is retained forever.

Phlo runs work in two places:

- Runs launched through the run queue (Observatory, WAP, backfills) execute
  as subprocesses of the code server. ``PhloRunLauncher`` lets Dagster's run
  monitoring ask the code server whether it still executes a run; a server
  that answers and does not know the run means its worker is gone.
- ``phlo materialize`` executes runs in-process in the webserver container.
  ``phlo_dagster.tagged_materialize`` tags them with their host, process ID
  and process start time. When the webserver starts, and before each
  ``phlo materialize``, ``fail_orphaned_cli_runs`` fails the tagged runs of
  that host whose process no longer exists.

A worker whose state cannot be read is assumed alive: an unreachable code
server never fails a run.
"""

from __future__ import annotations

import os
import socket
from typing import Any

from dagster import DefaultRunLauncher
from dagster._core.launcher.base import CheckRunHealthResult, WorkerStatus

from phlo.logging import get_logger

logger = get_logger(__name__)

RUN_WORKER_TAG = "phlo/run_worker"
CLI_WORKER_PREFIX = "cli:"


def _start_ticks(pid: int) -> int | None:
    """Return a process's start time in clock ticks since boot, or None if it is gone."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as handle:
            return int(handle.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def cli_worker_id(hostname: str | None = None, pid: int | None = None) -> str:
    """Return the worker tag value for an in-process run: host, process and its start.

    The start time tells a live process from a later one that reused its PID.
    """
    pid = os.getpid() if pid is None else pid
    return f"{CLI_WORKER_PREFIX}{hostname or socket.gethostname()}:{pid}:{_start_ticks(pid)}"


def _cli_worker_alive(worker: str, hostname: str) -> bool | None:
    """Return whether a tagged in-process worker on this host still runs.

    None when the tag names another host, whose processes cannot be seen here.
    """
    try:
        host, pid, ticks = worker.removeprefix(CLI_WORKER_PREFIX).rsplit(":", 2)
        pid_number = int(pid)
    except ValueError:
        return None
    if host != hostname or ticks == "None":
        return None
    return str(_start_ticks(pid_number)) == ticks


class PhloRunLauncher(DefaultRunLauncher):
    """``DefaultRunLauncher`` that can tell run monitoring when a run worker died."""

    @property
    def supports_check_run_worker_health(self) -> bool:
        """Return True: the code server can say whether it still runs a run."""
        return True

    def check_run_worker_health(self, run: Any) -> CheckRunHealthResult:
        """Return FAILED only when the run's code server answers and does not know it."""
        from dagster._grpc.types import CanCancelExecutionRequest, CanCancelExecutionResult
        from dagster._serdes import deserialize_value

        try:
            client = self._get_grpc_client_for_termination(run.run_id)
        except Exception:  # noqa: BLE001 - unreadable state is not evidence of death
            client = None
        if client is None:
            # Not launched through a code server (or already finished).
            return CheckRunHealthResult(WorkerStatus.RUNNING, "run worker state unavailable")
        try:
            result = deserialize_value(
                client.can_cancel_execution(
                    CanCancelExecutionRequest(run_id=run.run_id), timeout=10
                ),
                CanCancelExecutionResult,
            )
        except Exception:  # noqa: BLE001 - an unreachable server may still run it
            return CheckRunHealthResult(WorkerStatus.RUNNING, "code server unreachable")
        if result.can_cancel:
            return CheckRunHealthResult(WorkerStatus.RUNNING)
        return CheckRunHealthResult(
            WorkerStatus.FAILED,
            "The code server is not executing this run: its worker process stopped, "
            "for example because the code server restarted.",
        )


def fail_orphaned_cli_runs(instance: Any, *, hostname: str | None = None) -> list[str]:
    """Fail unfinished in-process runs of this host whose worker process is gone.

    Returns the IDs of the runs it failed. Best effort: errors are logged.
    """
    from dagster import DagsterRunStatus, RunsFilter

    host = hostname or socket.gethostname()
    failed: list[str] = []
    try:
        records = instance.get_run_records(
            filters=RunsFilter(
                statuses=[
                    DagsterRunStatus.STARTING,
                    DagsterRunStatus.STARTED,
                    DagsterRunStatus.CANCELING,
                ]
            )
        )
        for record in records:
            run = record.dagster_run
            worker = str(run.tags.get(RUN_WORKER_TAG) or "")
            if not worker.startswith(CLI_WORKER_PREFIX):
                continue
            if _cli_worker_alive(worker, host) is not False:
                continue
            instance.report_run_failed(
                run,
                f"The run's worker process ({worker}) is no longer running, for example "
                "because its container restarted; the run did not finish.",
            )
            failed.append(run.run_id)
    except Exception:  # noqa: BLE001 - callers must not fail on cleanup
        logger.warning("orphaned_cli_run_cleanup_failed", host=host, exc_info=True)
        return failed
    if failed:
        logger.warning("orphaned_cli_runs_failed", host=host, run_ids=failed)
    return failed
