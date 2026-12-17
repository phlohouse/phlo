"""Wait for a Write-Audit-Publish run on Dagster to be published, blocked or failed.

The report-following wait lives in :mod:`phlo.orchestrators.wap.wait`; this
adds Dagster's run status, so a run that fails in Dagster ends the wait at
once instead of at the timeout.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path

from phlo.orchestrators.wap.wait import RunEnded, WapOutcome
from phlo.orchestrators.wap.wait import wait_for_wap_outcome as _wait_for_report
from phlo.wap_evidence import WapEvidence

from phlo_dagster.operations import get_run_status
from phlo_dagster.settings import get_process_settings

__all__ = ["WapEvidence", "WapOutcome", "wait_for_wap_outcome"]

_FAILED_RUN_STATUSES = frozenset({"FAILURE", "CANCELED", "CANCELLED", "ABORTED"})


def wait_for_wap_outcome(
    *,
    logical_run_id: str,
    run_id: str,
    dagster_url: str,
    access_token: str | None,
    timeout_seconds: float,
    poll_seconds: float = 2.0,
    project_root: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> WapOutcome:
    """Follow a launched WAP run in Dagster and its WAP report until one settles."""

    def run_ended() -> RunEnded | None:
        status = asyncio.run(
            get_run_status(dagster_url=dagster_url, run_id=run_id, access_token=access_token)
        ).upper()
        if status not in _FAILED_RUN_STATUSES:
            return None
        return RunEnded(
            reason_code=f"dagster_run_{status.lower()}",
            message=f"The Dagster run ended {status}; nothing was published.",
        )

    return _wait_for_report(
        logical_run_id=logical_run_id,
        run_id=run_id,
        timeout_seconds=timeout_seconds,
        run_ended=run_ended,
        poll_seconds=poll_seconds,
        project_root=project_root or Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")),
        sleep=sleep,
    )
