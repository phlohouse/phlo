"""``python -m phlo_dbos.runner <launch id>``: run one launch the worker started."""

from __future__ import annotations

import contextlib
import sys

import click
from phlo.exceptions import PhloConfigError, PhloInfrastructureError

from phlo_dbos.store import Store


def _could_not_load(store: Store, launch_id: str, job: str, error: Exception) -> int:
    """End a launch whose project cannot be imported, which no resume would mend."""
    from phlo_dbos import reporting

    message = f"The workflows could not be loaded: {error}"
    click.echo(f"[{job}] {message}", err=True)
    ended = store.fail_launch(launch_id, message)
    assets = store.assets_of(launch_id)
    for run in ended:
        reporting.run_ended(run, assets)
    return 1


def main(argv: list[str]) -> int:
    """Run the launch; 0 when it succeeded or another process has it."""
    from phlo_dbos import engine
    from phlo_dbos.console import LaunchPrinter
    from phlo_dbos.project import load_environment, load_project

    launch_id = argv[0]
    try:
        load_environment()  # It can say where the run database is.
        store = engine.open_store()
    except (PhloConfigError, PhloInfrastructureError) as error:
        # Still recorded as waiting, so the worker tries it again.
        click.echo(str(error), err=True)
        return engine.EXIT_INTERRUPTED
    locks = engine.open_locks(store, on_lost=engine.database_lost)
    try:
        # Claimed before the project loads, which takes seconds: until then the
        # launch would look interrupted.
        with engine.claimed(locks, launch_id):
            launch = store.launch(launch_id)
            job = launch["plan"]["job"] if launch else launch_id
            starts = None
            if launch and launch["finished_at"] is None:
                # Counted before the project loads: that can be what kills it.
                starts = engine.note_start(store, launch_id)
            with engine.stopping_at_once(store, launch_id):
                try:
                    project = load_project()
                except Exception as exc:  # noqa: BLE001  # reason: recorded as the launch's failure
                    return _could_not_load(store, launch_id, job, exc)
                state = engine.run_launch(
                    launch_id,
                    project=project,
                    store=store,
                    locks=locks,
                    starts=starts,
                    emit=LaunchPrinter(lambda line: click.echo(line), prefix=f"[{job}] "),
                )
        return 0 if state == "success" else 1
    except engine.LaunchBusy as busy:
        click.echo(str(busy), err=True)
        return 0
    finally:
        with contextlib.suppress(Exception):
            engine.forget_expired(store)
        locks.close()
        store.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
