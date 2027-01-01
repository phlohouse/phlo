# Dependency assessment and remediation

The security pipeline reads every tracked `uv.lock`, `package-lock.json` and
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

## Ownership and remediation

Repository maintainers own unaccepted risks. Critical or exploited findings go
to the security contact in .github/SECURITY.md at once.

Renovate is the preferred updater. It reads OSV (`osvVulnerabilityAlerts` in
`.github/renovate.json`) and opens a pull request, outside its weekly schedule, once a
fixed version exists. It checks every package in a `uv.lock`, but only direct
npm dependencies; the weekly lock file maintenance pull request picks up the
other npm packages. Nothing reports an advisory that has no fix. Run
`scripts/dependency_delta.py` in queue mode to list those.

The weekly `phlo-maintenance` run assesses current main in queue mode before
routine work and looks for fixes that no open pull request covers. It runs
resolvers for every affected consumer and focused checks, verifies candidate
locks against the advisory, checks for new vulnerable versions, and opens at
most one draft pull request. Findings that have a fix but need a compatibility
decision become one issue. It cannot approve risks, change pipelines or change
live settings. Protected CI verifies every update.

## Caller contract

PR and merge-queue callers use delta mode with exact base/head SHAs. Dependency
Refresh, a manual run, uses queue mode. Release callers
use release mode. The reusable pipeline executes the script and ledger from
trusted default-branch checkout; callers must also use a trusted pipeline
definition. Ensure inspected commits are available in the object database.
