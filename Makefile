# Root Makefile — maintainer dev-tooling interface only (check, lint, test,
# docs). Project lifecycle (services up/down/logs) lives in the `phlo` CLI:
# `phlo services init|start|stop|logs`. There is no root compose.yaml, so
# Compose targets were removed rather than left to run against nothing.
SHELL := /bin/bash
OBSERVATORY_DIR ?= packages/phlo-observatory/src/phlo_observatory
NPM_OBSERVATORY := npm --prefix $(OBSERVATORY_DIR)
OBS_BIN := $(OBSERVATORY_DIR)/node_modules/.bin
VENV_BIN := .venv/bin
PY_RUN := $(if $(wildcard $(VENV_BIN)/python),$(VENV_BIN)/python,uv run --locked python)
RUFF_RUN := $(if $(wildcard $(VENV_BIN)/ruff),$(VENV_BIN)/ruff,uv run --locked ruff)
TY_RUN := $(if $(wildcard $(VENV_BIN)/ty),$(VENV_BIN)/ty,uv run --locked ty)
PYTEST_RUN := $(if $(wildcard $(VENV_BIN)/pytest),$(VENV_BIN)/pytest,uv run --locked pytest)
ESLINT_RUN := $(if $(wildcard $(OBS_BIN)/eslint),(cd $(OBSERVATORY_DIR) && ./node_modules/.bin/eslint src --ext .ts,.tsx --cache --cache-location node_modules/.cache/eslint/.eslintcache --max-warnings 0),$(NPM_OBSERVATORY) run lint -- --max-warnings 0)
PRETTIER_RUN := $(if $(wildcard $(OBS_BIN)/prettier),(cd $(OBSERVATORY_DIR) && ./node_modules/.bin/prettier --cache --cache-location node_modules/.cache/prettier/.prettiercache --check .),$(NPM_OBSERVATORY) run format -- --cache --cache-location node_modules/.cache/prettier/.prettiercache --check .)
TSC_RUN := $(if $(wildcard $(OBS_BIN)/tsc),(cd $(OBSERVATORY_DIR) && ./node_modules/.bin/tsc --noEmit),$(NPM_OBSERVATORY) run typecheck)
KNIP_RUN := $(if $(wildcard $(OBS_BIN)/knip),(cd $(OBSERVATORY_DIR) && ./node_modules/.bin/knip --no-progress),$(NPM_OBSERVATORY) run knip)
TY_CHECK_SCOPE := src/phlo $(wildcard packages/*/src)
NON_TEST_CHECKS = \
	"py typecheck" "$(TY_RUN) check --error-on-warning $(TY_CHECK_SCOPE)" \
	"reference docs" "$(PY_RUN) scripts/generate_reference_docs.py --check" \
	"ts typecheck" "$(TSC_RUN)" \
	"ts lint" "$(ESLINT_RUN)" \
	"ts pages of packages" "$(NPM_OBSERVATORY) run extensions -- --check" \
	"ts unused" "$(KNIP_RUN)" \
	"ts format" "$(PRETTIER_RUN)" \
	"py imports" "$(PY_RUN) scripts/check_imports.py" \
	"vocabulary" "python3 scripts/check_vocabulary.py" \
	"markdown links" "python3 scripts/check_markdown_links.py" \
	"example locks" "$(MAKE) check-example-locks" \
	"support manifest" "python3 scripts/validate_support_manifest.py" \
	"version drift" "python3 scripts/check_version_drift.py" \
	"py lint" "$(RUFF_RUN) check ." \
	"py format" "$(RUFF_RUN) format --check ." \
	"py complexity" "$(RUFF_RUN) check --config pyproject.toml --select C901 ." \
	"compatibility surface" "$(PY_RUN) scripts/check_compatibility_surface.py" \
	"docs diagrams" "python3 -m scripts.docs_diagrams --check" \
	"release notes" "python3 scripts/release_changes_transformer.py --check" \
	"ADR index" "python3 scripts/check_adr_index.py"
CHECK_CMD = scripts/run-parallel \
	"py test" "$(PYTEST_RUN) -m 'not integration' $(PYTEST_PARALLEL_ARGS)" \
	$(NON_TEST_CHECKS)
CORE_REGRESSION_TEST_PATHS ?= tests
CORE_REGRESSION_PYTEST_ARGS ?= --tb=short
QUICKSTART_SMOKE_PYTEST_ARGS ?= --tb=short
LANE ?= all
BASE ?= origin/main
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

UNIT_SHARD_COUNT ?= 3
UNIT_SHARD_INDEX ?= 0
UNIT_TEST_PATHS ?=

.PHONY: setup setup-js install test mutation-map test-unit-shard test-coverage test-coverage-workspace \
	test-coverage-postgres test-coverage-combine \
	dagster superset hub minio pgweb trino nessie grafana prometheus api hasura openmetadata catalog \
	check lint lint-sql lint-python format-python typecheck-python \
	dependency-refresh dependency-refresh-check \
	check-example-locks \
	validate-support-manifest \
	lint-ts format-ts typecheck-ts test-core-regression test-quickstart-smoke test-leaks fix-sql \
	prek-install prek-run prek-files prek-validate zizmor actionlint docs-reference-generate docs-reference-check \
	observatory-server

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
	npm ci --no-audit --prefix $(OBSERVATORY_DIR)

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
		tests/integration/test_issue1035_data_product_journey.py \
		tests/integration/test_issue1035_signed_branch_journey.py \
		tests/metadata_schema/test_metadata_schema_postgres.py \
		packages/phlo-postgres/tests/test_export_destination_postgres.py \
		packages/phlo-dbos/tests/test_postgres.py \
		"$${args[@]}" --cov-append --cov-branch \
		--cov-report=json:$(COVERAGE_DIR)/coverage.json --cov-report= \
		--junitxml=$(COVERAGE_DIR)/postgres.xml --tb=short -ra
	python3 scripts/coverage_report.py $(COVERAGE_DIR)/coverage.json --output $(COVERAGE_DIR)/totals.json

# Notes which test runs which line, for scripts/mutation_sample.py.
mutation-map:
	@mkdir -p test-results/mutation
	COVERAGE_FILE=$(CURDIR)/test-results/mutation/coverage.data uv run --locked pytest -m 'not integration' \
		$(PYTEST_PARALLEL_ARGS) $(COVERAGE_SOURCE_ARGS) --cov-context=test --cov-report= \
		--junitxml=test-results/mutation/results.xml --tb=short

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
		tests/integration/test_issue1035_data_product_journey.py \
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

test-leaks:
	uv run --locked python -m pytest -n 4 --dist loadfile -p scripts.pytest_leaks -m 'not integration and not live' $(if $(TEST_PATHS),$(TEST_PATHS),tests packages/*/tests)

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

openmetadata:
	@open http://localhost:$${OPENMETADATA_PORT:-10020}

catalog: openmetadata

docs-reference-generate:
	uv run --locked python scripts/generate_reference_docs.py

docs-reference-check:
	uv run --locked python scripts/generate_reference_docs.py --check
	uv run --locked python scripts/check_compatibility_surface.py

# Linting targets
lint: lint-python lint-sql

# The checks call .venv/bin directly, which `uv run --locked` would have kept up to date.
venv-current:
	@uv sync --locked --inexact --quiet

lint-python: venv-current
	$(RUFF_RUN) check .
	$(RUFF_RUN) check --config pyproject.toml --select C901 .
	$(PY_RUN) scripts/check_imports.py

format-python: venv-current
	$(RUFF_RUN) format --check .

typecheck-python: venv-current
	$(TY_RUN) check --error-on-warning $(TY_CHECK_SCOPE)

dependency-refresh:
	python3 scripts/dependency_refresh_plan.py --lane $(LANE)

dependency-refresh-check:
	python3 scripts/dependency_refresh_plan.py --check

check-example-locks:
	@git ls-files -z 'examples/**/uv.lock' | xargs -0 -n 1 -P 8 bash -c 'uv lock --check --directory "$${1%/*}"' _

validate-support-manifest:
	python3 scripts/validate_support_manifest.py

lint-ts:
	$(ESLINT_RUN)

format-ts:
	$(PRETTIER_RUN)

typecheck-ts:
	$(TSC_RUN)

check-changed:
	python3 scripts/check_changed.py --base "$(BASE)" --jobs 4

check-quick:
	python3 scripts/check_changed.py --quick --base "$(BASE)" --jobs 4

check-no-test: venv-current
	@scripts/run-parallel $(NON_TEST_CHECKS)

test-lf: venv-current
	$(PYTEST_RUN) --lf --ff -q

fast: venv-current
	@py_files=$$(git diff --name-only --diff-filter=ACMR "$(BASE)" -- '*.py'; git diff --name-only --diff-filter=ACMR -- '*.py'; git ls-files --others --exclude-standard -- '*.py'); \
	py_files=$$(printf '%s\n' "$$py_files" | sort -u | tr '\n' ' '); \
	if [ -n "$$(echo $$py_files | tr -d ' ')" ]; then \
		$(RUFF_RUN) check $$py_files && $(RUFF_RUN) format --check $$py_files; \
	else \
		echo "No changed Python files."; \
	fi

.PHONY: venv-current check-changed check-quick check-no-test test-lf fast

check: venv-current
	@$(CHECK_CMD)

lint-sql:
	@if [ -d dbt ]; then \
		uv run --locked sqlfluff lint dbt; \
	else \
		echo "No dbt directory; skipping sqlfluff."; \
	fi

fix-sql:
	@if [ -d dbt ]; then \
		uv run --locked sqlfluff fix dbt; \
	else \
		echo "No dbt directory; skipping sqlfluff."; \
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
