# ADR 0100: Stability, deprecation and upgrade paths are checked, not promised

## Status

Accepted (2026-12-08).

Amended (2026-12-24): the unversioned routes in decision 4 were removed in `0.20.0` and not in `0.21.0`. Before 1.0 there are no users besides the maintainer, so a covered name may be removed without a deprecation first. The register records each of those with `without_deprecation` and the decision.

- Decision owner: iamgp (maintainer decision of 2026-12-08 to close the v1 stability gaps, recorded here as the ADR 0053 decision 6 exception for the new `/api/v1` resources)
- Builds on ADR 0053 (what 1.0 promises), ADR 0065 (deprecations name a removal release) and ADR 0070 (in-place upgrade).

## Context

ADR 0053 defines the 1.0 compatibility surface and the deprecation rule, and `generated/compatibility-surface.json` records the surface. Nothing compared that inventory with what the last release shipped: regenerating it after a removal kept the reference check green. Since 0.19.0, `phlo dbt publishing scaffold --iceberg-schema` had been renamed with no deprecation, and `phlo operations backup|restore|upgrade` had been retired without a register of that decision.

Three other gaps stood between the policy and the code. The plugin contract had no version, so a plugin built for one phlo release loaded into any other and failed late, if at all. Eleven route families (39 routes, such as `/api/config`, `/api/plugins` and `/api/loki`) sat unversioned beside `/api/v1`, outside the promise and with no plan for them. And only an upgrade from the previous release was rehearsed, while nothing said whether a user who skipped a release could upgrade.

## Decision

1. **One register of changes.** `registry/compatibility/register.json` records every deprecation, removal and recorded break of a covered surface: surface, subject, the release that deprecated it, the release that removes or changed it, the replacement and the decision. `scripts/check_compatibility_surface.py`, run by the reference check in `make check` and CI, compares the surface with the last release tag. A removal or incompatible change without an entry fails, as does a removal that was not deprecated in an earlier release (pre-1.0 entries may record an exception with `without_deprecation`; from 1.0 they may not), a removal outside a major release from 1.0, and a deprecation whose removal release has arrived while the name remains.
2. **One deprecation helper.** `phlo.deprecation` provides `deprecated`, `warn_deprecated`, `deprecated_attributes` and `deprecated_option_callback`. Each states the removal release and replacement in the same sentence and counts the use as `phlo.legacy.<name>.uses` (ADR 0065 decision 4). The CLI callback writes to standard error, because Python hides `DeprecationWarning` from command line users. A test checks that every call site has a matching register entry.
3. **The plugin API is versioned and checked at load.** `phlo.plugins.base.PLUGIN_API_VERSION` is `1.0`. `PluginMetadata.plugin_api` declares a version range, and discovery refuses an installed plugin whose range is missing, unreadable or excludes the running version (fail closed). The version is part of the compatibility surface, so a major bump needs a register entry. Every first-party plugin declares `>=1.0,<2`.
4. **Every capability lives under `/api/v1`.** The eleven unversioned families are also served under `/api/v1` with v1 operation names, so identity is always required and errors use the v1 envelope. `/api/loki` becomes `/api/v1/logs`, `/api/services` becomes `/api/v1/service-definitions` (because `/api/v1/services` is runtime status) and `/api/registry` becomes `/api/v1/plugin-registry`; the others keep their names. The unversioned paths are deprecated in OpenAPI, answer with the RFC 9745 `Deprecation` header, a `Link` to the successor and `Phlo-Removed-In`, and are removed in 0.21.0, one release after the deprecation ships. First-party callers (phlo-mcp, the profile harness and the Prometheus scrape of phlo-api) move to `/api/v1` now. This adds `/api/v1` resources during the ADR 0053 feature freeze, as decision 3 there already did for `/api/observatory`.
5. **A release upgrades from N-1 and N-2.** A release line is `MAJOR.MINOR`. `phlo upgrade plan` runs as the target release and blocks a jump of more than two release lines, naming the release to step through; `--allow-untested-path` accepts the jump and the plan records it (a user choice, not a forced refusal). Crossing a major counts from the last release lines of the previous major, which the first release of a major records in `phlo.upgrade.paths.PREVIOUS_MAJOR_FINAL_LINES`; without that record the plan blocks.
6. **What is promised is rehearsed.** The release golden path gains a `lakehouse-upgrade-skip` part beside `lakehouse-upgrade`: it creates a lakehouse with the release before the previous one, upgrades it to the candidate, writes to it and rolls it back. Release evidence requires `lakehouse_upgrade_skip_release`.

## Consequences

- A surface change now fails locally and in CI until it is deprecated or recorded, so reviewers judge an entry instead of searching a diff.
- The check needs the last release tag. A shallow clone without tags fails with a message to fetch them; CI's quality lane already fetches full history.
- A third-party plugin without `plugin_api` stops loading until it declares a range. There are no known third-party plugins; `phlo plugin create` writes the range.
- Clients of the unversioned routes see deprecation headers now and must move to `/api/v1` before 0.21.0. With sign-in on, the `/api/v1` paths require identity, as the unversioned ones already did under required authorisation.
- Release candidates take one more golden-path runner, about as long as the existing lakehouse upgrade part, in parallel with it.
- A project more than two release lines behind steps through an intermediate release, or accepts an untested path.

## Alternatives considered

- **Snapshot the surface in a committed file and diff against it.** Rejected: regenerating the file hides the change, which is the gap this closes. Comparing with the release tag needs no maintenance between releases.
- **Version plugins by their `phlo` dependency range only.** Rejected: the package resolver can install mismatched distributions together (local paths, `--no-deps`, editable checkouts), and a dependency range ties plugins to phlo's release cadence rather than to the contract they use.
- **Treat a plugin without `plugin_api` as compatible.** Rejected as a silent fallback; the project fails closed.
- **Keep the unversioned families outside the promise indefinitely.** Rejected: two route trees with different authorisation regimes for the same capabilities is the situation ADR 0053 decision 3 ended for `/api/observatory`.
- **Promise any older release upgrades to any newer one.** Rejected: untestable. Two release lines is what one extra golden-path part proves.
- **Promise only N-1.** Rejected: a user who misses one release would always need two upgrades, and N-2 costs one parallel CI part.
