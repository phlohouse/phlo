## Goal and scope

<!-- Link the issue. State the goal and non-goals. -->

## Change map and risk

<!-- Separate mechanical edits from behaviour changes. Name affected consumers,
material changes, known exceptions, and unresolved decisions. For material-change
criteria and approval expectations, see
docs/contributing/change-policy.md. -->

## Verification

<!-- Record commands, outcomes, and evidence links for the exact revision.
Distinguish fixtures from live-service and release qualification. Explain what
was not checked. Include rendered evidence for visible UI changes. -->

- [ ] For a fix, name the regression test that fails before the fix and passes
  after it, or justify why no regression test applies. For other changes, mark
  this item not applicable with a reason.
- [ ] For a fix, note whether a static check, type constraint, contract test,
  or runtime invariant can prevent the entire bug class (or why a unit
  regression test is sufficient).

## Recovery and maintainer decisions

<!-- For material changes, give the rollback or forward-recovery procedure,
data-loss boundaries, and recovery verification. A source revert alone does not
undo a migration or publication. Note any maintainer decision still pending.
Approval the maintainer gave an agent outside GitHub need not be repeated here.
This template does not authorise publication, deployment, or shared-settings
changes. -->
