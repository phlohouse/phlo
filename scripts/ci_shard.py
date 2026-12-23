"""Pytest plugin that splits the test files over CI jobs.

Importing every test file costs a job minutes, more than half of the time some
jobs took, so a job skips the files of other jobs before importing them. Each
job works out the same split from the file names and their source alone.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

# Seconds spent in the slowest files on a CI runner, measured on 2026-12-22. They
# only balance the jobs: a file that is missing or out of date still runs once.
SLOW_FILES = {
    "packages/phlo-api/tests/test_asset_operations.py": 39,
    "packages/phlo-api/tests/test_v1_action_availability.py": 15,
    "packages/phlo-api/tests/test_v1_metrics.py": 19,
    "packages/phlo-api/tests/test_v1_notebooks_api.py": 29,
    "packages/phlo-api/tests/test_v1_upload_ingestion.py": 23,
    "packages/phlo-dagster/tests/test_run_end.py": 12,
    "packages/phlo-dagster/tests/test_runtime_image_contract.py": 13,
    "packages/phlo-dagster/tests/test_tagged_materialize.py": 21,
    "packages/phlo-dbos/tests/test_cli.py": 164,
    "packages/phlo-dbos/tests/test_commands.py": 69,
    "packages/phlo-dbos/tests/test_engine.py": 21,
    "packages/phlo-dbos/tests/test_wap.py": 17,
    "packages/phlo-dbt/tests/test_adopt.py": 16,
    "packages/phlo-dbt/tests/test_asset_full_refresh.py": 41,
    "packages/phlo-dbt/tests/test_private_runs.py": 31,
    "packages/phlo-dbt/tests/test_seeds.py": 56,
    "packages/phlo-dlt/tests/test_partitioned_sql_arrow.py": 12,
    "packages/phlo-dlt/tests/test_schema_change.py": 13,
    "packages/phlo-ducklake/tests/test_build_history.py": 23,
    "packages/phlo-ducklake/tests/test_change_merge.py": 14,
    "packages/phlo-ducklake/tests/test_resource.py": 26,
    "packages/phlo-files/tests/test_decorator.py": 39,
    "packages/phlo-files/tests/test_parsers.py": 19,
    "packages/phlo-files/tests/test_source.py": 54,
    "packages/phlo-iceberg/tests/test_history.py": 22,
    "packages/phlo-pandera/tests/test_cli_schema_generate_behaviour.py": 29,
    "tests/cli/test_cli_services_init.py": 33,
    "tests/cli/test_cli_services_start.py": 33,
    "tests/cli/test_cli_services_upgrade.py": 99,
    "tests/cli/test_service_file_overrides.py": 24,
    "tests/observability/test_observe_dagster_e2e.py": 14,
    "tests/operations/test_grouped_dbt.py": 35,
    "tests/operations/test_table_migration.py": 16,
    "tests/plugins/test_deprecation_release.py": 24,
    "tests/scripts/test_ci_evidence.py": 24,
    "tests/scripts/test_container_security.py": 28,
    "tests/scripts/test_release_publish.py": 17,
    "tests/security/test_service_hardening.py": 13,
    "tests/tooling/test_generate_reference_docs.py": 34,
    "tests/tooling/test_phlo_env_reads.py": 50,
    "tests/tooling/test_pr_validation.py": 14,
    "tests/tooling/test_support_manifest.py": 129,
}
PLAN_DIGEST = "shard-plan.sha256"
_TEST = re.compile(r"^\s*(?:async )?def test", re.MULTILINE)
_PLAN = pytest.StashKey[dict[Path, int]]()


def balanced_shards(weights: dict[str, float], count: int) -> dict[str, int]:
    """Assign whole files to shards, heaviest first, onto the lightest shard.

    Ties break by name, so every job computes the same plan.
    """
    loads = [0.0] * count
    plan = {}
    for name, weight in sorted(weights.items(), key=lambda item: (-item[1], item[0])):
        shard = min(range(count), key=lambda index: (loads[index], index))
        plan[name] = shard
        loads[shard] += weight
    return plan


def file_weight(name: str, source: str) -> float:
    """Estimate a file's seconds: what was measured, else its import and tests."""
    return SLOW_FILES.get(name, 1 + 0.05 * len(_TEST.findall(source)))


def plan_files(config: pytest.Config) -> dict[Path, int]:
    """Give every test file under the requested paths a shard."""
    count = config.getoption("--ci-shard-count")
    index = config.getoption("--ci-shard-index")
    if count < 1 or not 0 <= index < count:
        raise pytest.UsageError("CI shard index must be within a positive shard count")
    root = config.rootpath
    files: set[Path] = set()
    for argument in config.args:
        path = (config.invocation_params.dir / argument.split("::", 1)[0]).resolve()
        if path.is_file():
            files.add(path)
        for pattern in config.getini("python_files"):
            files.update(path.rglob(pattern))
    names = {
        file: file.relative_to(root).as_posix() if file.is_relative_to(root) else str(file)
        for file in files
    }
    weights = {name: file_weight(name, file.read_text("utf-8")) for file, name in names.items()}
    shards = balanced_shards(weights, count)
    return {file: shards[name] for file, name in names.items()}


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--ci-shard-index", type=int, default=0)
    parser.addoption("--ci-shard-count", type=int, default=1)


def pytest_configure(config: pytest.Config) -> None:
    plan = config.stash[_PLAN] = plan_files(config)
    results = config.getoption("xmlpath", None)
    if results and not hasattr(config, "workerinput"):
        # ci_coverage.py checks that all jobs used one plan, so no file fell between them.
        record = json.dumps(sorted((str(file), shard) for file, shard in plan.items()))
        path = Path(results).with_name(PLAN_DIGEST)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(hashlib.sha256(record.encode()).hexdigest() + "\n", "utf-8")


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Skip a file that another shard runs, before it is imported."""
    shard = config.stash[_PLAN].get(collection_path.resolve())
    if shard is None or shard == config.getoption("--ci-shard-index"):
        return None
    return True


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Refuse a test that the plan does not know: every shard would run it."""
    plan = config.stash[_PLAN]
    unplanned = sorted({str(item.path) for item in items if item.path.resolve() not in plan})
    if unplanned:
        raise pytest.UsageError(f"No CI shard owns these test files: {unplanned}")
    # Start slow files first, so that no worker is left alone with one at the end.
    root = config.rootpath
    names = {item.path: item.path.relative_to(root).as_posix() for item in items}
    items.sort(key=lambda item: -SLOW_FILES.get(names[item.path], 0))
