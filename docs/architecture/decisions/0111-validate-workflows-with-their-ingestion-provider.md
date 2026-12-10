# ADR 0111: Validate workflows with their ingestion provider

## Status

Accepted (2026-12-10).

- Decision owner: Phlo project maintainers
- Builds on [ADR 0110](0110-files-as-a-first-class-source.md) (files as a source) and the capability rule that shared code decides from declarations, never from a package's name.

## Context

The only workflow validator was phlo-pandera's. It looked for `@phlo.ingest.dlt` and `@phlo_ingestion` decorators in the source text and checked DLT decorator arguments with regular expressions. A Sling or files workflow therefore failed validation, so their authoring providers named no file for the Sources page to validate and Observatory showed "Not validated". Because nothing checked them, a defect went unnoticed: the Sling scaffold wrote a replication function without the run-context argument Sling passes, so every run of a Sling source created from the page failed. CSV upload readiness in phlo-api also imported `phlo_dlt` by name.

## Decision

1. **One shared check for every provider.** `phlo.workflow_validation.check_workflow_file(path)` imports the workflow file under a private module name (project modules are imported afresh and the process's copies put back) and compares each installed ingestion provider's asset retriever before and after. The assets that appeared show which providers the file uses. A file is invalid when it cannot be imported (decorators validate their arguments at import time, so their errors surface here), when it defines no ingestion asset with an installed provider, or when a check reports an error. Every asset's cron expression is checked here, once for all providers.
2. **Each ingestion package adds its own checks.** `IngestionProviderPlugin.check_workflow(workflow: IngestionWorkflow) -> Iterable[WorkflowFinding]` is optional and returns nothing by default. It receives the file's module and only the assets that provider registered, so it never imports the file again. Findings are `error` (invalid) or `warning` (shown, not blocking). phlo-dlt checks snake_case names, the `partition_date` argument and missing `freshness_hours`; phlo-sling checks the run-context argument; phlo-files warns about unset `${NAME}` secrets and missing folders.
3. **Everything uses it.** `phlo workflow check`, `phlo validate-workflow` and `POST /api/v1/authoring/workflows/validate` (which now also returns `warnings`, `providers` and `asset_keys`). Sling and files authoring providers name their workflow file for validation, so the Sources page validates them.
4. **Schema files stay a capability.** The `workflow_validation` capability now validates schema files only; `WorkflowValidator.validate_workflow_file` is removed. A missing inferred schema file is no longer an error for `phlo workflow check`, since Sling and files workflows have none.
5. **CSV uploads by declaration.** The upload flow uses the installed source kind whose contribution declares `browser_flow: file-upload` and has an authoring provider; readiness says so when none is installed, and new upload asset ids are `<provider>_upload_<id>`.

## Consequences

- A third-party ingestion package is validated with no change to phlo; implementing `check_workflow` is optional.
- Validation runs workflow module code, as the Pandera validator did. The API process keeps the assets a validated file registered until it restarts; nothing reads them there.
- The Sling scaffold writes only the workflow module; the unused `<table>_sling.yml` beside it is gone.
- Running the page-created Sling source in a fresh lakehouse also showed that a replication with no destination could not run. It now lands through the project's table store, as staged replications (`pii`, `on_schema_change`) already did, so it works on any table store without a Sling connection for it.

## Alternatives considered

- **Matching decorators in the source text per provider.** Rejected: providers are imported under many names (`phlo_ingestion`, `phlo_sling_replication`, `phlo.ingest.files`), and text matching misses errors that only import reveals.
- **A `workflow_validation` capability per provider.** Rejected: resolution would become ambiguous with several installed, and a validator would have to re-import the file to find its own assets.
