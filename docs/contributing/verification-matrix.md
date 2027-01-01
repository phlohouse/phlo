# Verification matrix

`make check` is a useful local baseline: it validates support and version metadata, example lock consistency, Python linting, import layering, formatting, typing, non-integration pytest tests, and Observatory linting, formatting, and typing. It does not build documentation or applications, run frontend or agent tests, exercise integration services, inspect UI output, audit workflows, or reproduce every CI platform and release gate.

Select checks by changed surface. Run the focused check first, then the broader check for the boundaries touched by the change.

After Python (`make install`), application (`make setup-js`) or full (`make setup`)
bootstrap, `make check-changed BASE=origin/main` uses the CI selector for committed
and working-tree changes. It runs native checks without provisioning Docker or
scanners. `make check-quick BASE=origin/main` runs the commit hooks, linting, typing and only the tests
nearest to the change, for a first answer before each push. Preview with `python3 scripts/check_changed.py --dry-run`; local success
does not satisfy required CI. See [CI contracts](ci.md).

| Change surface | Targeted checks | Broader checks and acceptance |
| --- | --- | --- |
| Documentation | `uvx --from codespell==2.4.1 codespell <changed-files>`; verify changed commands and links | `python3 scripts/check_markdown_links.py`; `python3 -m scripts.docs_diagrams --check`; `make docs-reference-check`; when layout, navigation, code blocks, or rendering changed, run `PHLO_DIR=<this checkout> npm run dev` in `docs-site/` of [phlohouse/website](https://github.com/phlohouse/website) and look at the page |
| Core Python and CLI | Focused `uv run --locked pytest <test-path>`; `make typecheck-python`; Ruff on changed Python; `make lint-ast-grep` | `make check`; `make test-core-regression`; `make test-quickstart-smoke` when project generation or lifecycle behaviour changes |
| One Python package | `uv run --locked --package <package> --with-editable ./packages/phlo-testing --with pytest pytest -m "not integration" --tb=short packages/<package>/tests` | Test on Python 3.12 (PR lane) and 3.14; `make check`; build the package when metadata or package data changes |
| Integrations and external services | Relevant package or root tests with `pytest -m integration` and required service credentials | `uv run --locked python scripts/run_integration.py` provisions the required MinIO/Nessie contract with Docker and rejects skips or empty selection; include container/runtime validation when manifests or images change |
| Observatory Python plugin | Observatory package tests; focused manifest or settings tests | `make check`; package build when bundled frontend files, manifests, or package data change |
| Observatory frontend | From the inner app: `npm test`, `npm run typecheck`, `npm run lint`, `npm run format -- --check`, and `npm run build` | Run the app and inspect affected loading, empty, success, failure, and permission states; capture before/after screenshots for visible changes |
| Agent automation | `uv run --locked pytest tests/scripts/test_agent_github.py` | `make zizmor`; `make actionlint`; a manual `agent-maintenance.yml` run with scope `security` once `OPENCODE_CLIENT_ID` is set (variable or secret) |
| Schemas, plugin registry, support metadata, or versions | `python3 scripts/validate_support_manifest.py`; `python3 scripts/check_version_drift.py`; relevant JSON validation and focused tests | `make check`; build affected distributions and confirm bundled copies match their authorities |
| Dependencies and lockfiles | Locked install (`uv sync --locked` or `npm ci`); focused tests for the consumer | `python3 scripts/dependency_delta.py --base <SHA> --head <SHA> --mode queue --output assessment.json` assesses every tracked consumer lock; release mode rejects all findings |
| SQL and dbt | Focused dbt compile/test where available | Integration materialisation against the affected query engine or table store |
| TLA+ specs in `docs/architecture/formal` | `make check-specs` (needs Java 11 or later) | Break a rule in the spec and see the check fail |
| Workflows, scripts, and CI grouping | Focused script tests; `python3 scripts/check_ci_package_groups.py`; parse changed YAML | `make zizmor`; `make actionlint` where Docker is available; exercise workflow-specific dry-run or fixture paths |
| Service manifests, templates, Dockerfiles, or generated Compose | Focused parser/render tests and `docker compose ... config --quiet` on generated output | Quickstart smoke, relevant integration lane, image build, and platform-specific checks such as Windows Compose portability when applicable |
| UI visual behaviour | Component tests plus a production build | Inspect the running UI at representative desktop and narrow widths. Verify interaction, focus, overflow, loading, empty, error, and populated states; attach reviewable screenshots |

## Observatory in the browser

Say which kind of evidence you have, because each proves something different:

- Component tests and the browser smoke with its controlled API prove rendering and
  interaction. They do not prove that a provider is connected or that anything was saved.
- A disposable lakehouse built from the checkout proves the current source.
  `scripts/observatory_demo.py` runs one; it needs Docker, a Linux `phlo-transform`
  binary with its SHA-256, and `--run-disposable`.
- The [release golden path](upgrade-acceptance.md#installed-observatory-acceptance)
  proves the installed packages.

Then, for the pages you changed:

- Act through the visible controls, and check the result in the API or the stored data
  too. A success message does not prove that something was saved.
- For environments and branches, try a project whose environment is not called `sandbox`,
  `staging` or `prod`, and whose primary branch is not called `main`. Assuming those names has hidden
  promoted runs and refused valid candidates before.
- Look at every screenshot you take. Keep them in `.artifacts/`, which git ignores, and
  keep credentials out of them.
- Use a disposable project for anything that writes.

`tests/integration/acceptance_1035_browser.mjs` is not a general browser launcher. It has
fixed ports and needs `tests/integration/acceptance_1035.py` running first.

## Installed packages

An editable install or a mounted checkout cannot show what a wheel contains. When you
change package data, entry points, manifests, templates or extras, test built wheels:

```bash
uv run --locked python scripts/verify_installed_provider_artifacts.py --output <scratch>/report.json
```

It builds the wheels, installs them in a project outside the workspace, and checks
the providers and the service configuration they generate. `--wheelhouse` uses wheels you
already have. `--include-docker-builds` and `--include-docker-health` also build and
start the images, which takes much longer.

For changed extras or dependencies between phlo packages, run
`scripts/check_published_extras.py --distributions <wheelhouse>` too. In the workspace,
a requirement on a package that was never published still installs; this check notices.

To accept a release set, use the exact files of its Release Build run, never a rebuild.
See [release qualification](../reference/release-qualification.md).

## Completion record

Report the commands that passed, the checks skipped because their infrastructure was unavailable, and the boundary each skipped check leaves unverified. A green `make check` alone supports only the baseline described above.
