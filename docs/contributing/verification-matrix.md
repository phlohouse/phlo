# Verification matrix

`make check` is a useful local baseline: it validates support and version metadata, example lock consistency, Python linting, import layering, formatting, typing, non-integration pytest tests, and Observatory linting, formatting, and typing. It does not build documentation or applications, run frontend or agent tests, run SQL linting, exercise integration services, inspect UI output, audit workflows, or reproduce every CI platform and release gate.

Select checks by changed surface. Run the focused check first, then the broader check for the boundaries touched by the change.

After Python (`make install`), application (`make setup-js`) or full (`make setup`)
bootstrap, `make check-changed BASE=origin/main` uses the CI selector for committed
and working-tree changes. It runs native checks without provisioning Docker or
scanners. `make check-quick BASE=origin/main` runs the commit hooks, linting, typing and only the tests
nearest to the change, for a first answer before each push. Preview with `python3 scripts/check_changed.py --dry-run`; local success
does not satisfy required CI. See [CI contracts](ci.md).

| Change surface | Targeted checks | Broader checks and acceptance |
| --- | --- | --- |
| Documentation | `uvx --from codespell==2.4.1 codespell --config=.codespellrc <changed-files>`; verify changed commands and links | `python3 scripts/check_markdown_links.py`; `python3 -m scripts.docs_diagrams --check`; `make docs-reference-check`; when layout, navigation, code blocks, or rendering changed, run `PHLO_DIR=<this checkout> npm run dev` in `docs-site/` of [phlohouse/website](https://github.com/phlohouse/website) and look at the page |
| Core Python and CLI | Focused `uv run --locked pytest <test-path>`; `make typecheck-python`; Ruff on changed Python; `make lint-ast-grep` | `make check`; `make test-core-regression`; `make test-quickstart-smoke` when project generation or lifecycle behaviour changes |
| One Python package | `uv run --locked --package <package> --with-editable ./packages/phlo-testing --with pytest pytest -m "not integration" --tb=short packages/<package>/tests` | Test on Python 3.12 (PR lane) and 3.14; `make check`; build the package when metadata or package data changes |
| Integrations and external services | Relevant package or root tests with `pytest -m integration` and required service credentials | `uv run --locked python scripts/run_integration.py` provisions the required MinIO/Nessie contract with Docker and rejects skips or empty selection; include container/runtime validation when manifests or images change |
| Observatory Python plugin | Observatory package tests; focused manifest or settings tests | `make check`; package build when bundled frontend files, manifests, or package data change |
| Observatory frontend | From the inner app: `npm test`, `npm run typecheck`, `npm run lint`, `npm run format -- --check`, and `npm run build` | Run the app and inspect affected loading, empty, success, failure, and permission states; capture before/after screenshots for visible changes |
| Agent automation | `uv run --locked pytest tests/scripts/test_agent_github.py` | `make zizmor`; `make actionlint`; a manual `agent-maintenance.yml` run with scope `security` once `OPENCODE_CLIENT_ID` is set (variable or secret) |
| Schemas, plugin registry, support metadata, or versions | `python3 scripts/validate_support_manifest.py`; `python3 scripts/check_version_drift.py`; relevant JSON validation and focused tests | `make check`; build affected distributions and confirm bundled copies match their authorities |
| Dependencies and lockfiles | Locked install (`uv sync --locked` or `npm ci`); focused tests for the consumer | `python3 scripts/dependency_delta.py --base <SHA> --head <SHA> --mode queue --output assessment.json` assesses every tracked consumer lock; release mode rejects all findings |
| SQL and dbt | Focused dbt compile/test where available; `make lint-sql` | Integration materialisation against the affected query engine or table store |
| TLA+ specs in `docs/architecture/formal` | `make check-specs` (needs Java 11 or later) | Break a rule in the spec and see the check fail |
| Workflows, scripts, and CI grouping | Focused script tests; `python3 scripts/check_ci_package_groups.py`; parse changed YAML | `make zizmor`; `make actionlint` where Docker is available; exercise workflow-specific dry-run or fixture paths |
| Service manifests, templates, Dockerfiles, or generated Compose | Focused parser/render tests and `docker compose ... config --quiet` on generated output | Quickstart smoke, relevant integration lane, image build, and platform-specific checks such as Windows Compose portability when applicable |
| UI visual behaviour | Component tests plus a production build | Inspect the running UI at representative desktop and narrow widths. Verify interaction, focus, overflow, loading, empty, error, and populated states; attach reviewable screenshots |

## Completion record

Report the commands that passed, the checks skipped because their infrastructure was unavailable, and the boundary each skipped check leaves unverified. A green `make check` alone supports only the baseline described above.
