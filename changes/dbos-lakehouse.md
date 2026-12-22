### Added
- phlo-dbos: run a lakehouse stack on DBOS. `phlo init <name> --orchestrator dbos --stack lakehouse`
  adds one service, `dbos-worker`, in place of Dagster's; `phlo materialize` and `phlo status` run in it
- phlo-dbos: Write-Audit-Publish, `approve=` holds and `phlo materialize --wait`. The process that
  runs the assets publishes them, so the command ends with the data published or says why it is not
- phlo-dbos: the Observatory shows DBOS runs, assets, schedules, partitions and checks, and can
  materialize, backfill, retry, cancel and pause schedules
- phlo-dbos: `phlo migrate history` carries the record of loaded days to and from DBOS
- phlo-api, phlo-observatory: a run that is still queued can be cancelled, on every orchestrator

### Fixed
- phlo-api: Write-Audit-Publish runs show in the Observatory's run list on Airflow, and one batch is
  listed once
- phlo-api: an asset that several jobs can run is materialized through the first of them, instead of
  being refused as having no unique job
- phlo-airflow: a failed check that is declared not blocking no longer stops a staged run from being
  published
- phlo-nessie: a staged run that changed nothing is published when its target moved meanwhile, instead
  of being held as `target_hash_drift`
- phlo-api, phlo-observatory: an asset can be materialized from the Observatory in a project whose
  table store has no branches (DuckLake), instead of being refused as "Nessie is unavailable"
- `phlo`: Ctrl-C while a command is still loading always stops it. Python could discard it, and
  `phlo materialize` then ran to its end
- `phlo doctor` checks every service the stack runs, including the API and the Observatory
