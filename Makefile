# Root Makefile — maintainer dev-tooling interface only (check, lint, test,
# docs). Project lifecycle (services up/down/logs) lives in the `phlo` CLI:
# `phlo services init|start|stop|logs`. There is no root compose.yaml, so
# Compose targets were removed rather than left to run against nothing.
SHELL := /bin/bash
OBSERVATORY_DIR ?= packages/phlo-observatory/src/phlo_observatory
NPM_OBSERVATORY := npm --prefix $(OBSERVATORY_DIR)
TY_CHECK_SCOPE := src/phlo $(wildcard packages/*/src)
CHECK_CMD = scripts/run-parallel \
	"support manifest" "python3 scripts/validate_support_manifest.py" \
	"version drift" "python3 scripts/check_version_drift.py" \
	"example locks" "$(MAKE) check-example-locks" \
	"markdown links" "python3 scripts/check_markdown_links.py" \
	"docs diagrams" "python3 -m scripts.docs_diagrams --check" \
	"ADR index" "python3 scripts/check_adr_index.py" \
	"release notes" "python3 scripts/release_changes_transformer.py --check" \
	"reference docs" "uv run --locked python scripts/generate_reference_docs.py --check" \
	"compatibility surface" "uv run --locked python scripts/check_compatibility_surface.py" \
	"py lint" "uv run --locked ruff check ." \
	"py complexity" "uv run --locked ruff check --config pyproject.toml --select C901 ." \
	"py imports" "uv run --locked python scripts/check_imports.py" \
	"py format" "uv run --locked ruff format --check ." \
	"py typecheck" "uv run --locked ty check --error-on-warning $(TY_CHECK_SCOPE)" \
	"py test" "uv run --locked pytest -m 'not integration' $(PYTEST_PARALLEL_ARGS)" \
	"ts lint" "$(NPM_OBSERVATORY) run lint -- --max-warnings 0" \
	"ts format" "$(NPM_OBSERVATORY) run format -- --check ." \
	"ts typecheck" "$(NPM_OBSERVATORY) run typecheck" \
	"ts unused" "$(NPM_OBSERVATORY) run knip"
CORE_REGRESSION_TEST_PATHS ?= tests
CORE_REGRESSION_PYTEST_ARGS ?= --tb=short
QUICKSTART_SMOKE_PYTEST_ARGS ?= --tb=short
LANE ?= all
BASE ?= origin/main
PYMDX_DOCS_DIR ?= docs-site
PYMDX_DOCS_PORT ?= 3000
PYTEST_WORKERS ?= auto
PYTEST_DIST ?= worksteal
PYTEST_TIMEOUT ?= 300
PYTEST_PARALLEL_ARGS := -n $(PYTEST_WORKERS) --dist $(PYTEST_DIST) --timeout=$(PYTEST_TIMEOUT)
PREK_VERSION ?= 0.5.3
COVERAGE_DIR ?= test-results/coverage
COVERAGE_INPUTS_DIR ?= test-results/coverage-inputs
COVERAGE_SHARD_COUNT ?= 4
COVERAGE_SHARD_INDEX ?= 0
COVERAGE_SOURCE_ARGS := --cov=src/phlo --cov=scripts $(addprefix --cov=,$(wildcard packages/*/src))

UNIT_SHARD_COUNT ?= 2
UNIT_SHARD_INDEX ?= 0
UNIT_TEST_PATHS ?=

.PHONY: setup setup-js install test test-unit-shard test-coverage test-coverage-workspace \
	test-coverage-postgres test-coverage-combine \
	dagster superset hub minio pgweb trino nessie grafana prometheus api hasura openmetadata catalog docs-open \
	check lint lint-sql lint-python format-python typecheck-python \
	dependency-refresh dependency-refresh-check \
	check-example-locks \
	validate-support-manifest \
	lint-ts format-ts typecheck-ts test-core-regression test-quickstart-smoke fix-sql \
	prek-install prek-run prek-files prek-validate zizmor actionlint docs-reference-generate docs-reference-check \
	docs-generate docs-dev docs-build docs-serve docs-clean observatory-server

# The web server that published phlo-observatory packages carry, so that a project can run
# Observatory without containers. `uv build` puts it in the wheel when it is there.
observatory-server:
	$(NPM_OBSERVATORY) ci
	$(NPM_OBSERVATORY) run build
	node $(OBSERVATORY_DIR)/scripts/third-party-licenses.mjs

setup: venv install
	$(MAKE) setup-js

setup-js:
	node -e 'if (Number(process.versions.node.split(".")[0]) < 24) { console.error("Node.js 24 or later is required"); process.exit(1) }'
	npm ci --prefix $(OBSERVATORY_DIR)

venv:
	uv venv --python 3.12 --allow-existing

install:
	uv sync --locked

test:
	uv run --locked pytest $(PYTEST_PARALLEL_ARGS)

test-unit-shard:
	@mkdir -p "test-results/unit-$(UNIT_SHARD_INDEX)"
	uv run --locked python -m pytest -p scripts.ci_shard -m 'not integration' $(PYTEST_PARALLEL_ARGS) \
		--ci-shard-index=$(UNIT_SHARD_INDEX) --ci-shard-count=$(UNIT_SHARD_COUNT) \
		-o junit_suite_name=unit-$(UNIT_SHARD_INDEX)-of-$(UNIT_SHARD_COUNT) \
		--junitxml="test-results/unit-$(UNIT_SHARD_INDEX)/results.xml" \
		--tb=short -ra $(UNIT_TEST_PATHS)

test-coverage:
	@mkdir -p $(COVERAGE_DIR)
	@args=($(COVERAGE_SOURCE_ARGS)); \
	COVERAGE_FILE=$(COVERAGE_DIR)/.coverage uv run --locked pytest -m 'not integration' $(PYTEST_PARALLEL_ARGS) \
		"$${args[@]}" --cov-branch --cov-report=json:$(COVERAGE_DIR)/coverage.json \
		--cov-report= --junitxml=$(COVERAGE_DIR)/results.xml --tb=short -ra || exit $$?; \
	COVERAGE_FILE=$(COVERAGE_DIR)/.coverage uv run --locked python -m pytest \
		-p scripts.ci_required -o addopts= -m integration \
		packages/phlo-api/tests/test_continuity_api.py \
		packages/phlo-api/tests/test_operation_controls_postgres.py \
		packages/phlo-api/tests/test_run_report_postgres_recovery.py \
		tests/integration/test_issue1035_dataset_journey.py \
		tests/integration/test_issue1035_signed_branch_journey.py \
		tests/metadata_schema/test_metadata_schema_postgres.py \
		packages/phlo-postgres/tests/test_export_destination_postgres.py \
		packages/phlo-dbos/tests/test_postgres.py \
		"$${args[@]}" --cov-append --cov-branch \
		--cov-report=json:$(COVERAGE_DIR)/coverage.json --cov-report= \
		--junitxml=$(COVERAGE_DIR)/postgres.xml --tb=short -ra
	python3 scripts/coverage_report.py $(COVERAGE_DIR)/coverage.json --output $(COVERAGE_DIR)/totals.json

test-coverage-workspace:
	@mkdir -p "$(COVERAGE_INPUTS_DIR)/workspace-$(COVERAGE_SHARD_INDEX)"
	@rm -f "$(COVERAGE_INPUTS_DIR)/workspace-$(COVERAGE_SHARD_INDEX)/coverage.data" \
		"$(COVERAGE_INPUTS_DIR)/workspace-$(COVERAGE_SHARD_INDEX)/results.xml"
	COVERAGE_FILE="$(COVERAGE_INPUTS_DIR)/workspace-$(COVERAGE_SHARD_INDEX)/coverage.data" \
		uv run --locked python -m pytest -p scripts.ci_shard -m 'not integration' $(PYTEST_PARALLEL_ARGS) \
		--ci-shard-index=$(COVERAGE_SHARD_INDEX) --ci-shard-count=$(COVERAGE_SHARD_COUNT) \
		$(COVERAGE_SOURCE_ARGS) --cov-branch --cov-report= \
		-o junit_suite_name=workspace-$(COVERAGE_SHARD_INDEX)-of-$(COVERAGE_SHARD_COUNT) \
		--junitxml="$(COVERAGE_INPUTS_DIR)/workspace-$(COVERAGE_SHARD_INDEX)/results.xml" \
		--tb=short -ra

test-coverage-postgres:
	@mkdir -p "$(COVERAGE_INPUTS_DIR)/postgres"
	@rm -f "$(COVERAGE_INPUTS_DIR)/postgres/coverage.data" \
		"$(COVERAGE_INPUTS_DIR)/postgres/results.xml"
	COVERAGE_FILE="$(COVERAGE_INPUTS_DIR)/postgres/coverage.data" \
		uv run --locked python -m pytest -p scripts.ci_required -o addopts= -m integration \
		-n 4 --dist loadscope --timeout=300 \
		packages/phlo-api/tests/test_continuity_api.py \
		packages/phlo-api/tests/test_operation_controls_postgres.py \
		packages/phlo-api/tests/test_run_report_postgres_recovery.py \
		tests/integration/test_issue1035_dataset_journey.py \
		tests/integration/test_issue1035_signed_branch_journey.py \
		tests/metadata_schema/test_metadata_schema_postgres.py \
		packages/phlo-postgres/tests/test_export_destination_postgres.py \
		packages/phlo-dbos/tests/test_postgres.py \
		$(COVERAGE_SOURCE_ARGS) --cov-branch --cov-report= -o junit_suite_name=postgres \
		--junitxml="$(COVERAGE_INPUTS_DIR)/postgres/results.xml" --tb=short -ra

test-coverage-combine:
	uv run --locked --only-group coverage-report python -m scripts.ci_coverage --inputs "$(COVERAGE_INPUTS_DIR)" \
		--shards $(COVERAGE_SHARD_COUNT) --output "$(COVERAGE_DIR)"
	python3 scripts/coverage_report.py $(COVERAGE_DIR)/coverage.json --output $(COVERAGE_DIR)/totals.json

test-core-regression:
	uv run --locked pytest $(CORE_REGRESSION_TEST_PATHS) -m core_regression $(CORE_REGRESSION_PYTEST_ARGS)

test-quickstart-smoke:
	uv run --locked pytest tests/cli/test_quickstart_smoke.py $(QUICKSTART_SMOKE_PYTEST_ARGS)

dagster:
	@open http://localhost:$${DAGSTER_PORT:-10006}

superset:
	@open http://localhost:$${SUPERSET_PORT:-10007}

hub:
	@open http://localhost:$${APP_PORT:-10009}

minio:
	@open http://localhost:$${MINIO_CONSOLE_PORT:-10002}

pgweb:
	@open http://localhost:$${PGWEB_PORT:-10008}

trino:
	@open http://localhost:$${TRINO_PORT:-10005}

nessie:
	@echo "Nessie REST API: http://localhost:$${NESSIE_PORT:-10003}/api/v1"

grafana:
	@open http://localhost:$${GRAFANA_PORT:-10016}

prometheus:
	@open http://localhost:$${PROMETHEUS_PORT:-10013}

api:
	@open http://localhost:$${API_PORT:-10010}/docs

hasura:
	@open http://localhost:$${HASURA_PORT:-10011}/console

docs: docs-serve

docs-open:
	@open http://localhost:$(PYMDX_DOCS_PORT)

openmetadata:
	@open http://localhost:$${OPENMETADATA_PORT:-10020}

catalog: openmetadata

docs-reference-generate:
	uv run --locked python scripts/generate_reference_docs.py

docs-reference-check:
	uv run --locked python scripts/generate_reference_docs.py --check
	uv run --locked python scripts/check_compatibility_surface.py

# The ADR table is rendered into the index for the site only, then restored.
# pymdx leaves out images, but the pages import them from ../images.
docs-generate:
	python3 scripts/check_adr_index.py --write
	uv run --locked pymdx generate src/phlo --docs docs --output $(PYMDX_DOCS_DIR); \
		status=$$?; git checkout -- docs/architecture/decisions/index.md; exit $$status
	rm -rf $(PYMDX_DOCS_DIR)/content/docs/images
	cp -R docs/images $(PYMDX_DOCS_DIR)/content/docs/images

docs-dev: docs-generate
	uv run --locked pymdx dev $(PYMDX_DOCS_DIR) --port $(PYMDX_DOCS_PORT)

docs-build: docs-reference-check docs-generate
	uv run --locked pymdx build $(PYMDX_DOCS_DIR)

docs-serve: docs-dev

docs-clean:
	uv run --locked pymdx clean $(PYMDX_DOCS_DIR)

# Linting targets
lint: lint-python lint-sql

lint-python:
	uv run --locked ruff check .
	uv run --locked ruff check --config pyproject.toml --select C901 .
	uv run --locked python scripts/check_imports.py

format-python:
	uv run --locked ruff format --check .

typecheck-python:
	uv run --locked ty check --error-on-warning $(TY_CHECK_SCOPE)

dependency-refresh:
	python3 scripts/dependency_refresh_plan.py --lane $(LANE)

dependency-refresh-check:
	python3 scripts/dependency_refresh_plan.py --check

check-example-locks:
	@for lock in $$(git ls-files 'examples/**/uv.lock'); do \
		uv lock --check --directory "$${lock%/*}" || exit $$?; \
	done

validate-support-manifest:
	python3 scripts/validate_support_manifest.py

lint-ts:
	$(NPM_OBSERVATORY) run lint -- --max-warnings 0

format-ts:
	$(NPM_OBSERVATORY) run format -- --check .

typecheck-ts:
	$(NPM_OBSERVATORY) run typecheck

check-changed:
	python3 scripts/check_changed.py --base "$(BASE)"

check-quick:
	python3 scripts/check_changed.py --quick --base "$(BASE)"

.PHONY: check-changed check-quick

check:
	@$(CHECK_CMD)

lint-sql:
	@if [ -d workflows/transforms/dbt ]; then \
		uv run --locked sqlfluff lint workflows/transforms/dbt; \
	else \
		echo "No workflows/transforms/dbt directory; skipping sqlfluff."; \
	fi

fix-sql:
	@if [ -d workflows/transforms/dbt ]; then \
		uv run --locked sqlfluff fix workflows/transforms/dbt; \
	else \
		echo "No workflows/transforms/dbt directory; skipping sqlfluff."; \
	fi

prek-install:
	uvx --from prek==$(PREK_VERSION) prek install
	uvx --from prek==$(PREK_VERSION) prek install-hooks

prek-run:
	uvx --from prek==$(PREK_VERSION) prek run --all-files

prek-files:
	SKIP=$(SKIP) uvx --from prek==$(PREK_VERSION) prek run --files $(FILES)

prek-validate:
	uvx --from prek==$(PREK_VERSION) prek validate-config

zizmor:
	uvx --from zizmor==1.31.0 zizmor --no-online-audits --no-progress --min-severity low .github/workflows

actionlint:
	docker run --rm -v "$(PWD):/repo" -w /repo mirror.gcr.io/rhysd/actionlint:1.7.7@sha256:887a259a5a534f3c4f36cb02dca341673c6089431057242cdc931e9f133147e9 -color
