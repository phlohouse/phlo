"""Runs that a killed process or a machine that went off left unfinished.

The journal only tells that such a run went quiet, which a long step does too.
An orchestrator that knows better says so (``InterruptedRuns``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.capabilities.interfaces import InterruptedRuns
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.runs.journal import RunSummary
    from phlo.runs.tree import RunTree

logger = get_logger(__name__)


def note_interrupted(runs: Iterable[RunSummary | RunTree]) -> None:
    """Mark those of ``runs`` that nothing works on any more.

    The orchestrator is only asked when a run gave no verdict of its own.
    """
    open_runs = [run for run in runs if not run.has_verdict]
    if not open_runs:
        return
    from phlo.orchestrators.selection import get_active_orchestrator

    try:
        orchestrator = get_active_orchestrator()
        if not isinstance(orchestrator, InterruptedRuns):
            return
        found = orchestrator.interrupted_runs()
    except Exception as exc:  # noqa: BLE001  # reason: runs are shown as the journal has them
        logger.debug("interrupted_runs_unknown", error=str(exc))
        return
    for run in open_runs:
        run.carry_on = found.get(run.run_id, "")
