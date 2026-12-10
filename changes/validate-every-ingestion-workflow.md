### Changed
- phlo: workflow validation (`phlo workflow check`, `phlo validate-workflow` and the Sources page) now works for every installed ingestion provider. A shared check imports the workflow file, finds the assets each provider registered and checks their cron expressions; each ingestion package adds its own checks through the optional `IngestionProviderPlugin.check_workflow`. Sling and files sources created from the Sources page are now validated instead of showing "Not validated".
- phlo: the `workflow_validation` capability now validates schema files only; `WorkflowValidator.validate_workflow_file` is removed.
- phlo-api: CSV upload readiness and loading use whichever installed package offers an upload source, instead of importing `phlo_dlt` by name.
- phlo-sling: workflows created from the Sources page no longer write an unused `<table>_sling.yml` file.

### Fixed
- phlo-sling: workflows created from the Sources page or `phlo workflow create` defined a replication function without the run-context argument Sling passes, so every run failed with a `TypeError`.
- phlo: `phlo workflow check` no longer fails on workflows whose provider has no schema file (Sling, files).
- phlo-sling: a replication that names no destination (no `target_conn`, `object` or target override), which is what the Sources page writes, failed with "Sling replication requires a destination object". It is now staged and committed to the project's table store, like a replication with `pii` or `on_schema_change`.
