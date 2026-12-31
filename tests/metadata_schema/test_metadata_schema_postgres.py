"""The metadata schema ledger against a real PostgreSQL server."""

from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg2
import pytest
from click.testing import CliRunner
from testcontainers.community.postgres import PostgresContainer

from phlo.metadata_schema.__main__ import main as metadata_schema_main
from phlo.metadata_schema.core import RUN_EVIDENCE
from phlo.metadata_schema.ledger import (
    LEDGER,
    MigrationRequired,
    SchemaComponent,
    SchemaStateError,
    Step,
    apply_pending,
    discover_components,
    ensure_current,
    reset_ensured_cache,
    schema_status,
)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    # In memory: these tests wait on short timeouts, which a slow disk would use up.
    with PostgresContainer("postgres:18-alpine", password="test").with_tmpfs_mount(
        "/var/lib/postgresql"
    ) as postgres:
        yield postgres.get_connection_url(driver=None)


@pytest.fixture
def dsn(server: str, request: pytest.FixtureRequest) -> Iterator[str]:
    """A fresh database per test on the shared server."""
    name = "t_" + request.node.name.lower().replace("[", "_").replace("]", "")[:50]
    admin = psycopg2.connect(server)
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute(f'DROP DATABASE IF EXISTS "{name}"')
        cursor.execute(f'CREATE DATABASE "{name}"')
    admin.close()
    reset_ensured_cache()
    yield server.rsplit("/", 1)[0] + "/" + name
    reset_ensured_cache()


def _rows(dsn: str, component: str) -> list[tuple]:
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(
            f"SELECT version, name, mode FROM {LEDGER} WHERE component = %s ORDER BY version",
            (component,),
        )
        return cursor.fetchall()


def _ready_column(cursor) -> bool:
    cursor.execute(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'widget' AND column_name = 'colour'"
    )
    return cursor.fetchone() is not None


WIDGETS = SchemaComponent(
    "test.widgets",
    (
        Step(1, "create", "CREATE TABLE IF NOT EXISTS widget (id int PRIMARY KEY)"),
        Step(
            2,
            "colour",
            "ALTER TABLE widget ADD COLUMN colour text NOT NULL DEFAULT 'red'",
            offline=True,
            ready=_ready_column,
        ),
    ),
)


def test_fresh_database_applies_every_step_and_records_it(dsn: str) -> None:
    with psycopg2.connect(dsn) as connection:
        outcomes = ensure_current(connection, RUN_EVIDENCE)
    assert [item["version"] for item in outcomes] == [1, 2, 3, 4, 5]
    assert [row[0] for row in _rows(dsn, RUN_EVIDENCE.name)] == [1, 2, 3, 4, 5]
    reset_ensured_cache()
    with psycopg2.connect(dsn) as connection:
        assert ensure_current(connection, RUN_EVIDENCE) == []


def test_a_fresh_database_adopts_offline_steps_its_first_step_already_satisfies(
    dsn: str,
) -> None:
    created_with_colour = SchemaComponent(
        "test.widgets",
        (
            Step(
                1,
                "create",
                "CREATE TABLE IF NOT EXISTS widget (id int PRIMARY KEY, colour text)",
            ),
            WIDGETS.steps[1],
        ),
    )
    with psycopg2.connect(dsn) as connection:
        ensure_current(connection, created_with_colour)
    assert _rows(dsn, "test.widgets") == [(1, "create", "applied"), (2, "colour", "adopted")]


def test_startup_refuses_a_pending_offline_step_and_apply_runs_it(dsn: str) -> None:
    first_release = SchemaComponent("test.widgets", WIDGETS.steps[:1])
    with psycopg2.connect(dsn) as connection:
        ensure_current(connection, first_release)
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO widget VALUES (1)")
        connection.commit()
    reset_ensured_cache()

    with psycopg2.connect(dsn) as connection:
        with pytest.raises(MigrationRequired, match="writers stopped"):
            ensure_current(connection, WIDGETS)
        [status] = schema_status(connection, [WIDGETS])
        assert status.state == "migration-required"
        assert status.offline_pending == (2,)

        apply_pending(connection, [WIDGETS])
        [status] = schema_status(connection, [WIDGETS])
        assert status.state == "current"
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, colour FROM widget")
            assert cursor.fetchall() == [(1, "red")]
    assert _rows(dsn, "test.widgets")[-1] == (2, "colour", "applied")


def test_a_database_from_a_newer_release_is_refused(dsn: str) -> None:
    with psycopg2.connect(dsn) as connection:
        ensure_current(connection, WIDGETS)
    reset_ensured_cache()
    older = SchemaComponent("test.widgets", WIDGETS.steps[:1])
    with psycopg2.connect(dsn) as connection, pytest.raises(SchemaStateError, match="newer"):
        ensure_current(connection, older)


def test_edited_sql_and_gaps_are_refused(dsn: str) -> None:
    with psycopg2.connect(dsn) as connection:
        ensure_current(connection, WIDGETS)
    reset_ensured_cache()
    edited = SchemaComponent(
        "test.widgets",
        (Step(1, "create", "CREATE TABLE IF NOT EXISTS widget (id bigint)"), WIDGETS.steps[1]),
    )
    with psycopg2.connect(dsn) as connection, pytest.raises(SchemaStateError, match="different"):
        ensure_current(connection, edited)
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {LEDGER} WHERE component = 'test.widgets' AND version = 1")
    reset_ensured_cache()
    with psycopg2.connect(dsn) as connection, pytest.raises(SchemaStateError, match="gaps"):
        ensure_current(connection, WIDGETS)


def test_a_failed_step_changes_nothing(dsn: str) -> None:
    broken = SchemaComponent(
        "test.broken",
        (
            Step(1, "create", "CREATE TABLE gadget (id int)"),
            Step(2, "bad", "ALTER TABLE missing ADD COLUMN x int"),
        ),
    )
    with psycopg2.connect(dsn) as connection, pytest.raises(psycopg2.Error):
        ensure_current(connection, broken)
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('gadget'), to_regclass(%s)", (LEDGER,))
        assert cursor.fetchone() == (None, None)


def test_concurrent_starts_apply_each_step_once(dsn: str) -> None:
    def start(_: int) -> None:
        connection = psycopg2.connect(dsn)
        try:
            # Each worker is its own "process": skip the per-process cache.
            reset_ensured_cache()
            ensure_current(connection, RUN_EVIDENCE)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=6) as workers:
        list(workers.map(start, range(12)))
    assert [row[0] for row in _rows(dsn, RUN_EVIDENCE.name)] == [1, 2, 3, 4, 5]


def test_autocommit_connections_still_migrate_in_one_transaction(dsn: str) -> None:
    connection = psycopg2.connect(dsn)
    connection.autocommit = True
    try:
        ensure_current(connection, WIDGETS)
        assert connection.autocommit is True
    finally:
        connection.close()
    assert [row[0] for row in _rows(dsn, "test.widgets")] == [1, 2]


def test_run_evidence_written_by_the_pre_ledger_runner_is_adopted_in_place(dsn: str) -> None:
    sql = Path(__import__("phlo").__file__).parent / "sql"
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        for name in (
            "002_create_run_evidence.sql",
            "003_reconcile_run_evidence.sql",
            "004_run_evidence_instrumentation.sql",
            "005_run_evidence_resource_identity.sql",
            "006_run_evidence_run_list_index.sql",
        ):
            cursor.execute((sql / name).read_text(encoding="utf-8"))
        cursor.execute(
            "ALTER TABLE phlo.run_evidence_schema_version ADD COLUMN IF NOT EXISTS checksum TEXT"
        )
        cursor.execute(
            "INSERT INTO phlo.pipeline_run "
            "(project_id, run_id, status, started_at, evidence_completeness) "
            "VALUES ('p', 'r', 'succeeded', now(), 'complete')"
        )
    with psycopg2.connect(dsn) as connection:
        ensure_current(connection, RUN_EVIDENCE)
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT run_id FROM phlo.pipeline_run")
        assert cursor.fetchall() == [("r",)]
    assert [row[0] for row in _rows(dsn, RUN_EVIDENCE.name)] == [1, 2, 3, 4, 5]


def test_module_check_and_apply_report_every_installed_component(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", dsn)
    runner = CliRunner()

    pending = runner.invoke(metadata_schema_main, ["--check", "--json"])
    assert pending.exit_code == 1, pending.output
    assert json.loads(pending.output)["state"] == "pending"

    refused = runner.invoke(metadata_schema_main, ["--apply", "--json"])
    assert refused.exit_code == 2

    applied = runner.invoke(metadata_schema_main, ["--apply", "--backup-confirmed", "--json"])
    assert applied.exit_code == 0, applied.output
    result = json.loads(applied.output)
    assert result["state"] == "current"
    installed = {component.name for component in discover_components()}
    assert {item["component"] for item in result["components"]} == installed

    current = runner.invoke(metadata_schema_main, ["--check", "--json"])
    assert current.exit_code == 0, current.output

    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(f"UPDATE {LEDGER} SET checksum = 'edited' WHERE version = 1")
    broken = runner.invoke(metadata_schema_main, ["--check", "--json"])
    assert broken.exit_code == 2


def test_new_databases_run_offline_steps_but_pre_ledger_ones_wait(dsn: str) -> None:
    existing = SchemaComponent(
        "test.widgets",
        WIDGETS.steps,
        existing=lambda cursor: (
            cursor.execute("SELECT to_regclass('widget')") or cursor.fetchone()[0] is not None
        ),
    )
    with psycopg2.connect(dsn) as connection:
        [status] = schema_status(connection, [existing])
        assert status.offline_pending == ()
        ensure_current(connection, existing)
    assert [row[0] for row in _rows(dsn, "test.widgets")] == [1, 2]

    # A database an older release created: the table exists, the ledger is empty.
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(f"DELETE FROM {LEDGER}")
        cursor.execute("ALTER TABLE widget DROP COLUMN colour")
    reset_ensured_cache()
    with psycopg2.connect(dsn) as connection:
        with pytest.raises(MigrationRequired):
            ensure_current(connection, existing)
        assert schema_status(connection, [existing])[0].offline_pending == (2,)


def test_api_tables_from_before_the_ledger_need_the_offline_environment_step(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_api import database
    from phlo_api.metadata_schema import API

    monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", dsn)
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        for step in API.steps[:4]:
            cursor.execute(step.sql)
        cursor.execute(
            "INSERT INTO phlo.incident (incident_id, env, asset_id, kind, title, status) "
            "VALUES ('kept', 'prod', 'orders', 'quality', 'Existing', 'open')"
        )
        cursor.execute("ALTER TABLE phlo.incident DROP CONSTRAINT incident_env_check")
        cursor.execute(
            "ALTER TABLE phlo.incident ADD CONSTRAINT incident_env_check "
            "CHECK (env IN ('prod', 'staging'))"
        )
    with pytest.raises(MigrationRequired, match="phlo-api migration 5"):
        database.initialize_database()

    runner = CliRunner()
    applied = runner.invoke(metadata_schema_main, ["--apply", "--backup-confirmed", "--json"])
    assert applied.exit_code == 0, applied.output
    database.initialize_database()
    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        # Any environment that the project names can be written about now.
        cursor.execute(
            "INSERT INTO phlo.problem (problem_id, env, kind, about, title, began_at, last_at) "
            "VALUES ('new', 'sandbox', 'report', 'new', 'New', now(), now())"
        )
        cursor.execute("SELECT to_regclass('phlo.incident'), to_regclass('phlo.api_command')")
        assert cursor.fetchone() == (None, "phlo.api_command")
    newest = API.steps[-1]
    assert _rows(dsn, "phlo-api")[-1] == (newest.version, newest.name, "applied")


def test_search_path_tables_an_earlier_release_put_in_public_are_kept(dsn: str) -> None:
    """Once phlo has created the ``phlo`` schema, a role named phlo resolves
    unqualified names there first. A table an earlier release created in public
    must stay the one in use, not be shadowed by a new empty table."""
    from phlo_postgres.metadata_schema import OPERATION_CONTROLS, SETTINGS

    from phlo.metadata_schema.core import COMPLIANCE_AUDIT, SERVICE_TOKEN_NONCES

    with psycopg2.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'phlo') "
            "THEN CREATE ROLE phlo LOGIN PASSWORD 'phlo'; END IF; END $$"
        )
        cursor.execute("GRANT ALL ON SCHEMA public TO phlo")
        cursor.execute("CREATE SCHEMA phlo AUTHORIZATION phlo")
        cursor.execute(
            "CREATE TABLE public.phlo_settings (scope TEXT NOT NULL, namespace TEXT NOT NULL, "
            "settings JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), "
            "PRIMARY KEY (scope, namespace))"
        )
        cursor.execute("INSERT INTO public.phlo_settings VALUES ('global', 'ui', '{}', now())")
        cursor.execute("ALTER TABLE public.phlo_settings OWNER TO phlo")
        cursor.execute(f"GRANT ALL ON DATABASE {dsn.rsplit('/', 1)[1]} TO phlo")
    host = dsn.split("@", 1)[1]
    as_phlo = f"postgresql://phlo:phlo@{host}"
    with psycopg2.connect(as_phlo) as connection:
        for component in (SETTINGS, OPERATION_CONTROLS, COMPLIANCE_AUDIT, SERVICE_TOKEN_NONCES):
            ensure_current(connection, component)
    with psycopg2.connect(as_phlo) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT to_regclass('phlo_settings') = 'public.phlo_settings'::regclass, count(*) "
            "FROM phlo_settings"
        )
        assert cursor.fetchone() == (True, 1)
        cursor.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'phlo' AND table_name = 'phlo_settings'"
        )
        assert cursor.fetchall() == []
        # Tables no earlier release created land in the role's own schema.
        cursor.execute(
            "SELECT to_regclass('phlo_api_operations') = 'phlo.phlo_api_operations'::regclass"
        )
        assert cursor.fetchone() == (True,)
