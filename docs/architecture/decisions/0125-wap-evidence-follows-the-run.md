# ADR 0125: WAP Evidence Follows the Run

## Status

Accepted (2026-12-17).

- Decision owner: Phlo project maintainers
- Amends [ADR 0048](0048-blessed-run-evidence-composition.md) (blessed run-evidence composition) and builds on [ADR 0124](0124-write-audit-publish-on-airflow.md) (Write-Audit-Publish on Airflow).
- Replaces the WAP transform slot of [ADR 0126](0126-phlo-transform-in-blessed-core.md): the transform contribution follows the engine a run used, not the project's selected transformation provider.

## Context

ADR 0048 composes the WAP evidence profile from a fixed root of six contributions (dlt ingest, dbt transform, Pandera checks, Iceberg snapshot, Nessie catalogue change, orchestrator terminal) and requires each stage under its provider's name. In practice no promoted run ever reconciled complete:

- The hook recorder stored every stage it saw under the provider `hook`, so `ingest/dlt`, `check/pandera`, `publish/iceberg` and `publish/nessie` were never found.
- Iceberg reported its snapshots as `iceberg` observations rather than `publish`, and only when a caller passed an evidence context, which no caller did.
- dbt's transform events carried no project id, so the recorder dropped them.
- The profile always required dbt, so a run that only ingested could never be complete.
- Promotion reconciled before it recorded its own catalogue change, and nothing checked the outcome, so the gap went unnoticed.

## Decision

1. **Emitters declare their evidence provider.** Hook events and observations carry `evidence_provider`, the provider name of the emitting package's own profile contribution (`dlt`, `pandera`, `iceberg`, `nessie`, `dbt`, `transform`). An observation that adds records to a stage another event opened (dbt's or phlo-transform's artifacts) names the same `tool`, because stage records are immutable. The recorder files a stage under that provider; events that declare none stay under `hook` and satisfy no contribution. No core code names a provider.
2. **Assets declare the providers they use.** An asset decorator adds one tag per provider, `phlo/evidence.<provider>: declared`, for the evidence its runs will produce (for example dlt, plus Pandera when it validates; dbt and phlo-transform models declare their engine).
3. **The WAP profile is composed per run.** Promotion requires the contribution of the orchestrator that observed the run and of the catalogue that published it, plus the contributions of every provider the run's assets declared or its stored evidence shows. When the orchestrator cannot read its asset definitions, every discovered contribution is required. A required provider without a contribution leaves the profile unavailable, so the run is incomplete (fail closed).
4. **The orchestrator proves the end of the run with its terminal event**, not a lineage stage.
5. **Table stores record writes in the calling run.** Work inside `evidence_scope(project_id, run_id, attempt)` reports to that run without passing a context through every store API.
6. **Promotion reports the outcome.** After it records its own catalogue change, promotion reconciles the run again and writes `evidence_completeness`, `missing_evidence` and the composed `evidence_profile` into the WAP report. This is reported, not a gate: the publication has already happened. The release golden path requires a promoted run to be complete.

## Consequences

- Promoted WAP runs reconcile complete on Dagster and Airflow, and a missing provider shows by name in the WAP report and the run report.
- A third-party provider joins the WAP profile by contributing under its own name, declaring it on its assets and setting `evidence_provider` on what it emits.
- The profile digest now differs between runs that used different providers.

## Alternatives considered

- **Keep the fixed six-contribution root.** Rejected: an ingest-only run could never be complete, so completeness would stay meaningless.
- **Map hook stages to providers in the recorder.** Rejected: core would have to name every provider, against the capability rule.
- **Block promotion on post-publication completeness.** Rejected: the data is already published; the gate before publication stays as it was.
