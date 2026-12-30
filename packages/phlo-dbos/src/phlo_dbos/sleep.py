"""Let the machine sleep between runs: what the keeper of a hosted project asks of DBOS.

The worker starts what is due as soon as it is there, days that were missed included. So a
machine may sleep once a worker that started after it woke has looked at every schedule and
watched source, and nothing that it found is still to run. The questions are answered by
``python -m phlo_dbos.sleep``, like those of a deploy.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from phlo.deploy.answers import answer

if TYPE_CHECKING:
    from collections.abc import Sequence


def _activity(since: float) -> dict[str, Any]:
    from phlo_dbos import engine
    from phlo_dbos.code_deploy import name_of
    from phlo_dbos.locks import is_free
    from phlo_dbos.project import load_environment
    from phlo_dbos.schedules import LOOKED_CURSOR
    from phlo_dbos.worker import WORKER_LOCK

    load_environment()  # It can say where the run database is.
    store = engine.open_store()
    locks = engine.open_locks(store)
    runs, waiting, starting = [], [], []
    try:
        for launch in store.unfinished():
            if not is_free(locks, engine.launch_lock(launch["launch_id"])):
                runs.append(name_of(launch["plan"]))
            elif launch["origin"] != "cli":  # That one waits for the person who stopped it.
                waiting.append(name_of(launch["plan"]))
        if is_free(locks, WORKER_LOCK):
            starting.append("the worker, which has not started yet")
        elif (store.cursor(LOOKED_CURSOR) or 0) < since:
            starting.append("the worker, which has not looked at every schedule yet")
    finally:
        locks.close()
        store.close()
    # Without a worker nothing starts the ones that wait.
    return {
        "runs": runs if starting else [*runs, *waiting],
        "starting": [*waiting, *starting] if starting else [],
    }


def _times() -> dict[str, Any]:
    from phlo_dbos import engine
    from phlo_dbos.description import published
    from phlo_dbos.project import load_environment
    from phlo_dbos.schedules import stopped_cursor

    load_environment()
    store = engine.open_store()
    try:
        described = published(store) or {"jobs": []}
        jobs = [job for job in described["jobs"] if not store.cursor(stopped_cursor(job["name"]))]
    finally:
        store.close()
    return {
        "times": [[job["cron"], job["timezone"]] for job in jobs if job["cron"]],
        "watches": [job["assets"][0] for job in jobs if not job["cron"]],
    }


def main(arguments: Sequence[str]) -> int:
    """Answer one question with a JSON object on the last line of standard output."""
    if arguments[0] == "times":
        return answer(_times)
    return answer(lambda: _activity(float(arguments[1])))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
