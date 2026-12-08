# Stability and upgrade policy

This page says what Phlo keeps stable between releases, how a name is retired, and which releases you can upgrade from in one step. It applies to the Python API, the `phlo` CLI, `phlo.yaml`, the HTTP API and the plugin API. The decisions are in [ADR 0053](../architecture/decisions/0053-what-1-0-promises.md) (what 1.0 covers) and [ADR 0100](../architecture/decisions/0100-stability-deprecation-and-upgrade-paths.md) (how it is enforced).

## What is covered

| Surface | Covered | Not covered |
| --- | --- | --- |
| Python API | Names in `phlo.__all__`, the stage decorators and their arguments, documented behaviour and raised exception types | Underscore-prefixed modules and names, modules the [Python API reference](python-api.md) does not list |
| CLI | Command paths, options, arguments, defaults, exit status, and the `--json` envelope | Human-readable text, log lines and error wording |
| `phlo.yaml` | The `phlo.yaml` models and their `format_version` | Generated files under `.phlo/` |
| HTTP API | Every `/api/v1` method and path, request and response schemas, status codes, the error envelope, and `/health` | The deprecated unversioned families listed in the [HTTP API reference](http-api.md#unversioned-route-replacements) |
| Plugin API | Plugin base classes, entry-point groups, capability specifications, the hook envelope and `service.yaml`, versioned as the plugin API | Provider-native shapes Phlo passes through |

Only packages in the `blessed_core` profile of the [support matrix](support-matrix.md) are covered. `preview` and `development_only` packages may change in any release.

`docs/reference/generated/compatibility-surface.json` records the covered CLI, HTTP, Python, entry-point, hook, schema and plugin API surface, and the reference check regenerates it on every pull request.

## Versions

Phlo uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

- **Before 1.0** (`0.x`), each minor release is a release line. A minor release may remove or change a covered name, but only after it was deprecated in an earlier release, unless the maintainer records an exception in the register (below).
- **From 1.0**, a patch release only fixes defects. A minor release may add to a covered surface and may deprecate a name. Only a major release removes or incompatibly changes a covered name, and only one that a minor release deprecated first. There are no exceptions.

Every package in a release shares one version from 1.0.

## How a name is retired

1. **Deprecate it** in one release. The deprecation names the release that removes it and its replacement, everywhere it shows:
   - Python: `phlo.deprecation.deprecated`, `warn_deprecated` or `deprecated_attributes` raise a `DeprecationWarning` such as `phlo.old is deprecated and will be removed in 0.21.0. Use phlo.new instead.`
   - CLI: `phlo.deprecation.deprecated_option_callback` prints the same sentence to standard error, because Python hides `DeprecationWarning` from command line users.
   - HTTP: OpenAPI marks the route `deprecated`, and every response carries `Deprecation` ([RFC 9745](https://www.rfc-editor.org/rfc/rfc9745)), a `Link` to the successor with `rel="successor-version"`, and `Phlo-Removed-In`.
   - Every use is counted as the `phlo.legacy.<name>.uses` metric, so a removal can cite usage.
2. **Record it** in `registry/compatibility/register.json`: the surface, the subject, the release it was deprecated in, the release that removes it, the replacement and the decision. A test checks that every deprecation call in the code has a matching entry.
3. **Remove it** in the named release, and change its entry to `removed`.

`scripts/check_compatibility_surface.py` runs with the reference check in `make check` and CI. It compares the current surface with the surface of the last release tag and fails when:

- a covered command, option, route, public name, entry point, hook event type, schema version or plugin API major version was removed or changed incompatibly with no `removed` or `changed` entry;
- a removal was not deprecated in an earlier release, unless it is a recorded pre-1.0 exception;
- from 1.0, a removal or change is not in a major release;
- a deprecation's removal release has arrived and the name is still there, so a removal cannot be skipped silently. Between releases the check treats the tree as the next minor release, so an overdue removal fails ordinary pull requests and the merge queue, not only the release pull request.

Additions never need an entry.

## Plugin API

The plugin API has its own version, `phlo.plugins.base.PLUGIN_API_VERSION` (currently `1.0`). Its major number changes only when a plugin contract changes incompatibly; its minor number changes when one grows.

Every plugin states the plugin API versions it works with:

```python
PluginMetadata(name="mydb", version="0.1.0", plugin_api=">=1.0,<2")
```

Discovery refuses an installed plugin that declares no range, an unreadable range, or one that does not include the running version, and says which plugin and which versions. `phlo plugin create` writes the range for you. See [Plugin API](plugin-api.md#plugin-api-version).

## Deprecated now

| Surface | Name | Replacement | Removed in |
| --- | --- | --- | --- |
| HTTP | `/api/authoring`, `/api/backends`, `/api/config`, `/api/continuity`, `/api/contracts`, `/api/loki`, `/api/maintenance`, `/api/observability`, `/api/plugins`, `/api/registry`, `/api/services` | The same capability under `/api/v1` ([replacements](http-api.md#unversioned-route-replacements)) | `0.21.0` |
| CLI | `phlo dbt publishing scaffold --iceberg-schema` | `--physical-schema` | `0.21.0` |

The register holds the full list, including removals and recorded exceptions.

## Which releases you can upgrade from

A release is tested upgrading in place from each of the **two release lines before it**: `0.20.x` from `0.19.x` and `0.18.x`. `phlo upgrade` goes straight to it from either. Patch releases share their line.

From an older release, step through: upgrade to a release at most two lines ahead, then plan again. `phlo upgrade plan` blocks a longer jump and names the release to go to first:

```bash
uv run phlo upgrade plan --to '0.19.*'
```

To go straight there anyway, pass `--allow-untested-path`. The plan then records that you accepted an untested path, and apply still backs up first and rolls back if anything fails.

Crossing a major version follows the same rule from the last two release lines of the previous major. The first release of a major records those lines in `phlo.upgrade.paths.PREVIOUS_MAJOR_FINAL_LINES`; a major without that record blocks.

Every release candidate proves both paths on the built artifacts. The release golden path's `lakehouse-upgrade` part creates a lakehouse with the previous release and `lakehouse-upgrade-skip` creates one with the release before that. Each upgrades it to the candidate with `phlo upgrade plan` and `apply`, writes to it, rolls it back and checks the previous packages, images and rows. See [Upgrade Phlo](../guides/upgrade-phlo.md).
