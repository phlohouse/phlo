# Releasing

[ADR 0068](../architecture/decisions/0068-release-publishing.md) defines the
release contract. In short: the release build and smoke run continuously, and a
release publishes exactly the bytes its own smoke tested.

## Release

**Merge the ReleaseX release PR. Nothing else is required.**

**Release PR** (`release.yml`) updates that PR once a day at 01:00 UTC. To
include what has merged since, run the workflow by hand on `main` first and wait
for the PR's checks.

Between two updates, merges to `main` can put the PR in conflict. The next
update clears that. If an update itself fails, it opens the issue "ci: the
release pull request cannot be updated".

Before merging, check that the PR's **Release Rehearsal** is green. It runs the
same build and artifact golden path as the release, on the release PR itself,
then signs and verifies every distribution (PEP 740) and image (keyless cosign)
with the release's commands, under the `release-rehearsal.yml` identity.
Nothing is uploaded or tagged, and release verification never accepts that
identity.

To see exactly what a release would publish, without publishing, download the
rehearsal's `release-set-<sha>` artifact and run
`python3 scripts/release_publish.py publish --candidate <dir> --dry-run`. It
reads the tag, PyPI, the registry and GitHub releases, prints every command a
release would run, and names any project that is new to PyPI and so needs a
pending publisher first (see below).

Merging the PR from `relx/release/monorepo/main-release-set` into `main` starts
**Release** (`release-promotion.yml`). It runs on every push to `main` and
continues only for the exact merge commit of that PR. Then it:

1. runs the release-mode dependency assessment (`security.yml`), and in
   parallel builds the sdists, wheels and images once (`release-build.yml`),
   staging any package whose version is already on PyPI from PyPI's bytes. Beside them
   it runs the course and the WAP matrix, which otherwise run weekly, on the commit of
   `main` that the release was made from;
2. pins them into `bom.json` and runs the artifact golden path against them on
   amd64 (blocking) and arm64 (reported, never blocking). Its three parts (the
   core journey, the fresh Observatory install and the retained-volume upgrade)
   run on separate runners, and one job merges and validates their evidence;
3. creates the `v<version>` tag on the release commit;
4. uploads the projects that have their own environment to PyPI;
5. attests build provenance for all the distributions, and uploads the rest of
   them to PyPI through trusted publishing;
6. tags each tested image digest with the version, then signs and verifies it
   with keyless cosign. An image whose package has a version of its own, such as
   `phlo-dbos`, gets that version too, because the package's service files name it;
7. publishes the GitHub release with the changelog section, `bom.json` and the
   distributions. If the section is too long for GitHub, the release holds its
   first part and a link to the rest;
8. opens or updates the "ci: release arm64 smoke is failing" issue if arm64 was
   red, and closes it once a release's arm64 smoke is green again;
9. builds the downloadable phlo program out of the packages that are now on PyPI,
   for Linux and Macs, and publishes it as the GitHub release `program-<version>`
   (`standalone.yml`).

The website takes the program from there: `https://phlohouse.com/install` and
`/download/latest/` have the new version after its next deploy. That runs daily, or
sooner when someone runs **Deploy to GitHub Pages** in phlohouse/website.

A typical release takes about an hour. Ordinary merges and tag pushes publish
nothing.

## After a release, point the docs at it

The install commands in `README.md`, `docs/` and the website take phlo from
GitHub while the docs describe more than the last release has. Once a release
has caught up with them, take ` @ git+https://github.com/phlohouse/phlo` out of
those commands and update "Use the last release" in
`docs/getting-started/install.md`.

## Resume a failed release

Every publish step first reads what is already public. A file or tag that
exists with the tested digest is skipped. One that exists with different bytes
stops the release before anything else is uploaded. Only the image tag of a
package whose own version didn't change stays at the image of the earlier release,
if that release signed it.

- **The smoke or an infrastructure step failed.** Fix the cause in a normal PR.
  The next ReleaseX PR carries the fix. Nothing was published.
- **Publishing failed partway** (a PyPI outage, a registry error). Use
  **Re-run failed jobs** on the same run. It reuses the built artifacts and
  completes the release forward.
- **The release workflow itself needs a fix.** Merge the fix, then dispatch
  **Release** on `main` with the release commit SHA. That run rebuilds, so it
  can only complete a release whose public files match the rebuild. If it stops
  on a mismatch, decide by hand: yank and release a patch version, or delete
  the unpublished tag and rerun.

- **Only the program failed.** The release itself is complete. Use **Re-run failed
  jobs**. If the program needs a fix, merge it and dispatch **Standalone phlo** on `main`
  with the released version and "publish". A program that is already published
  never changes: its next version has the fix.

Never delete a PyPI file and upload different bytes under the same version.
PyPI forbids it, and the workflow refuses it.

## Qualification scope

`bom.json` embeds the exact support-manifest text. It selects what the smoke
must demonstrate:

- `alpha` or `beta` maturity with `production_ready: false` runs artifact
  qualification. Security denial, ingestion, queries, transformations, WAP,
  maintenance, backup verification and restore are required. Production
  preflight and supported upgrade and recovery are skipped and never reported
  as passed.
- Every other release, including `1.0.0`, must also pass production preflight
  and a real supported upgrade and recovery path.

Setting `production_ready: true` is a reviewed change on `main` that lands
before the release PR. Publishing never changes the support manifest.

## Version the blessed_core set in lockstep

Below `1.0.0`, ReleaseX versions each package from its own conventional
commits. While a package is at `0.x`, a breaking commit (`feat!:` or
a `BREAKING CHANGE:` footer) bumps its minor version, not its major one, so only
the readiness flip below takes phlo to `1.0.0`. To correct a commit already on `main` (a wrong
type or breaking marker), add a `[[commit_overrides]]` entry to `relx.toml`
with its SHA and the corrected message; remove it after the release ships.
ReleaseX also writes its plan to `.relx/release-manifest.json`, which
`.gitignore` keeps out of the release PR: phlo tags with
`scripts/release_publish.py`, not `relx release tag`, so nothing reads it. From `1.0.0`, every
`blessed_core` package shares one version
([ADR 0053](../architecture/decisions/0053-what-1-0-promises.md) decision 4).

ReleaseX has no shared-version group. Its `--next-version` option applies one
version to every selected package. The root package owns every path, and
`cascade_bumps` selects every package that depends on `phlo`, so each release PR
selects the whole workspace. Optional, preview, and development packages
therefore take the shared version too. The version number does not extend the
1.0 promise to them; the support manifest profiles define coverage.

On `main`, the release workflow passes the output of
`scripts/release_lockstep_version.py` to ReleaseX as `next-version`:

| Repository state | `next-version` |
| --- | --- |
| Root version below `1.0.0`, `production_ready: false` | Empty: independent versions |
| Root version below `1.0.0`, `production_ready: true` | `1.0.0` |
| Root version at or above `1.0.0` | The root package's planned version, the largest bump in the set |

The value is empty when no release is pending. ReleaseX rejects `next-version`
on prerelease channels, so `beta` release PRs keep independent versions. From
`1.0.0`, the validator rejects such a PR.

To release `1.0.0`:

1. Land the reviewed support-manifest change, together with its
   `make docs-reference-generate` output. Do not edit package versions.
2. The next **Release PR** run (daily, or started by hand) proposes `1.0.0` for every workspace package.
   Confirm that it does and that its Release Rehearsal passes.
3. Merge the release PR.

## PyPI trusted publishers

For every PyPI project in the release set, a GitHub trusted publisher is
registered with these exact values:

- Owner: `phlohouse`
- Repository: `phlo`
- Workflow filename: `release-promotion.yml`
- Environment: `pypi`

Every workspace package is in the release set and publishes with each release;
`validate_support_manifest.py` fails if one is missing. Publication does not
extend the support promise: each package's scope does that.

A project in `.github/pypi-own-environments.json` uses the environment
`pypi-<project>` instead, such as `pypi-phlo-dbos`. The release uploads each of
them from its own job, after the tag and before every other upload.

For a package that is new to PyPI:

1. Add it to `.github/pypi-own-environments.json`. The release refuses a new
   project that isn't there.
2. Before the release, register a
   [pending publisher](https://pypi.org/manage/account/publishing/) for it with
   the values above and the environment `pypi-<project>`. The first release then
   creates the project.

PyPI lets one person hold three pending publishers at a time, also inside a PyPI
organisation. A place frees up when the project's first upload goes through. So
when a release has more than three new packages, create their projects before the
release: upload an empty `0.0.0` of each from a small repository of its own, three
at a time. Then add the publisher above to each project, remove the small
repository's and yank `0.0.0`. The release looks only for its own versions, so the
yanked one doesn't trouble it. A pending publisher doesn't reserve the project's
name; an uploaded version does.

The separate environments are needed because PyPI keeps one pending publisher
per owner, repository, workflow and environment. A second one with the same
values is refused with "has already been registered for a different project
name". Keep the project in the file after its first release, since its publisher
stays bound to that environment.

List the release set with:

```bash
jq -r '.release_set.packages[].name' registry/support/v1.json | sort
```

Only the publish jobs grant `id-token: write`. The publish script refuses
long-lived token credentials. ReleaseX prepares version PRs but cannot publish.

## Verify a published release

A green CI run or a GitHub release page does not show that a release is complete. Check
each of these, and report them separately:

1. **The run.** Find the Release run for the tag's commit, and check that its amd64
   smoke and its publish job passed:

   ```bash
   gh run list --repo phlohouse/phlo --workflow release-promotion.yml --commit <sha>
   ```

2. **The evidence.** Check the run's `smoke-evidence-*` artifact against the release's
   `bom.json`. The run keeps it for 14 days, so an older release no longer has it:

   ```bash
   uv run --locked python scripts/validate_release_evidence.py --bundle <evidence.json> --candidate-bom bom.json
   ```

3. **The files.** Compare the file names and SHA-256 values on PyPI, and the digests of
   the images, with `bom.json`. Then check their signatures as below.
4. **The install.** Install the exact version in an empty environment outside the
   checkout and run `phlo --version`.

Take the expected packages from the release's own `bom.json`, not from your checkout.
"Published" does not mean ready for production: `bom.json` says which of the two the
release was [qualified](#qualification-scope) for. If you could not reach something,
report it as not verified rather than failed.

Images are signed with this exact certificate identity:

```text
https://github.com/phlohouse/phlo/.github/workflows/release-promotion.yml@refs/heads/main
```

The OIDC issuer is `https://token.actions.githubusercontent.com`. To check an
image and a distribution by hand:

```bash
cosign verify \
  --certificate-identity https://github.com/phlohouse/phlo/.github/workflows/release-promotion.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  ghcr.io/phlohouse/phlo-api:<version>
gh attestation verify phlo-<version>-py3-none-any.whl --repo phlohouse/phlo
uvx --from pypi-attestations==0.0.31 pypi-attestations verify pypi \
  --repository https://github.com/phlohouse/phlo pypi:phlo-<version>-py3-none-any.whl
```

PyPI files are uploaded with a PEP 740 attestation signed by the same workflow
identity. Publishing checks each attestation before upload and checks PyPI's
provenance for every uploaded file afterwards.

MinIO images are versioned independently in `publish-minio.yml` and signed
with that workflow's identity on `refs/heads/main`.

**MinIO Image Rescan** runs weekly. It rescans the latest published MinIO image
with fresh vulnerability data and verifies its signature. The other published
images change only with a release, which scans them while it builds them.
