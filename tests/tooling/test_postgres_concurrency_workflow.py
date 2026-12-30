"""Contracts for the required parallel integration workflow.

Parses the checked-in workflows instead of mirroring their text: CI must run
the core regression lane through the ``core_regression`` marker filter, keep
the PostgreSQL contract in the required integration caller, and exercise the
documented Postgres lock-contention guard suites under an exact pass-count
guard. Executing the workflow's shell gates verifies that missing producers or
an incorrect transferred image cannot pass. The nightly cron stays unchanged.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_ROOT = REPO_ROOT / ".github" / "workflows"
CI_WORKFLOW = "ci.yml"
PR_WORKFLOW = "pr.yml"
INTEGRATION_WORKFLOW = "integration.yml"
NIGHTLY_WORKFLOW = "nightly.yml"

CORE_REGRESSION_TARGET = "test-core-regression"
CORE_REGRESSION_MARKER = "core_regression"
GATE_JOB = "integration"
OPERATIONS_JOB = "operations"
GATE_STEP = "Run PostgreSQL concurrency gates"
API_GROUPS = ("api-contracts", "api-query")
MINIO_IMAGE = "ghcr.io/phlohouse/phlo-minio:0.17.7"
MINIO_IMAGE_ID = "sha256:" + "a" * 64
GATE_DSN_ENV_VARS = (
    "PHLO_SERVICE_TOKEN_TEST_POSTGRES_DSN",
    "PHLO_RUN_EVIDENCE_TEST_POSTGRES_DSN",
)
EXPECTED_GUARD_PASSES = 3
# Modules carrying the documented Postgres lock-contention guards: the nonce
# compare-and-set store (src/phlo/security/service_identity.py) and the
# serialized parent-run evidence upsert (src/phlo/run_evidence/store.py).
GUARD_TEST_MODULES = (
    "tests/security/test_service_identity.py",
    "tests/observability/test_run_evidence.py",
)
NIGHTLY_CRON = "0 3 * * *"


def _parse_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return [step for step in job.get("steps") or [] if isinstance(step, dict)]


def _step_named(job: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [step for step in _steps(job) if step.get("name") == name]
    assert len(matches) == 1, f"expected exactly one step named {name!r}"
    return matches[0]


def _make_recipe(target: str) -> str:
    """Return the recipe body of a Makefile target."""
    lines = (REPO_ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    starts = [index for index, line in enumerate(lines) if line.startswith(f"{target}:")]
    assert len(starts) == 1, f"expected exactly one {target} target in the Makefile"
    recipe: list[str] = []
    for line in lines[starts[0] + 1 :]:
        if not line.startswith("\t"):
            break
        recipe.append(line.removeprefix("\t"))
    return "\n".join(recipe)


def test_core_regression_lane_selects_tests_through_the_marker_filter() -> None:
    ci = _parse_yaml(WORKFLOW_ROOT / CI_WORKFLOW)
    unit = ci["jobs"]["python-tests"]
    step = _step_named(
        unit, "Run non-integration unit tests (affected on PRs, full in merge queue)"
    )
    assert "make test-unit-shard" in (step.get("run") or "")
    unit_tokens = _make_recipe("test-unit-shard").split()
    assert "'not" in unit_tokens, "PR/queue CI must run non-integration tests via marker filter"

    coverage = _parse_yaml(WORKFLOW_ROOT / "coverage.yml")
    workspace = coverage["jobs"]["python-coverage-workspace"]
    measured = _step_named(
        workspace, "Measure the complete workspace with module-preserving shards"
    )
    assert "make test-coverage-workspace" in (measured.get("run") or "")
    workspace_tokens = _make_recipe("test-coverage-workspace").split()
    assert "'not" in workspace_tokens, "Coverage CI must run every non-integration test once"

    recipe_tokens = _make_recipe(CORE_REGRESSION_TARGET).split()
    marker_indexes = [index for index, token in enumerate(recipe_tokens) if token == "-m"]
    assert any(recipe_tokens[index + 1] == CORE_REGRESSION_MARKER for index in marker_indexes), (
        f"{CORE_REGRESSION_TARGET} must select tests via -m {CORE_REGRESSION_MARKER}"
    )


def test_postgres_gate_is_required_and_runs_the_lock_guard_suites() -> None:
    pr = _parse_yaml(WORKFLOW_ROOT / PR_WORKFLOW)
    caller = pr["jobs"][GATE_JOB]
    assert caller.get("uses") == f"./.github/workflows/{INTEGRATION_WORKFLOW}"
    selection = caller.get("if") or ""
    assert "needs.changes.outputs.integration == 'true'" in selection

    integration = _parse_yaml(WORKFLOW_ROOT / INTEGRATION_WORKFLOW)
    gate = integration["jobs"][OPERATIONS_JOB]

    assert re.fullmatch(
        r"mirror\.gcr\.io/library/postgres:16-alpine@sha256:[0-9a-f]{64}",
        gate["env"]["POSTGRES_IMAGE"],
    )
    assert '"$POSTGRES_IMAGE"' in _step_named(gate, "Start PostgreSQL")["run"]
    for dsn_name in GATE_DSN_ENV_VARS:
        assert dsn_name in (gate.get("env") or {})

    status = pr["jobs"]["required"]
    assert GATE_JOB in (status.get("needs") or [])
    status_steps = [
        step
        for step in _steps(status)
        if isinstance(step.get("env"), dict) and "INTEGRATION" in step["env"]
    ]
    assert len(status_steps) == 1, "pr / required must map the integration result exactly once"
    assert status_steps[0]["env"]["INTEGRATION"] == f"${{{{ needs.{GATE_JOB}.result }}}}"
    assert 'test "$INTEGRATION" = success' in (status_steps[0].get("run") or "")

    gate_script = _step_named(gate, GATE_STEP).get("run") or ""
    assert "uv run --locked pytest" in gate_script
    assert "--import-mode=importlib" in gate_script
    for module in GUARD_TEST_MODULES:
        assert gate_script.count(module) >= 1, f"gate must run {module}"
    assert sum(gate_script.count(module) for module in GUARD_TEST_MODULES) == (
        EXPECTED_GUARD_PASSES
    ), "each selector must map to one expected passing guard test"
    assert re.search(rf"passed\s*!=\s*{EXPECTED_GUARD_PASSES}\b", gate_script), (
        "gate must hard-fail unless every guard test passed"
    )
    assert re.search(r"skipped\s*!=\s*0\b", gate_script), "gate must reject skipped guards"


@pytest.mark.parametrize("job_id", ["contracts", OPERATIONS_JOB])
def test_execution_jobs_share_locked_workspace_setup(job_id: str) -> None:
    integration = _parse_yaml(WORKFLOW_ROOT / INTEGRATION_WORKFLOW)
    job = integration["jobs"][job_id]
    steps = _steps(job)
    assert sum("actions/checkout@" in step.get("uses", "") for step in steps) == 1
    assert any(step.get("uses") == "./.github/actions/python-workspace" for step in steps)
    assert job["env"]["UV_PYTHON"] == "3.12"
    assert not job.get("continue-on-error", False)
    assert all(not step.get("continue-on-error", False) for step in steps)


def test_named_contract_jobs_preserve_results() -> None:
    job = _parse_yaml(WORKFLOW_ROOT / INTEGRATION_WORKFLOW)["jobs"]["contracts"]
    assert job["env"]["MINIO_IMAGE"] == MINIO_IMAGE
    assert "needs" not in job
    contracts = _step_named(job, "Run storage and API query contracts")
    assert "!cancelled()" in contracts["if"]
    assert contracts["run"] == (
        "uv run --locked python scripts/run_integration.py --group storage --group api-query"
    )
    upload = _step_named(job, "Upload required suite results")
    assert upload["if"] == "always()"
    assert upload["with"]["name"] == "integration-results-contracts"
    assert upload["with"]["path"] == "test-results/integration/"
    assert upload["with"]["if-no-files-found"] == "error"
    summary = _step_named(job, "Publish designated suite execution and skip reasons")
    assert summary["if"] == "always()"


def test_operations_keep_independent_guards_and_failure_artifacts() -> None:
    job = _parse_yaml(WORKFLOW_ROOT / INTEGRATION_WORKFLOW)["jobs"][OPERATIONS_JOB]
    assert "needs" not in job
    assert job["env"]["MINIO_IMAGE"] == MINIO_IMAGE
    side_by_side = "Run API behavioral contracts beside the owned backup and restore drill"
    commands = _step_named(job, side_by_side)["run"]
    assert "scripts/run_integration.py --group api-contracts" in commands
    assert "scripts/recovery_drill.py" in commands
    for name in (
        "Preflight PostgreSQL gate dependencies",
        GATE_STEP,
        "Run quickstart smoke test",
        side_by_side,
    ):
        step = _step_named(job, name)
        assert "!cancelled()" in step.get("if", "")
        assert not step.get("continue-on-error", False)
    uploads = [step for step in _steps(job) if "actions/upload-artifact@" in step.get("uses", "")]
    assert all(step["if"] == "always()" for step in uploads)
    artifacts = {step["with"]["name"]: step["with"] for step in uploads}
    assert artifacts["postgres-concurrency-results"]["path"] == (
        "test-results/postgres-concurrency.xml"
    )
    assert artifacts["postgres-concurrency-results"]["if-no-files-found"] == "error"
    assert artifacts["quickstart-smoke"]["include-hidden-files"] is True
    assert artifacts["quickstart-smoke"]["path"] == "quickstart-artifacts/"
    assert artifacts["quickstart-smoke"]["if-no-files-found"] == "error"
    assert artifacts["recovery-continuity-drill"]["path"] == (
        "recovery-artifacts/recovery-drill.json"
    )
    quickstart = _step_named(job, "Run quickstart smoke test")
    assert quickstart["env"]["COVERAGE_FILE"] == "quickstart-artifacts/.coverage.quickstart"
    assert "-p scripts.ci_required" in quickstart["run"]
    assert "--cov=phlo --cov-report=" in quickstart["run"]


def test_minio_build_preserves_checkout_source_in_shared_action() -> None:
    jobs = _parse_yaml(WORKFLOW_ROOT / INTEGRATION_WORKFLOW)["jobs"]
    builds = [
        (job_id, step)
        for job_id, job in jobs.items()
        for step in _steps(job)
        if step.get("uses") == "./.github/actions/build-minio-image"
    ]
    assert {job_id for job_id, _ in builds} == {"contracts", OPERATIONS_JOB}
    assert not any(
        "docker/build-push-action@" in step.get("uses", "")
        for job in jobs.values()
        for step in _steps(job)
    ), "MinIO builds must use the shared action instead of a second inline recipe"
    action = _parse_yaml(REPO_ROOT / ".github/actions/build-minio-image/action.yml")
    assert action["inputs"]["image"]["required"] is True
    assert action["runs"]["using"] == "composite"
    steps = action["runs"]["steps"]
    assert steps[0]["uses"] == "./.github/actions/docker-mirror"
    assert steps[1]["uses"] == (
        "docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069"
    )
    assert 'mirrors = ["mirror.gcr.io"]' in steps[1]["with"]["buildkitd-config-inline"]
    assert steps[2]["uses"] == ("docker/build-push-action@10e90e3645eae34f1e60eeb005ba3a3d33f178e8")
    assert steps[2]["env"]["DOCKER_BUILD_RECORD_UPLOAD"] == "false"
    assert len(steps) == 3
    build = steps[2]["with"]
    assert build["context"] == "packages/phlo-minio/src/phlo_minio"
    assert build["file"] == "packages/phlo-minio/src/phlo_minio/Dockerfile"
    # Without this, any change to phlo-minio's Python compiles MinIO again.
    sent = (REPO_ROOT / f"{build['file']}.dockerignore").read_text(encoding="utf-8").splitlines()
    assert sent[1:] == ["*", "!Dockerfile", "!src/phlo_minio/Dockerfile"]
    assert build["tags"] == "${{ inputs.image }}"
    arch = "${{ runner.arch == 'ARM64' && 'arm64' || 'amd64' }}"
    assert build["platforms"] == f"linux/{arch}"
    assert build["load"] is True
    assert build["push"] is False
    assert build["no-cache-filters"] == "runtime"
    assert set(build["cache-from"].splitlines()) == {
        f"type=gha,scope=minio-{arch}",
        f"type=gha,scope=integration-minio-{arch}",
    }
    assert "scope=integration-minio-{0}," in build["cache-to"]
    assert "ignore-error=true" in build["cache-to"]
    assert build["cache-to"].startswith("${{ github.ref == 'refs/heads/main' &&")
    services = (WORKFLOW_ROOT / "build-service-images.yml").read_text(encoding="utf-8")
    assert "cache-to: ${{ github.ref == 'refs/heads/main' &&" in services


def test_integration_suites_all_run_and_keep_their_reports() -> None:
    # The PR gate reads this workflow's own result, which any failed job fails
    # (tests/tooling/test_pr_validation.py checks that none can hide a failure).
    jobs = _parse_yaml(WORKFLOW_ROOT / INTEGRATION_WORKFLOW)["jobs"]
    assert set(jobs) == {"contracts", "operations"}
    upload = _step_named(jobs["contracts"], "Upload required suite results")
    assert upload["with"]["if-no-files-found"] == "error"


def test_nightly_keeps_its_scheduled_cron_trigger() -> None:
    nightly = _parse_yaml(WORKFLOW_ROOT / NIGHTLY_WORKFLOW)
    triggers = nightly.get(True) or nightly.get("on") or {}

    schedules = [entry.get("cron") for entry in triggers.get("schedule") or []]
    assert NIGHTLY_CRON in schedules, "nightly must keep its 03:00 UTC schedule"
    assert "workflow_dispatch" in triggers
