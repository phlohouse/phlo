### Added
- phlo: `phlo try` works on a puddle and a pond as `phlo init` creates them: with models in
  phlo-transform, and with runs on DBOS
- phlo-dbos: run assets on a private copy of the lakehouse. Such a run leaves no trace in the run history
  and sends no alerts
- phlo-transform: build on a private copy of the lakehouse, with a copy of the engine's state

### Changed
- phlo: `SessionQueryEngine.engine_session` takes a `ref`, and gives a session on that private copy
- phlo: every orchestrator refuses to write to a private copy outside the run that owns it, and
  refuses an asset there that has not said it can build on one

### Fixed
- phlo-transform: a run that the engine refuses because another model does not compile names that
  model and its error, instead of failing with "not reported"
- phlo: `phlo run --select '*'` builds every asset on DBOS and Airflow, as it does on Dagster
