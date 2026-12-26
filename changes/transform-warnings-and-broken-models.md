### Added
- phlo-transform: `-- @warn` at the top of a test makes the rows that it finds a
  warning. The run passes, the models after it are built, and the check shows
  the warning
- `phlo materialize` on DBOS prints a check that ran with its asset, failed, and
  does not block

### Fixed
- phlo-transform: one model with a mistake no longer stops every other model. It
  fails with the engine's message, as do the models that read it, and the rest
  is built. `phlo transform status` names them
- phlo-transform: a test that reads only sources is a check now, runs before the
  models that read them, and no longer fails runs that have nothing to do with it
- phlo-transform: an ephemeral model no longer fails when its asset runs
- phlo-transform: a test that reads a model that is not built yet names that model
- phlo-transform: a run in which one model fails still reports the lineage of the
  models that it built, and says why it failed when no model of it did
- phlo-transform: `phlo transform status` shows the adapter that the project's
  query engine decides, and `phlo transform check` refuses one that the engine
  does not have
- A blocking check that did not run, because its asset failed, is no longer
  reported as a check that failed
