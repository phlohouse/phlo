# Contributing to phlo

Thank you for contributing to phlo. Please discuss substantial changes in an
issue before opening a pull request.

## Set up a development checkout

Install Python 3.12, `uv`, and Node.js 24 or later. Clone the repository, then
run `make setup` from its root. This creates the Python environment and installs
the locked Observatory dependencies. Run `make check` for the local baseline. Use the [verification matrix](../docs/contributing/verification-matrix.md)
to select additional checks for the surfaces you changed.

For Python-only work, `make install` installs the locked Python environment.
For JavaScript work, `make setup-js` installs the Observatory dependencies. After bootstrap,
`make check-changed BASE=origin/main` selects native checks from committed,
staged, unstaged and untracked changes, including reverse package dependencies.
Preview its commands with `python3 scripts/check_changed.py --dry-run`.
Run `make check-quick BASE=origin/main` before each push: it runs the commit hooks, lints, checks types,
looks for unused Observatory files,
and runs the changed tests, the tests that name a changed module or script, and the
tests that scan the repository. It takes a few minutes instead of the full suite's
quarter of an hour, and finds most of what would fail in CI.
Use a focused `uv run --locked pytest <test-path>` during the edit loop;
selected checks are not a substitute for required CI or release acceptance.

The [CI contracts](../docs/contributing/ci.md),
[release procedure](../docs/contributing/releasing.md) and [release
publishing ADR](../docs/architecture/decisions/0068-release-publishing.md)
describe the release process.

The [change, ownership, and release policy](../docs/contributing/change-policy.md)
defines material changes, how the single maintainer approves work (including
approval given to agents outside the PR), and release compatibility. It adds
no mandatory approval gate.
Use the [PR template](PULL_REQUEST_TEMPLATE.md) to identify verification,
including a regression test or justification for fixes, and pending decisions.

## Contribution licence

By submitting a contribution, you confirm that you have the right to submit it
and agree to license it under AGPL-3.0-or-later.

For substantial external contributions, we may ask you to sign our Contributor
Licence Agreement so that phlo can also offer commercial licences.

## Comments and docstrings

phlo follows a concise, technically direct commenting style inspired by the
Redis source tree: comments explain why, contracts state guarantees, and
obvious code stays uncommented. The binding rules are below.

### Module headers

Add a top-of-file block when you create or change a `.py`, `.ts`, `.tsx`, `.js`,
`.sql`, or `.sh` file. For Python use a module docstring as the first
statement; for TypeScript use a `/** ... */` block; for SQL use `--` lines;
for shell use a `#` block directly after the shebang.

- One sentence of purpose, then only facts evident from the code: contracts,
  invariants, ownership, ordering or failure semantics. Never invent intent.
- Two to six lines for substantive modules; one honest line for thin ones.
- Vendored or generated files may opt out with `phlo: no-header` on line 1.

The `check-file-headers` pre-commit hook checks changed files for a header.
It does not check every tracked file.

### Function and class docstrings

Write a one-line imperative contract as the summary line. Add short body
lines only when they carry information the signature does not: non-obvious
argument semantics, return and error behaviour, ordering guarantees,
lifecycle rules, ownership transfer.

- Do not use `Args:`/`Returns:`/`Parameters:` sections that restate
  parameter names or types; these ceremonial blocks are not used in phlo.
- State raised errors inline as `Raises: SomeError when <condition>.`
- Executable doctest examples are welcome and run in CI via
  `tests/test_doc_examples.py`.
- Private helpers (`_`-prefixed) and self-evident one-liners may stay bare;
  never add a docstring that merely paraphrases the name.
- Test functions are exempt: the test name is the scenario description.


## Testing standards

Tests defend observable contracts: a test fails when user-facing behaviour
regresses, and passes for refactors that preserve it. The binding rules:

- **Behavioral oracles.** Assert outcomes through public APIs — returned
  data, written files (parsed), exit codes, emitted events, HTTP responses.
- **No static-artifact mirroring.** Never assert substrings inside checked-in
  Dockerfiles, pipeline YAML, Makefiles, or config templates. Parse them
  (`yaml.safe_load`, instruction lines) and assert structure, or execute the
  behaviour. Generated output must be parsed or imported, not grepped.
- **Every test can fail.** No `assert x or not x`, no `exit_code in [0, 1]`,
  no assertions guarded by `if` on the value under test, no assertion-free
  calls. Pin the expected outcome per case. `make lint-ast-grep` rejects
  the first two.
- **Mocks sit at real seams.** A fake stands in for an external system
  (HTTP, subprocess, database driver) while real code runs around it.
  Asserting on mock call arguments only restates implementation; prefer
  recording fakes whose outputs derive from their inputs.
- **Markers.** Default runs (`make test`) exclude `-m integration`. Mark a
  test integration only when it needs an external service, container, or
  network; never to park slow unit tests — fix them instead.
- **Isolation.** Use `tmp_path` (never `tempfile`), inject clocks instead of
  sleeping, restore patched globals (`sys.modules`, caches, singletons) via
  fixtures, and derive repo-shape counts from the inputs rather than hardcoding.
  `make lint-ast-grep` rejects new `tempfile` imports in tests and patches of
  process-wide `time.monotonic`, `time.sleep`, or `time.time`.
  Run `uv run --locked python -m pytest -n 4 --dist loadfile -p scripts.pytest_leaks <test-file>`
  to see what a file leaves behind for the next one. A new real sleep in a test
  needs a `# reason:`.
  `make lint-ast-grep` also rejects a Dagster test context or an SQLite connection
  that is opened without being closed.
- **Properties for many inputs.** Use Hypothesis for round trips, for any order of
  commands, and wherever hand-picked examples cannot cover the inputs. Expected
  results come from the documented rule, not from the code under test. Put a bug in
  the code to see the test fail: random commands often never reach the state that
  matters. Pull requests run the same examples each time; Nightly looks for new ones.
- **Fixes are shown to fail first.** Run a regression test on the unfixed code and see
  it fail for the intended reason. Check that a negative case is refused by the guard it
  is about, not by an earlier mistake in the fixture.
- **Saved means read back.** A test about stored data writes it and then reads it. A fake
  must not supply the receipt, order or success that the test asserts.
- **Extend before adding.** Prefer a new case in an existing test. The same behaviour at
  another layer needs its own test only for a risk of its own, such as transport,
  storage, discovery or start-up.
- **Deleting needs a replacement.** Before you delete or merge a test, name the one that
  catches the same regression. Slow or similar-looking tests for security, migrations,
  packaging, platforms and releases often protect different things. A failing test may
  have found a bug, so failing is no reason to delete it.
- **No hooks only for tests.** Test through the public boundary instead of adding an
  export, flag or wrapper that only tests use.
- **Shared contracts live once.** Cross-package adapter/resolver contracts
  come from `phlo_testing.authorization_surface`; do not re-copy them into
  package suites.

Reference suites for each pattern: `tests/observability/test_run_reconciliation.py`,
`packages/phlo-iceberg/tests/test_tables_rollback.py`,
`packages/phlo-api/tests/test_security_manifest.py`,
`packages/phlo-dagster/tests/test_oidc_identity.py`,
`packages/phlo-postgres/tests/test_postgres_cli.py`.

## Changing a plugin contract

Before you change or remove a core export, provider contract, entry point or service
manifest, find who uses it:

- Search `src/phlo/`, `packages/`, `tests/plugins/` and `examples/` for the name and every
  alias or re-export of it.
- Read the entry points in each package's `pyproject.toml`, and `registry/plugins.json`.
  Providers found through discovery or a manifest do not show up as imports.
- Test at least one provider that is reached through discovery, not only direct imports:

```bash
uv run --locked pytest tests/plugins/test_public_api_exports.py tests/plugins/test_plugin_entry_points.py tests/tooling/test_provider_core_compatibility.py
```

Finding no use in this repository does not show that published or private plugins are
unaffected, so write "no references found in the workspace". The
[stability policy](../docs/reference/stability-policy.md) says how a name is changed or
removed, and [Installed packages](../docs/contributing/verification-matrix.md#installed-packages)
how to test changed package contents.

## Measuring performance

- Decide first what the correct output is, and which number would make you drop the change.
- Count work before you time it: queries, file reads, rows loaded into Python,
  processes, API requests, renders. Counts hold on a busy computer; times do not.
- Measure wall time and peak memory separately, and cold starts apart from warm runs.
  Faster with more memory is a trade-off, and the pull request says so.
- Compare against an untouched checkout of `main`, and check the paths of the imported
  modules, so that both runs do not measure the same editable install.
- Alternate the two versions, one at a time, with at least five runs each for a claim
  about time. Report the median, the spread and the number of runs. Check the output of
  every run.
- Remove repeated work, or do it once where it belongs, before you add a cache. A cache
  needs a complete key, a size limit, a lifetime and the writes that clear it, and a
  test with changed input that must miss.
- Say what was mocked. A benchmark without real I/O says nothing about total time.

`scripts/benchmarks/` has workloads to start from: `quality_algorithms.py` compares two
checkouts, `discovery_registry_microbench.py` times plugin discovery, and
`scale_envelope.py` runs the [documented limits](../docs/reference/scale-envelope.md) on a
live stack. Keep tests for behaviour, not for times that depend on the computer.

## Documentation

Write in British English. Give each page one purpose: a tutorial, a how-to guide,
reference or an explanation. Put the usual way first.

When you rewrite, split or shorten a page:

- List its commands, flags, defaults, limits, failure modes and links first. Keep each
  one, move it with a link from the old place, or remove it because the code shows it is
  wrong.
- Check each against its source: CLI help for commands, schemas and settings for
  fields, code and tests for behaviour. Do not turn a claim you could not check into a
  confident sentence.
- Check the links and heading anchors that point to what you moved.
- Run changed commands in a disposable project. If one would publish or deploy, say that
  you did not run it.
- Change generated reference pages through their source or
  `scripts/generate_reference_docs.py`, not by hand.

The [verification matrix](../docs/contributing/verification-matrix.md) lists the checks
and how to see the pages as the website shows them.

## Release notes and ADRs

Write a pull request's release note as a new file under [`changes/`](../changes/README.md),
not in `CHANGELOG.md`. Add an ADR as a new `docs/architecture/decisions/NNNN-*.md`
record with the next free number; the ADR index table is generated from the
records. Neither needs an edit to a shared file, so parallel pull requests do
not conflict on them and drop out of the merge queue.

## Complexity and suppressions

Keep new Python and Observatory TypeScript functions at cyclomatic complexity
15 or below. Existing Python exceptions have `# noqa: C901` on their definitions;
and Observatory TypeScript has no baseline. When refactoring an exception,
remove its marker; a before-and-after complexity table in the pull request is
welcome but not required. Run
`uv run --locked ruff check --config pyproject.toml --select C901 .` for the
repository-wide Python gate; packages have separate Ruff configurations.

Every newly added lint/type suppression or test skip must carry an inline
`# reason: <why>` (or `// reason: <why>` in JS/TS). The covered markers are:
`# noqa`, `# type: ignore`, `# ty: ignore`, `pytest.skip`, `@pytest.mark.skip`, `eslint-disable`.
This is enforced by `scripts/check_new_suppressions.py`. Commits must use a
human author/committer identity without coding-tool attribution trailers,
enforced by `scripts/check_commit_identity.py`.

## Maintainer interface

The root `Makefile` is a dev-tooling interface only: `make check`, `make lint`,
`make test`, and the docs targets. There are no root Compose targets — a
repository checkout has no root `compose.yaml`, so `make up` and friends never
worked from the root. Project lifecycle (init, start, stop, logs, service
health) belongs to the `phlo` CLI (`phlo services init|start|stop|logs`,
`phlo doctor`) run inside a phlo project.

Name things with the words in the [domain vocabulary](../docs/contributing/domain-vocabulary.md)
([ADR 0052](../docs/architecture/decisions/0052-domain-vocabulary.md)).

Use the [engineering map](../docs/contributing/engineering-map.md) to find source
ownership and generated-file boundaries. `make check` is a broad baseline, not
the exhaustive acceptance suite; the [verification
matrix](../docs/contributing/verification-matrix.md) lists the additional checks
for applications, integrations, documentation, pipelines, and visible UI work.

## Contributor Licence Agreement

The [Contributor Licence Agreement](../docs/contributing/cla.md) describes the additional rights
that may be requested for substantial external contributions. It is not
required unless a phlo maintainer asks you to complete it.
