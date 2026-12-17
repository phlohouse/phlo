### Fixed
- phlo: promoted WAP runs can now reconcile complete. Stages are recorded under the provider that reported them (`evidence_provider` on hook events and observations) instead of all under `hook`, and the WAP profile is composed per run from the orchestrator, the publishing catalogue and the providers the run's assets declare (`phlo/evidence.<provider>` tags) or its evidence shows (ADR 0125).
- phlo-iceberg: snapshots are recorded as `publish` evidence of the run that wrote them (`evidence_scope`).
- phlo-dbt: transform and lineage evidence carries the logical run and project, and dbt's manifest and run results are recorded as artifacts.
- phlo-dlt: Pandera results from a staged contract are recorded as quality results of the run.

### Changed
- phlo: the WAP report records `evidence_completeness`, `missing_evidence` and the composed `evidence_profile` after promotion; the release golden path requires a promoted run to be complete.
- phlo-dagster: the `dagster.terminal` contribution is proven by the terminal event, not a lineage stage.
