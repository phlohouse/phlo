# Dependency assessment and remediation

The security workflow reads every tracked `uv.lock`, `package-lock.json` and
`npm-shrinkwrap.json` from `git ls-tree` at the exact assessment SHA, including
examples. It never installs dependencies or executes inspected revision code.
The historical writer lock path maps to its current product identity. Other
lock additions and moves introduce risk; deletion removes that inventory.
Workspace and Git dependencies have no registry version to query and are outside
the OSV registry assessment. Unsupported registry sources fail closed.

## Verdicts

`scripts/dependency_delta.py --base <SHA> --head <SHA> --output <file>` queries
each distinct registry version once, sharing advisory results between revisions.
Introduced vulnerable versions block at every severity. A changed version
that replaces one version (gone from the same lockfile) and carries no advisory
that version lacked adds no known risk, so it counts as existing, not introduced. `--mode queue` performs
a fresh full assessment and additionally blocks existing findings that have a
fixed version and no valid waiver. Existing findings with no fixed version yet
are listed under `unfixed` as notices and block once a fix is published. `--mode release` reads only the shipped lockfiles (`uv.lock` and
the Observatory frontend lock) and blocks their fixable critical, high or
unrated findings without a valid waiver; the result is under `release_blocking`.
Exit codes are 0 (accepted), 1 (risk blocks), 2 (assessment unavailable).
Structured artifacts include inventory and introduced/existing findings even
when risk blocks; scanner errors cannot produce a clean verdict.

`security/dependency-risks.json` is deliberately empty. Baseline cleanup belongs
to #1063, not automatic grandfathering. Each waiver must specify the exact
lockfile, ecosystem, name, version, advisory, severity, Boolean exploited status,
owner, rationale, first_seen and expires. Dates must be timezone-aware ISO 8601.
The maximum window starts at first_seen: critical or exploited 7 days, high 30
days, moderate/low 90 days. Unknown severity, malformed, duplicate or expired
records fail closed. OSV severity must confirm the record; missing severity
cannot be waived. Remove expired records rather than resetting first_seen. The
maintainer must verify exploitation status and first-seen evidence; these
cannot be reliably inferred from registry queries.

The maintainer approves a waiver by merging it to `main`, and may approve their
own (ADR 0063). The assessment always reads the ledger from the trusted `main`
checkout, never the proposed revision's ledger, so an unmerged waiver has no
effect. An agent or bot cannot own a waiver.

## Daily ownership and handoff

The daily security schedule produces a complete assessment independent of agent
availability. Repository maintainers own unavailable scans and unaccepted risks;
critical/exploited findings require immediate escalation to the security contact
in SECURITY.md, high findings same-day assignment, and other findings assignment
before the next daily scan. Deduplicate remediation by advisory, package and
version, retaining all affected lockfiles and named owners in the existing issue.

Phlo's existing `phlo-maintenance` mode attempts advisory remediation before
routine work on every scheduled wake-up. It reconciles the independent assessment
and outstanding advisory issues, including bot-authored issues, with current
main. An existing issue does not suppress a verified mechanical fix. Renovate
remains the preferred updater for routine work, and existing remediation PRs take
precedence over new PRs. Protected CI verifies every update.
The agent runs resolvers for every affected consumer and focused checks in its
orb checkout. It verifies candidate locks against the advisory and checks for
new vulnerable versions before opening or updating a draft PR. Findings without
a fix, compatibility decisions, and failed checks remain issue-only escalations.
Existing issues are retained rather than duplicated, with blockers reported in
the maintenance result. The agent searches issues/PRs before publishing and
permits one bounded issue or draft PR per wake-up via
`publish_phlo_maintenance_issue` / `publish_phlo_maintenance_pull_request`.
The writer remains the only GitHub write path: the agent never pushes with Git.
It cannot run release scanners, approve risks, change workflows or change live
settings.
The scheduled Security workflow calls the trusted-main `dependency-triage.yml`
reusable workflow after dependency assessment. It authenticates the scheduled
Security run and exact SHA/attempt, requires its dependency-assessment job to be
complete, verifies the matching JSON artifact, and reuses matching
advisory/package PRs before creating or updating deduplicated security issues.
PR comments preserve all consumer paths; ordinary version bumps do not count as
advisory remediation. Unavailable scans create maintainer-owned escalation
issues. Scheduled maintenance reads this backlog directly and does not depend on
immediate triage. Issues created with the fallback `github.token` start no
workflow; configure `PHLO_DEPENDENCY_TRIAGE_TOKEN` (human-owned, with Issues
write, Pull requests write, Actions read and Contents read) so that new issues
also start agent triage in `agent-review.yml`. Maintainers own escalation if
that agent is unavailable. No competing updater or shared setting is
introduced. Renovate remains the preferred updater, and the agent may produce a bounded
remediation PR only from resolver output it has verified.

## Caller contract

PR callers use delta mode with exact base/head SHAs; merge-queue callers use queue
mode with the queue base/head, without changed-path shortcuts. Release callers
use release mode. The reusable workflow executes the script and ledger from
trusted default-branch checkout; callers must also use a trusted workflow
definition. Ensure inspected commits are available in the object database.
The workflow no longer builds documentation: retain that gate in the docs lane.
