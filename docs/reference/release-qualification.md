# Release qualification

The support manifest's release gates (`registry/support/v1.json`, ADR 0053) pass
only on evidence from the release golden path run at production qualification
scope against built release artifacts (ADR 0068). This page records the run that
the current gate states rest on.

An alpha manifest asks only for artifact-scope evidence, which skips the
production readiness preflight. Nightly and manual Release Rehearsal runs on main
use `scripts/release_golden_path.py --qualification production`, so they run every
demonstration. Pull request rehearsals keep the scope the manifest requires.

## Qualifying run

- Workflow: Release Rehearsal, manual run on `main`,
  [run 48269268406](https://github.com/phlohouse/phlo/actions/runs/48269268406)
  (2026-12-09).
- Candidate commit: `2e7d506`, version `0.19.0+candidate`, built once and pinned
  by digest in a rehearsal BOM. Nothing was published.
- Hosts: amd64 and arm64. Both merged evidence bundles have qualification
  `production` and conclusion `passed`, with all 25 demonstrations passed.
- Signing: every distribution and image was signed and verified with the release
  tools under the rehearsal identity.

## Gate evidence

### security

- `production_preflight`: `phlo services preflight --production --live` passed on
  the candidate's running stack (stage `runtime_attestation`). Sign-in with service
  tokens, the built-in authorization backend, signed audit and managed backend
  grants were on and verified. TLS, OIDC and separate workload identities were off
  (`not_enabled`).
- `negative_security`: an unauthenticated operations mutation was refused with
  `Authorization denied`.

### run_evidence

- `wap_promotion`, `wap_rejection`: write-audit-publish promoted a passing run and
  held a failing one.
- `run_report`: a reader scoped to one run read its report and was refused another.

### maintenance

- `plan_first_maintenance`: inventory, a mutation-free plan and a token-bound
  apply on a live table.

### upgrade_restore

- `lakehouse_upgrade_rollback`: in-place upgrade from the previous release and
  rollback.
- `lakehouse_upgrade_skip_release`: upgrade from two releases back.
- `backup_creation`, `backup_verification`, `restore_in_place`: whole-lakehouse
  backup, independent verification, wipe and restore, then the final row query.

### golden_path

- Every demonstration above, plus the fresh and retained-volume Observatory
  journeys, ingestion, transformation and row queries, from exact BOM artifacts.
- `alert_delivery` (phlo-alerting): one `alerts:` setting whose URL is a project
  secret; `phlo alerts test` reaches a webhook owned by the run, and a
  deliberately rejected WAP run reaches it from the Dagster daemon's
  `phlo_alerts` sensor as a `check_failed` alert naming that run
  (`scripts/release_integrations_acceptance.py`).
- `openbao_secret_provider` (phlo-openbao): `phlo secrets use openbao` moves the
  generated credentials into a real OpenBao server with a token limited to the
  project's entry, the project keeps no secrets file, every running service is
  recreated from what OpenBao returns and answers the final row query again, and
  `phlo alerts test` reads the alert URL back from OpenBao.

## What this does not cover

Passing gates do not make a release production ready. `current_release.production_ready`
stays `false` until a release is cut from qualified artifacts, so `production.status`
is `required_before_release`. The live readiness stage does not yet probe the edge
TLS endpoint, an API authorization matrix, external port reachability or an audit
canary, and there is no evidence from a live production deployment.
