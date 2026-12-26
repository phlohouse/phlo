"""Launches whose process is gone: killed, or on a machine that went off."""

from __future__ import annotations

from typing import Any

from phlo_dbos import engine
from phlo_dbos.locks import Locks, is_free
from phlo_dbos.settings import get_settings
from phlo_dbos.stack import handed_to_worker
from phlo_dbos.store import UNFINISHED, Store, has_database

RESUME = "phlo materialize --resume"


def interrupted_launches(store: Store, locks: Locks) -> list[dict[str, Any]]:
    """Launches that nobody runs. One that a running worker has yet to start only waits."""
    from phlo_dbos.worker import WORKER_LOCK

    worker = not is_free(locks, WORKER_LOCK)
    return [
        launch
        for launch in store.unfinished()
        if (launch["starts"] or not worker)
        and is_free(locks, engine.launch_lock(launch["launch_id"]))
    ]


def interrupted_runs() -> dict[str, str]:
    """The runs those launches had not finished, each with the command that carries on."""
    # In a stack the worker carries on by itself, and its database is out of reach from here.
    if handed_to_worker() or not has_database(get_settings().database_url):
        return {}
    store = engine.open_store()
    locks = engine.open_locks(store)
    try:
        return {
            run["run_id"]: RESUME
            for launch in interrupted_launches(store, locks)
            for run in store.runs_of(launch["launch_id"])
            if run["state"] in UNFINISHED
        }
    finally:
        locks.close()
        store.close()
