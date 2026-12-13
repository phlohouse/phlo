### Changed

- `phlo materialize` runs in a warm worker inside the Dagster container: the
  first command loads the project's definitions as before and then starts a
  worker that keeps them loaded, and later commands fork from it instead of
  starting Python and loading everything again. Step workers of a run forked
  from it start with the definitions loaded too. In a medium lakehouse one
  asset went from 7.3 s to 4.1 s, 25 assets from 36 s to 21 s and a dbt group
  from 17.5 s to 11 s. Any change to the project's files, the installed code
  or the environment makes the next command run fresh and restart the worker.
  `PHLO_WARM_WORKER=false` turns it off.

### Fixed

- `phlo logs --run` lost the end of a step (its write, checks and outcome)
  when the step ran in a worker process and the machine was busy: worker
  processes exit without running `atexit`, so queued run-journal events were
  dropped. They are now delivered before the worker exits.
- A run's journal-only records (the run's outcome) were dropped when nothing
  had been logged in that process before them.
