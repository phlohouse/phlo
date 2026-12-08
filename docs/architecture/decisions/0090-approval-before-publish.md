# ADR 0090: Approval before publish as a WAP policy

## Status

Accepted (2026-12-08).

- Decision owner: Phlo project maintainers
- Builds on the Write-Audit-Publish lifecycle (`docs/concepts/write-audit-publish.md`) and ADR 0082 (declared capabilities, not engine names).
- Roadmap: Phase 1 governance, `@phlo.approve`.

## Context

WAP stages a run's writes on a candidate (a Nessie branch, or candidate snapshots in a snapshot-promotion catalog), audits them with checks, and the promotion sensor publishes the candidate when the checks pass. Some data should not be published on checks alone: a person has to look at it first. That sign-off has to record who approved which candidate and when, and it must not let a change made after review slip through.

## Decision

1. **A policy argument, not a decorator.** Every stage decorator takes `approve=True`: `@phlo.ingest.dlt`, `@phlo.ingest.sling` (and `SlingReplication`), `@phlo.publish`, `@phlo.transform.sql`. SQL models ask with the `phlo:approve` tag, and dbt models also with `meta: {phlo: {approve: true}}`. `wap.require_approval: true` in `phlo.yaml` holds every publication. The policy is the asset tag `phlo/approve: required`, so shared code reads it and no engine is named.
2. **Capability check.** Approval holds a WAP candidate, so engines that write past the candidate cannot honour it. The shared ingestion resolver refuses `approve` for an engine that declares `policy_application: none` (Airbyte), from that declaration. `wap.require_approval` without `wap.enabled` is a configuration error.
3. **Fail closed at both ends.** An asset with the policy refuses to run outside a WAP run, before it writes, because its write would publish directly. The promotion sensor reads the policy from the code location's asset graph; if it cannot, it holds the run for approval instead of assuming none is needed.
4. **Bound to the candidate.** The sensor holds an audited run with `promotion_blocked` / `approval_required` and records the candidate identity (branch hash, or candidate snapshot IDs). A decision names that candidate. Branch publication passes the approved hash as the compare-and-swap source hash, so only the approved content can merge. A candidate that changes is held again (`approval_stale`).
5. **Write-once decisions.** `phlo wap approve|reject` and `POST /api/v1/wap/runs/{id}/approval` (scope `lakehouse:operate`, idempotent, audited) write one decision file per run and candidate under `.phlo/state/wap-approvals`, created atomically so concurrent approve and reject cannot both win. A rejection needs a reason. The sensor copies the decision into the WAP report and the promotion's run-evidence observation.
6. **Retention.** A held run sets `review_required`, which both cleanup sensors already respect, so its candidate is kept while it waits. A rejected run is left for normal retention.

## Consequences

- Off by default; projects that do not use it see no change.
- Observatory's WAP tab shows what a held run waits on and who decided, and offers a Review dialog to approve or reject.
- Kafka consumers publish their own candidates inside the run, so they take no `approve` argument.
- Separation of duties (approver must differ from the launcher) and approval by named roles are not part of this decision; any principal with `lakehouse:operate` can decide.

## Alternatives considered

- **A separate `@phlo.approve` decorator.** Rejected: one decorator family per stage, with policies as arguments.
- **Electronic signatures for every approval.** Rejected as the default: signatures need regulated-mode keys and MFA. The existing `audit.second_gold_reviewer` setting and signed branch merges remain for regulated deployments.
