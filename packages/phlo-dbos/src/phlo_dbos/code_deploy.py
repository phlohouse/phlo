"""Change the project's code between runs: what ``phlo deploy`` asks of DBOS.

The worker starts every run but a terminal's, so it is the worker that holds
them: it sees the hold in the project's folder, starts nothing more and notes
in the run database that it has stopped. The questions a deploy has are
answered by ``python -m phlo_dbos.code_deploy``, run where the run database is
reachable: this machine, or the worker's container.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from phlo.deploy.answers import answer

if TYPE_CHECKING:
    from collections.abc import Sequence


def _running(hold_id: str) -> dict[str, Any]:
    from phlo_dbos import engine
    from phlo_dbos.locks import is_free
    from phlo_dbos.project import load_environment
    from phlo_dbos.worker import HELD_CURSOR, WORKER_LOCK

    load_environment()  # It can say where the run database is.
    store = engine.open_store()
    locks = engine.open_locks(store)
    try:
        # Asked before the launches: once the worker holds, no new one gets a runner.
        holding = store.cursor(HELD_CURSOR) == hold_id or is_free(locks, WORKER_LOCK)
        running = [
            name_of(launch["plan"])
            for launch in store.unfinished()
            if not is_free(locks, engine.launch_lock(launch["launch_id"]))
        ]
    finally:
        locks.close()
        store.close()
    if not holding and not running:
        running = ["the worker, which has not stopped starting runs yet"]
    return {"running": running}


def name_of(plan: dict[str, Any]) -> str:
    """What a launch builds, for someone who waits for it."""
    assets = sorted(
        {key for run in plan["runs"] for unit in run["units"] for key in unit["assets"]}
    )
    named = ", ".join(assets[:3]) + (" and more" if len(assets) > 3 else "")
    return f"{named} ({plan['job']})"


def _load() -> dict[str, Any]:
    from phlo_dbos import engine
    from phlo_dbos.project import load_project
    from phlo_dbos.schedules import Schedules

    project = load_project()
    store = engine.open_store()
    locks = engine.open_locks(store)
    try:
        # Refuses a cron or a watch that cannot work, as the worker would.
        Schedules(project, store, locks, print).close()
    finally:
        locks.close()
        store.close()
    return {"assets": len(project.assets)}


def main(arguments: Sequence[str]) -> int:
    """Answer one question with a JSON object on the last line of standard output."""
    return answer(lambda: _running(arguments[1]) if arguments[0] == "running" else _load())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
