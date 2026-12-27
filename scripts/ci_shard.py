"""Pytest plugin that splits the test files over CI jobs.

Importing every test file costs a job minutes, more than half of the time some
jobs took, so a job skips the files of other jobs before importing them. Each
job works out the same split from the file names and their source alone.

The tests of one package stay together. A test that fails once another file of its
package is imported would otherwise pass here and fail at night.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
from pathlib import Path

import pytest

# Seconds spent in the slowest files on a CI runner, measured on 2026-12-22. They
# only balance the jobs: a file that is missing or out of date still runs once.
SLOW_FILES = {
    "packages/phlo-api/tests/test_asset_operations.py": 28,
    "packages/phlo-api/tests/test_v1_action_availability.py": 31,
    "packages/phlo-api/tests/test_v1_api.py": 18,
    "packages/phlo-api/tests/test_v1_jobs_read.py": 14,
    "packages/phlo-api/tests/test_v1_metrics.py": 24,
    "packages/phlo-api/tests/test_v1_notebooks_api.py": 33,
    "packages/phlo-api/tests/test_v1_upload_ingestion.py": 22,
    "packages/phlo-dagster/tests/test_adapter_assets.py": 8,
    "packages/phlo-dagster/tests/test_step_threads.py": 8,
    "packages/phlo-dagster/tests/test_tagged_materialize.py": 10,
    "packages/phlo-dbos/tests/test_cli.py": 70,
    "packages/phlo-dbos/tests/test_commands.py": 52,
    "packages/phlo-dbos/tests/test_engine.py": 12,
    "packages/phlo-dbos/tests/test_wap.py": 15,
    "packages/phlo-dbt/tests/test_adopt.py": 16,
    "packages/phlo-dbt/tests/test_private_runs.py": 4,
    "packages/phlo-dlt/tests/test_schema_change.py": 19,
    "packages/phlo-dlt/tests/test_schema_policy.py": 13,
    "packages/phlo-ducklake/tests/test_build_history.py": 36,
    "packages/phlo-ducklake/tests/test_copies.py": 19,
    "packages/phlo-ducklake/tests/test_resource.py": 25,
    "packages/phlo-files/tests/test_decorator.py": 23,
    "packages/phlo-files/tests/test_source.py": 24,
    "packages/phlo-iceberg/tests/test_history.py": 11,
    "packages/phlo-pandera/tests/test_cli_schema_generate_behaviour.py": 12,
    "tests/cli/test_cli_services_init.py": 14,
    "tests/cli/test_cli_services_start.py": 33,
    "tests/cli/test_cli_services_upgrade.py": 42,
    "tests/cli/test_service_file_overrides.py": 8,
    "tests/observability/test_observe_dagster_e2e.py": 16,
    "tests/operations/test_table_migration.py": 14,
    "tests/scripts/test_ci_evidence.py": 31,
    "tests/scripts/test_container_security.py": 10,
    "tests/scripts/test_quality_algorithms.py": 7,
    "tests/scripts/test_release_observatory_acceptance.py": 13,
    "tests/scripts/test_release_publish.py": 16,
    "tests/security/test_service_hardening.py": 12,
    "tests/tooling/test_generate_reference_docs.py": 14,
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
    return SLOW_FILES.get(name, 1 + 0.1 * len(_TEST.findall(source)))


def package_of(name: str) -> str:
    """Name what has to stay in one job: a package's tests, or a single other file."""
    parts = name.split("/")
    return "/".join(parts[:3]) if parts[0] == "packages" and len(parts) > 3 else name


_SKIPPED_DIRS = frozenset({".git", ".next", ".venv", "__pycache__", "dist", "node_modules"})


def plan_files(config: pytest.Config) -> dict[Path, int]:
    """Give every test file under the requested paths a shard."""
    count = config.getoption("--ci-shard-count")
    index = config.getoption("--ci-shard-index")
    if count < 1 or not 0 <= index < count:
        raise pytest.UsageError("CI shard index must be within a positive shard count")
    root = config.rootpath
    patterns = tuple(config.getini("python_files"))
    files: set[Path] = set()
    for argument in config.args:
        path = (config.invocation_params.dir / argument.split("::", 1)[0]).resolve()
        if path.is_file():
            files.add(path)
            continue
        if not path.is_dir():
            continue
        for current, dirs, names_in_dir in os.walk(path):
            dirs[:] = [d for d in dirs if d not in _SKIPPED_DIRS]
            current_path = Path(current)
            for filename in names_in_dir:
                if any(fnmatch.fnmatch(filename, pattern) for pattern in patterns):
                    files.add(current_path / filename)
    names = {
        file: file.relative_to(root).as_posix() if file.is_relative_to(root) else str(file)
        for file in files
    }
    weights: dict[str, float] = {}
    # In one order everywhere: each worker makes the plan itself, and a sum of fractions
    # depends on the order.
    for file, name in sorted(names.items(), key=lambda item: item[1]):
        unit = package_of(name)
        weights[unit] = weights.get(unit, 0) + file_weight(name, file.read_text("utf-8"))
    shards = balanced_shards(weights, count)
    return {file: shards[package_of(name)] for file, name in names.items()}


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
