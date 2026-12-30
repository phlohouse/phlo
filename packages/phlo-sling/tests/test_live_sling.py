"""Live test: Sling replicates into a fresh lakehouse.

Creates a project from the ``sling-replication`` template and proves both
ways of running Sling: the generated replication file with ``phlo sling
run``, and a ``@phlo.ingest.sling`` asset that copies a PostgreSQL table
into the lakehouse table store, readable through the query engine.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from phlo_testing.live import LiveProject, live_project

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.integration, pytest.mark.live]

USERS_ASSET = '''"""Replicate the CRM users table into the lakehouse."""

import phlo


@phlo.ingest.sling(
    stream_name="public.live_users",
    table_name="live_users",
    source_conn="PHLO_POSTGRES",
    group="crm",
    mode="full-refresh",
    primary_key="id",
    on_schema_change="evolve",
)
def replicate_users(context):
    return None
'''


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("sling", template="sling-replication", dev=True) as project:
        project.write("domains/users/ingest/users.py", USERS_ASSET)
        project.start(ready_timeout=900)
        project.psql(
            "create table public.live_users (id integer primary key, email text not null);"
            "insert into public.live_users values (1, 'a@example.com'), (2, 'b@example.com');"
        )
        yield project


def _lakehouse_count(project: LiveProject) -> str:
    result = project.phlo("trino", "--", "--execute", "select count(*) from iceberg.raw.live_users")
    return result.stdout.strip().strip('"')


def test_generated_replication_file_runs_as_written(project: LiveProject) -> None:
    project.phlo("sling", "run", "--replication", "replication/sling.yaml", timeout=600)
    assert project.psql("select id, name from public.events").strip() == "1|alpha"


def test_connections_cover_the_project_database_and_object_store(project: LiveProject) -> None:
    listed = project.phlo("sling", "connections", timeout=600).stdout
    assert "PHLO_POSTGRES" in listed
    assert "PHLO_S3" in listed


def test_replication_asset_lands_in_the_lakehouse(project: LiveProject) -> None:
    project.phlo("run", "--select", "*", timeout=900)
    assert _lakehouse_count(project) == "2"


def test_a_later_run_picks_up_new_source_rows(project: LiveProject) -> None:
    project.psql("insert into public.live_users values (3, 'c@example.com')")
    project.phlo("run", "--select", "*", timeout=900)
    assert _lakehouse_count(project) == "3"


def test_ad_hoc_replication_writes_to_the_object_store(project: LiveProject) -> None:
    result = project.phlo(
        "sling",
        "run",
        "--source",
        "PHLO_POSTGRES",
        "--stream",
        "public.live_users",
        "--target",
        "PHLO_S3",
        "--object",
        "stage/live/users.parquet",
        "--mode",
        "full-refresh",
        timeout=600,
    )
    assert "execution succeeded" in result.stdout + result.stderr
