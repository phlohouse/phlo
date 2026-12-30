"""Run assets on a private copy of the lakehouse (``PrivateRunOrchestrator``).

The run is Dagster's own execution of the project's definitions, in a process
and an in-memory Dagster instance of its own. The project's Dagster never
hears of it: the live assets keep their last materialisation, and no sensor,
schedule or alert sees a run. The run journal does record it, so ``phlo logs``
shows it like any other.

The child process is :mod:`phlo_dagster.private_run_child`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.orchestrators.private_runs import run_in_child

if TYPE_CHECKING:
    from collections.abc import Sequence

    from phlo.capabilities.interfaces import PrivateRunResult

# On the failure of a step that builds several assets: each failed asset's own error.
ASSET_ERRORS_METADATA = "phlo/asset_errors"


def run_privately(
    assets: Sequence[str], *, ref: str, partition: str | None = None
) -> PrivateRunResult:
    """Run exactly ``assets`` on ``ref`` in a child process and return how each ended."""
    return run_in_child(
        "phlo_dagster.private_run_child",
        assets,
        ref=ref,
        partition=partition,
        orchestrator="Dagster",
    )
