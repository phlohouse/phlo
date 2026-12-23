### Added
- phlo: add `phlo deploy VERSION`, which puts a git tag or commit of the project live. It loads the
  version in a separate copy first, lets running jobs finish while new ones wait, and returns to the
  old version if the new one does not load where it runs. `phlo deploy --back` returns to the version
  before and lists the tables written since, and `phlo deploy --status` shows what is live
- phlo: mark every run with the project's git version. `phlo logs`, `phlo logs --diff`, `phlo why` and
  the run evidence show it
- phlo: add the `CodeDeployOrchestrator` capability, so an orchestrator can hold its runs during a
  deploy without core knowing it. Dagster, DBOS and Airflow have it
