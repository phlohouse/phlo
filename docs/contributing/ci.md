# CI contracts

phlo separates **safe to merge**, **source health**, **artifact readiness** and
**maintenance health**. A passing source check does not mean a release will pass.

## Merge safety

`pr / required` remains the single required merge result. Pull requests select
lanes from the changed packages and their reverse dependencies. Unknown inputs
select full validation; only explicitly inert documentation omits executable
lanes. Every merge group runs every lane on its prospective merge SHA, or
reuses a PR run that already passed every lane on the identical tree (below).

When main has not moved since a PR's run, the merge queue entry is the same
bytes the PR already tested. The queue then reuses that run instead of
repeating it, and runs only the dependency-risk and container lanes against the
queue base. Reuse needs all of these, or the entry gets the full run: a
same-repository PR; the PR's latest validation run is completed, green and under
24 hours old; it ran every configured job; it recorded the tree it tested and
that tree equals the queue commit's tree; and the PR head merged onto the queue
base produces that tree. Main then accepts that queue entry the same way: it
re-proves the named PR run (fresh, complete, green, same tree) and the queue
run's dependency assessment, so the suite runs once per change. Past 24 hours, or if anything differs, main runs full validation itself.

The workspace has every package installed, so a test there cannot notice that a
package forgot to declare something it imports.
`tests/plugins/test_package_dependency_declarations.py` checks that instead, on
every PR: each import must come with the package's own requirements or extras,
unless the code handles its absence. Nightly also runs each package's tests on
their own, to find a test that only passes after another package's tests ran.

Required lanes cover Python quality and behaviour,
PostgreSQL concurrency, quickstart and recovery, Observatory, documentation,
dependency risk and container policy. Installed provider artifacts and workspace
line/branch coverage floors run post-merge in `optional-checks.yml` and nightly.
A selected lane that is skipped, cancelled or failed cannot satisfy the
aggregate.

PRs run each test once, on the Python 3.12 runtime baseline. Python 3.13 and 3.14,
Windows compose portability and the Trivy scan of built images run in the
scheduled Nightly and Release Rehearsal instead, and mutation tests run weekly
as a report. A new upstream CVE is not a defect in a PR, and none of these lanes
caught a PR-specific regression that the remaining lanes missed.

### Runner limit

GitHub runs at most 20 jobs at once for the whole `phlohouse` organisation on
its Free plan. To keep several PRs and the merge queue running concurrently
without runner starvation:

- Every job waits for a runner of its own, so each link in a chain of jobs adds
  one queue wait. `pr / required` waits for at most three in a row, and a test
  holds it there. The test lanes wait for `pr / changed lanes`, so that job only
  selects them; commit identity and introduced dependency risk run beside it in
  `pr / commits and dependencies`. Workflow checks share `quality / source and file contracts`.
- Pull requests run unit tests for only the affected packages and their reverse
  dependents without `--cov-branch` overhead; the merge queue runs the full
  non-integration unit suite across four shards and the two parallel integration
  jobs.
- Workspace branch-coverage floors (`coverage.yml`), installed-provider Docker
  builds (`provider-artifacts.yml`), and the slow live-stack lanes run on `main`
  after a merge via `optional-checks.yml` (and nightly), not on the pull request.
  See [checks after a merge](#checks-after-a-merge).

Image build caches are written on `main` only: by Nightly, and by image
publishing and release builds that run there. GitHub lets a branch
read the cache of `main` but not of another branch, and it deletes the oldest
caches when storage is full. A PR that wrote its own spent longer uploading it
than building, and pushed out the one that every PR can use.

Compiled Python packages follow the same rule: the `python-workspace` action saves
them on `main`, so test workers don't each compile hundreds of packages again.
Python checks them against the installed source by hash, so an old cache is safe.

### Checks after a merge

Merge when `pr / required` passes; turn on auto-merge when you open the pull request.
**Optional checks** (`optional-checks.yml`) then runs the slow lanes on `main`:

- One run goes at a time, and only the newest merge waits for it. Each lane covers
  everything merged since it last passed, so nothing is skipped. A lane that failed
  runs again after the next merge until it passes; the lanes that passed beside it
  run again only when something they check has changed.
- It runs only the lanes those changes can break. `LANE_PATHS` in
  `scripts/select_optional_lanes.py` lists them. **Live packages** runs the
  packages whose code or live test changed, four at a time, or all of them when the shared
  harness changes. **Release build** is the
  [release rehearsal](#release-rehearsal) on amd64, without its signing. After a merge
  it runs only when a Dockerfile, a service file or the image build changed; the
  nightly rehearsal finds what other changes break in it.
- The two longest checks don't run after a merge. **Weekly** (`weekly.yml`) runs them
  in full, and a release runs them before it publishes. **Course** does the course on
  phlohouse.com from an empty folder, as a reader does (`scripts/run_course.py`).
  **WAP matrix** publishes data in every way a lakehouse does, on Dagster, Airflow and
  DBOS. Unit tests cover the same code on every pull request.
- It starts when no pull request or merge queue entry is running its required
  checks, or after an hour, and never while a release is publishing. The lanes run
  in five rounds of up to three lanes, so the next pull request finds free runners.
- A red run opens the issue `ci: main is broken`, or comments on it, with the failed
  jobs and the merges since the last green run. Fix it or revert the merge at once.
  The next green run closes the issue.
  When a job fails that did not fail the time before, the
  [maintenance agent](agent-automation.md) also gets its log, and may open a draft
  pull request with a fix. Review that like any other: it is a proposal.

To run every lane that a risky change can break before it merges, the weekly ones and
the whole release build included, add the label `slow-checks` to
its pull request and wait for them before you turn on auto-merge. They start once
`pr / required` has passed; if it fails, they don't, because the fix brings a new
run. ReleaseX's pull request always runs them. To run one lane in full for a branch,
start its workflow by hand. Nightly runs all the other lanes in full.

The ReleaseX PR is updated once a day instead of after every merge, and the
agent reviews a PR when it opens instead of on every push. When several PRs are
open at once, land related ones together on one branch.

### Check buckets and stages

Checks share setup within four buckets. Named steps retain individual failure
logs; a failed step still fails its job. The buckets are not four literal jobs:
native Windows checks, service provisioning and slower test shards need separate
environments.

| Bucket | Execution layout |
| --- | --- |
| Quality and contracts | File hooks, workflow hardening and Python lint, ast-grep, format, types and reference checks share one job. It also checks Markdown links, diagrams, decision records and release notes on every pull request. [phlohouse/website](https://github.com/phlohouse/website) builds phlohouse.com/docs from `docs/` on `main`. |
| Behaviour | Pull requests run affected packages' non-integration tests across four shards (`scripts/ci_shard.py`) without coverage overhead; the merge queue runs the full non-integration suite across four shards. Post-merge (`coverage.yml`) and Nightly enforce workspace line/branch coverage floors across four module-preserving shards plus PostgreSQL coverage. Nightly also runs each package's tests alone. Observatory runs in its own Node job using pinned agent-browser with the runner's preinstalled Google Chrome. |
| Integration and portability | Storage/query contracts and API/operations run in two parallel Linux jobs. Pull requests whose diff does not touch `packages/phlo-minio/` or `.github/actions/build-minio-image/` pull the pinned `phlo-minio` image; MinIO changes and merge-queue runs build MinIO from checked-in sources. Windows launcher and shared-layout checks run nightly in one native Windows job. |
| Artifact and dependency safety | Installed-provider wheel and Docker verification (`provider-artifacts.yml`) runs post-merge and nightly. Container waiver, Dockerfile lint and generated Compose checks share one job. Dependency risk and commit identity run in `pr / commits and dependencies`. |

| Stage | Scope |
| --- | --- |
| Pull request | Affected checks and reverse dependencies, introduced dependency risk, conservative full coverage for unknown changes. |
| Merge queue | Full unit tests, quality, containers, integration, and frontend on the exact prospective merge SHA (batched up to 5 PRs), unless a complete broad green PR run tested the identical tree; then only dependency risk and container policy run. |
| Main and beta | Authenticate and reuse full queue evidence. Run the full fallback only when evidence cannot be reused. |
| After a merge | Workspace line/branch coverage floors (`coverage.yml`), installed-provider Docker verification (`provider-artifacts.yml`), the slow live-stack lanes, and the release build that the merged changes can break. A red run opens an issue. |
| Scheduled maintenance | Nightly: full integration, the source golden path, Python 3.13 and 3.14, Windows portability and the release rehearsal with image scans. Weekly: the course, the WAP matrix and the mutation report. Red scheduled runs open a tracking issue. |
| Release Rehearsal | On the ReleaseX PR and nightly: build the distributions and images once and run the artifact golden path against them. Publishes nothing. |
| Release | On the ReleaseX merge commit: the release-mode dependency assessment, the same build and smoke, then publish the tested bytes. |

`pr / required` records queue evidence after every selected lane finishes. The
post-merge and nightly line and branch coverage gate (`coverage.yml`) runs the
complete workspace in four module-preserving shards, alongside a required
PostgreSQL coverage job. A final
job verifies every producer and combines their data before enforcing the existing
per-source floors. A source tree without a committed floor must meet the
default floor in `scripts/coverage_report.py` (70% line, 50% branch). The
reporting job installs only the locked `coverage-report`
dependency group. Their commands retain that group when running, so report
generation does not trigger a full workspace installation. See
[test and contract gates](testing-gates.md) for the source scope and local
commands. Nightly Windows portability builds its own wheels.

Python dependency caches use separate keys for each environment purpose. Full
workspace jobs share a cache; wheel preparation and provider installation use
their own keys. Reporting and dependency-risk jobs do not restore or save Python dependency caches. This prevents a small, early job
from reserving the cache key needed to retain the full workspace's built
dependency wheels.

Installed-provider verification renders the complete service inventory in one
installed-CLI invocation. Its report records the generated files for that batch
and the final Compose configuration for each service. Two Docker shards divide
the image build families into consecutive groups, keeping services with identical
image and build settings together. A second service using the same image can
reuse its runner's build cache. This limits concurrent provider runners while
retaining a build result and applicable health check for every buildable service.
Each runner builds its image families, and the images its health checks depend
on, side by side. MinIO compiles for longer than all other images together, so
each runner first builds the checkout's MinIO with the shared cache. The
verification accepts that image only when the installed package wrote
byte-identical build files; otherwise it builds MinIO from the installed ones.
Local image scans use the resulting image IDs. Uploaded build evidence retains
complete standard output, standard error and elapsed time for each service.

These runners store built images uncompressed, with Docker's `overlay2` store
(`builds-images` in `.github/actions/docker-mirror`). Docker's default store
compresses and unpacks every image, which took longer than building it.

The Python and integration jobs run on GitHub's ARM runners, which are free for public
repositories and faster than the x64 ones. The coverage lanes run the same unit tests on
x64 after a merge and in Nightly. The JavaScript job stays on x64, because only those
runners come with Chrome.

Integration runs in two parallel jobs (`contracts` for storage and API query
contracts; `operations` for API contracts, PostgreSQL concurrency, quickstart
smoke, and the recovery drill). Pull requests whose diff does not touch
`packages/phlo-minio/` or `.github/actions/build-minio-image/` pull the pinned
published MinIO image; MinIO changes and merge-queue runs build MinIO from
checked-in sources via `.github/actions/build-minio-image`, importing the
default-branch publisher's MinIO cache and the integration cache. Scheduled and
manual Nightly runs on `phlohouse/phlo`'s `main` branch refresh the integration
cache through the same build-only action.

Integration provisions disposable PostgreSQL, MinIO and Nessie. Named contract
suites reject missing tests, skips and expected failures through
`scripts/ci_required.py`; PostgreSQL guards require exactly three passes without
skips. Local tests can still skip unavailable services without this opt-in
plugin. Reproduce the storage/catalog suites with
`uv run --locked python scripts/run_integration.py`;
Docker is required and provisioned containers are removed afterwards.
See [parallel integration contracts](testing-gates.md#parallel-integration-contracts)
for individual group commands and timing diagnostics.

The nightly package groups use the same workspace environment and do not measure
coverage. The API group uses four work-stealing workers because it contains a
single large package. The workspace shards also include
quickstart; its integration-lane execution retains the smoke-test artifacts.
Each measured source tree has independent line and branch coverage floors, or the
default floor until one is committed.

The weekly mutation run uses `scripts/check_mutation.py`, because `mutmut run` exits zero
even with surviving mutants. Missing results, uncovered mutations, timeouts,
skips and unreviewed survivors fail. `security/mutation-exceptions.json` names
specific equivalent or diagnostic-only changes, with rationale and exact diff
hashes; changing a mutant invalidates its exception. Diagnostic-only is not the
same as semantically equivalent. Review each exception as part of this policy.

The same run asks a wider question with `scripts/mutation_sample.py`: of bugs planted at
random anywhere in phlo, what share do the unit tests notice? It plants 360 one-line bugs,
one at a time, runs up to 90 seconds of the tests that reach the changed line, and counts a
bug on a line that no test reaches as missed. The run's summary shows the score for each
package and lists every missed bug, and the run fails below the floor in `mutation.yml`.
A missed bug is either a missing test or a change that makes no difference; raise the floor
when the score has risen. To look at one package:

```bash
make mutation-map
uv run python scripts/mutation_sample.py plant --area phlo-dlt --count 50 \
  --coverage test-results/mutation/coverage.data --junit test-results/mutation/results.xml
uv run python scripts/mutation_sample.py report mutation-sample.json
```

## Source-health evidence

Successful full queue runs emit `phlo.merge-validation/v1`: exact SHA, repository,
workflow, run attempt, policy digest, expanded matrix results, job timings and a
checksum-bound complete dependency assessment. Main/beta pushes authenticate
the producer, artifact checksum, exact attempt and live job results. Selected PR
evidence, incomplete matrices, changed policies and assessments older than
24 hours are rejected. Missing evidence always runs full validation.

Main automatically reuses authenticated full queue evidence for the identical
commit. No rollout variable or maintainer action is required. The full fallback
still runs when evidence is missing, invalid or expired, including direct pushes
and merges that produce a different SHA.

## Queue throughput

Commit identity, dependency risk and, in the merge queue, lane selection use
`fetch-depth: 0` with `filter: blob:none` to retain commit ancestry without
downloading historical file blobs. For pull requests, lane selection fetches the exact
event base and head commits before comparing their trees; it does not assume the
event base is the test merge's first parent. Queue and full-fallback runs select
the complete contract without fetching comparison commits. Unit tests and coverage
use shallow checkouts; their Git-history tests create isolated repositories.
Quality checks retain the history needed for the pinned header baseline and
release versions using `filter: blob:none`. Container selection still uses full
history for its PR merge-base comparison.

The checked-in [ruleset](../../security/release-candidate-ruleset.json) sets build
concurrency to two and batches up to five pull requests per merge-queue run
(`max_entries_to_merge: 5`, `min_entries_to_merge: 1`,
`min_entries_to_merge_wait_minutes: 1`). Batching lets multiple ready PRs share
a single queue validation run instead of invalidating tree-reuse one PR at a time.
Watch runner waiting times before increasing concurrency further: additional builds
still need available runners.

Merging this file does not update GitHub's live ruleset. After the workflow change
lands, a repository administrator must update **PR validation and merge queue** in
GitHub Settings → Rules → Rulesets to set **Build concurrency** to **2**,
**Maximum pull requests to merge** to **5**, and **Wait time** to **1 minute**.
Apply only those settings; importing the complete example can also change review
requirements.
GitHub's [merge queue documentation](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)
explains how build concurrency differs from merge limits.

## Dependencies and upstream ownership

All tracked Python and npm consumer locks, including examples, use one
revision-bound OSV inventory. Both PRs and merge groups block newly introduced
risk in delta mode (`mode='delta'`). Nothing scans existing findings on a
timer: Renovate opens a pull request for them once a fix exists. Releases
read only the shipped lockfiles and block fixable critical, high or unrated
findings without an active waiver. Scanner failure is unavailable evidence, not
a clean scan.
See the [dependency policy](../../security/dependency-policy.md).

Renovate reads OSV itself (`osvVulnerabilityAlerts` in `.github/renovate.json`) and opens
a pull request, outside its weekly schedule, when a dependency has a fixed
version. For npm this covers direct dependencies only; the weekly lock file
maintenance pull request picks up the others. An advisory without a fix opens
nothing. The weekly agent maintenance run
([agent automation](agent-automation.md)) assesses current main before routine
work. It resolves and verifies the fixes that no open pull request covers, and
opens one draft pull request. Neither phlo agent nor Renovate owns the scanner
verdict or approves its own risk exception. The agent workflows run only once
`OPENCODE_CLIENT_ID` is set as a repository variable or secret.

## Artifact readiness and publication

### Release rehearsal

**Release Rehearsal** runs the release build and smoke (`release-build.yml`)
without publishing anything. It builds the distributions and images exactly as
the release does, pins them in a BOM under `rehearsal-<sha>` image tags, and
runs the artifact golden path against those bytes. The upgrade baseline is the
latest published release. It runs on the ReleaseX PR and nightly on main.
Optional checks runs the same build after a merge that changes an image: Dockerfiles,
the `service.yaml` files of the default services, Airflow and DBOS, and the workflows
that build images. With the label `slow-checks`, a pull request also runs it for release
workflows and scripts, `relx.toml`, the support manifest, upgrades and the local
actions that those workflows use.

A rehearsal BOM records `"rehearsal": true`, and publishing refuses it. The
amd64 golden path must pass. On the PR and after a merge it runs on amd64 only;
the nightly rehearsal and Release also run arm64, which reports without
blocking. Images are still built for both architectures on every rehearsal.
Those runs also shorten the retained-volume upgrade part to the checks only
an upgrade can fail (the transition, the retained rows, the restarted stack,
readiness and the preview the upgrade brings); the fresh part of the same run
proves the rest of the Observatory journey. Nightly and Release rerun the whole
journey on the upgraded stack, and the golden path refuses the shortened
upgrade for a BOM that is not a rehearsal. It is not part of
`pr / required`, but a red rehearsal on the ReleaseX PR means the release will
fail.

Nightly also compares the median time of each pull request job with its limit in
`.github/job-time-limits.json` (`scripts/check_job_times.py`). Runners differ too much
for a single run to count. Lower a limit when its job has become faster.

Scheduled Nightly, Weekly, Release Rehearsal and mutation test failures also open, or
comment on, one issue per workflow (`ci: nightly is failing`,
`ci: nightly release rehearsal is failing`,
`ci: weekly mutation tests are failing`,
`ci: weekly course and WAP checks are failing`), assigned to the maintainer. The
next green scheduled run, or a green manual run on `main`, closes the issue
with a link to that run; nobody closes it by hand.

No workflow uses a macOS runner, because GitHub often has none free. To check a
change on a Mac, run the tests on one.

### Release

**Release** (`release-promotion.yml`) runs on every main push and continues
only for the exact merge commit of the in-repository ReleaseX PR. It calls the
same `release-build.yml` as the rehearsal, then publishes the tested bytes:
tag, PyPI, signed image tags and the GitHub release. Each step skips what is
already public with the tested digest and fails closed on a difference, so
"Re-run failed jobs" resumes a partial release. See
[Publish a release](releasing.md) and
[ADR 0068](../architecture/decisions/0068-release-publishing.md).

Development images use a separate `-development:<SHA>` namespace. Only
`release-build.yml` builds and uploads them, for a release or a rehearsal.
Ordinary non-release pushes cannot invoke the image publisher. PR, queue and main checks
reuse installed-provider image builds for local scans by image ID, with no
registry writes or duplicate builds.

Pull requests enforce container vulnerability policy only for images whose
build inputs change. Image-package sources and metadata select that image.
Core sources, provider wheel inputs, and the root Python dependency files also
select API and Dagster because those images consume the workspace wheelhouse.
Unrelated changes do not select the independently compiled MinIO image or the
Observatory Node image. Tests, documentation, and scan-policy files alone do not
select image scans. Missing Git revisions or failed selection fail the PR scan.
The selected image must pass the complete current policy, not a CVE delta.
Merge queues, main-branch fallback validation, and manual CI still scan every
built first-party image. Main can reuse authenticated full merge-queue evidence.
The nightly release rehearsal scans freshly built images. Publication continues
to enforce policy against every immutable architecture digest.

MinIO is an independently published provider dependency. **Publish MinIO Image**
is a separate manual dispatch on `main`, with its own image version and no PyPI
publication or release golden path. Both publishers reuse
`build-service-images.yml` for native builds, immutable-digest scans and manifest
assembly. The MinIO publisher also tests health and an object roundtrip on each
architecture, and refuses to overwrite a published tag. The release build
records the existing MinIO digest in its BOM without rebuilding or retagging the
image. ReleaseX does not bump MinIO image tags. The weekly MinIO
Image Rescan checks the latest published MinIO image and its signature.
See [MinIO image publication](../../packages/phlo-minio/README.md#publish-an-image-only-fix).

**Publish MinIO Plugin** independently publishes `phlo-minio` from protected
`main`. It validates package metadata and focused contracts, builds one
distribution, and installs the wheel against published dependencies before
an isolated job publishes the same bytes to PyPI.
It also requires real Docker migration tests. This bounded publisher uses the
existing `release` environment and `PYPI_API_TOKEN`, without a core release or
mandatory reviewer protection. It does not publish images or lakehouse examples.
See [package publication](../../packages/phlo-minio/README.md#publish-the-minio-package-independently).

## Measurement

Target a selected-PR median of 5 minutes or less (p95 8) and a full-queue median
of 8 minutes or less (p95 12). These are goals, not measured results. Optimise
setup and proven duplication, not behavioural contracts. Do not retry a
correctness failure until it passes, and do not quarantine a required contract.
