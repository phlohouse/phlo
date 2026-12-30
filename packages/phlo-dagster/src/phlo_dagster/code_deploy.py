"""Change the project's code between runs: what ``phlo deploy`` asks of Dagster.

Every run is queued, and only the daemon takes one from the queue or starts
one by schedule or sensor. With the daemon stopped (``services_starting_runs``)
runs asked for meanwhile wait in the queue, and the ones in progress go on in
the code server until they end.

``python -m phlo_dagster.code_deploy`` answers in the webserver's container,
which has the instance and the project.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from phlo.deploy.answers import answer

if TYPE_CHECKING:
    from collections.abc import Sequence


def _running() -> dict[str, Any]:
    from dagster import DagsterInstance, DagsterRunStatus, RunsFilter

    going = [DagsterRunStatus.STARTING, DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING]
    with DagsterInstance.get() as instance:
        runs = instance.get_runs(RunsFilter(statuses=going))
    return {"running": [_name(run) for run in runs]}


def _name(run: Any) -> str:
    assets = sorted(key.to_user_string() for key in run.asset_selection or ())
    named = ", ".join(assets[:3]) + (" and more" if len(assets) > 3 else "")
    return f"{named or run.job_name} (run {run.run_id[:8]})"


def _load() -> dict[str, Any]:
    from phlo_dagster.framework.definitions import build_definitions

    graph = build_definitions().resolve_asset_graph()
    return {"assets": len(graph.materializable_asset_keys)}


def main(arguments: Sequence[str]) -> int:
    """Answer one question with a JSON object on the last line of standard output."""
    return answer(lambda: _running() if arguments[0] == "running" else _load())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
