"""Run selected required behavioral contracts and retain each suite's evidence.

Only the Iceberg suite needs the shared disposable MinIO and Nessie services;
API journeys own their service fixtures and can run in independent CI jobs.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
from threading import Lock

import httpx
from testcontainers.core.container import DockerContainer

GROUPS = (
    "all",
    "storage",
    "api-contracts",
    "api-query",
)

#: Measured with coverage by the PostgreSQL coverage job (Makefile
#: test-coverage-postgres), which also requires them to run without skips.
POSTGRES_COVERAGE_MODULES = (
    "packages/phlo-api/tests/test_continuity_api.py",
    "packages/phlo-api/tests/test_operation_controls_postgres.py",
    "packages/phlo-api/tests/test_run_report_postgres_recovery.py",
)


def ready(url: str) -> None:
    """Require a service to become healthy before testing it."""
    for _ in range(90):
        try:
            if httpx.get(url, timeout=2).is_success:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError(f"Required service did not start: {url}")


def select_suites(group: str) -> dict[str, list[str]]:
    """Select complete modules, retaining discovery for future API contracts."""
    suites = {
        "iceberg": ["packages/phlo-iceberg/tests/test_integration_iceberg.py"],
        "dagster": ["packages/phlo-dagster/tests/test_integration_dagster.py"],
        # Each test owns its processes and its PostgreSQL, and mostly waits for them.
        "dagster-lifecycle": [
            "packages/phlo-dagster/tests/test_code_server_lifecycle.py",
            "-n",
            "6",
            "--dist",
            "worksteal",
        ],
        "dbt-build": ["packages/phlo-dbt/tests/test_integration_dbt.py"],
        "dbt-full-refresh": [
            "packages/phlo-dbt/tests/test_asset_full_refresh.py",
            "-m",
            "integration",
        ],
        "api": [
            "packages/phlo-api/tests",
            "tests/integration/test_issue1035_data_product_journey.py",
            "tests/integration/test_issue1035_signed_branch_journey.py",
            "-m",
            "integration",
        ],
        "minio-migration": [
            "packages/phlo-minio/tests/test_minio_migration.py",
            "-m",
            "integration",
        ],
        # These are behavioral capability contracts, not integration-marked tests.
        "dbt-quality": ["packages/phlo-dbt/tests/test_quality_asset_checks.py"],
        "schema-generation": ["packages/phlo-pandera/tests/test_cli_004_schema_generate.py"],
        "schema-conversion": ["packages/phlo-iceberg/tests/test_schema_converter.py"],
        "ingestion": ["packages/phlo-dlt/tests/test_ingestion_decorator.py"],
    }
    if group == "all":
        return suites
    if group == "storage":
        return {name: args for name, args in suites.items() if name != "api"}
    api_groups = {
        # The data product and signed-branch journeys and the PostgreSQL modules run
        # once, in the PostgreSQL coverage job, not again here.
        "api-contracts": [
            "packages/phlo-api/tests",
            "--ignore=packages/phlo-api/tests/test_usage_trino_integration.py",
            *(f"--ignore={module}" for module in POSTGRES_COVERAGE_MODULES),
            "-m",
            "integration",
            # Modules own their containers and ports; loadscope keeps each
            # module intact while workers overlap their service startup, which is
            # waiting and not work: the preview module alone waits a minute for Trino.
            "-n",
            "4",
            "--dist",
            "loadscope",
        ],
        "api-query": [
            "packages/phlo-api/tests/test_usage_trino_integration.py",
            "-m",
            "integration",
        ],
    }
    if group not in api_groups:
        raise ValueError(f"Unknown integration group: {group!r}")
    return {group: api_groups[group]}


def run_suites(env: dict[str, str], suites: dict[str, list[str]]) -> int:
    """Attempt every selected contract and fail if any required suite fails."""
    if not suites:
        raise ValueError("At least one required suite must be selected")
    reports = Path("test-results/integration")
    reports.mkdir(parents=True, exist_ok=True)
    printing = Lock()

    def run(name: str) -> subprocess.CompletedProcess[str]:
        # Only Iceberg's tests share services, so nothing else waits for those to start.
        services = iceberg_services() if name == "iceberg" else nullcontext({})
        with services as addresses:
            result = subprocess.run(
                [
                    "uv",
                    "run",
                    "--locked",
                    "python",
                    "-m",
                    "pytest",
                    "-p",
                    "scripts.ci_required",
                    "-o",
                    "addopts=",
                    "--import-mode=importlib",
                    "--tb=short",
                    "--durations=20",
                    "--durations-min=1",
                    f"--junitxml={reports / name}.xml",
                    *suites[name],
                ],
                env={**env, **addresses},
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        with printing:
            print(f"::group::required contract / {name}\n{result.stdout}\n::endgroup::", flush=True)
        return result

    # Three suites mostly wait, for Dagster's daemon, for Trino and for their services, so they
    # start first and leave the processors to the others. Each suite is its own process.
    with ThreadPoolExecutor(max_workers=5) as pool:
        waiting = {"dagster-lifecycle", "api-query", "iceberg"}
        slowest_first = sorted(suites, key=lambda name: name not in waiting)
        results = list(pool.map(run, slowest_first))
    return int(any(result.returncode for result in results))


@contextmanager
def iceberg_services() -> Iterator[dict[str, str]]:
    """Provision host-accessible storage and catalogue, and say where they are."""
    with (
        DockerContainer("ghcr.io/phlohouse/phlo-minio:0.17.7")
        .with_env("MINIO_ROOT_USER", "localtest")
        .with_env("MINIO_ROOT_PASSWORD", "localpass123")
        .with_command("server /bitnami/minio/data")
        .with_exposed_ports(9000)
    ) as minio:
        endpoint = f"http://{minio.get_container_host_ip()}:{minio.get_exposed_port(9000)}"
        ready(endpoint + "/minio/health/ready")
        bucket = minio.exec(
            [
                "sh",
                "-c",
                "mc alias set test http://127.0.0.1:9000 localtest localpass123 >/dev/null "
                "&& mc mb test/lake",
            ]
        )
        if bucket.exit_code != 0:
            raise RuntimeError("Required lake bucket could not be created")
        with (
            DockerContainer("ghcr.io/projectnessie/nessie:0.108.3")
            .with_kwargs(network_mode="host")
            .with_env("NESSIE_VERSION_STORE_TYPE", "IN_MEMORY")
            .with_env("nessie.catalog.default-warehouse", "warehouse")
            .with_env("nessie.catalog.warehouses.warehouse.location", "s3://lake/warehouse")
            .with_env("nessie.catalog.service.s3.default-options.endpoint", endpoint)
            .with_env("nessie.catalog.service.s3.default-options.path-style-access", "true")
            .with_env("nessie.catalog.service.s3.default-options.region", "us-east-1")
            .with_env(
                "nessie.catalog.service.s3.default-options.access-key",
                "urn:nessie-secret:quarkus:nessie.catalog.secrets.access-key",
            )
            .with_env("nessie.catalog.secrets.access-key.name", "localtest")
            .with_env("nessie.catalog.secrets.access-key.secret", "localpass123")
        ):
            ready("http://localhost:19120/api/v2/config")
            yield {
                "MINIO_HOST": minio.get_container_host_ip(),
                "MINIO_API_PORT": str(minio.get_exposed_port(9000)),
                "MINIO_ROOT_USER": "localtest",
                "MINIO_ROOT_PASSWORD": "localpass123",
                "ICEBERG_CATALOG_URI": "http://localhost:19120/iceberg",
                "ICEBERG_S3_ENDPOINT": endpoint,
                "ICEBERG_S3_ACCESS_KEY": "localtest",
                "ICEBERG_S3_SECRET_KEY": "localpass123",
                "ICEBERG_WAREHOUSE_PATH": "warehouse",
            }


def main(argv: list[str] | None = None) -> int:
    """Run the required groups side by side."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS, action="append")
    args = parser.parse_args(argv)
    suites = {}
    for group in args.group or ["all"]:
        suites.update(select_suites(group))
    return run_suites(dict(os.environ, PHLO_CI_REQUIRED="true"), suites)


if __name__ == "__main__":
    raise SystemExit(main())
