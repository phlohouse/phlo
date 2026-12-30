"""DuckDB query engine: attaches table stores, runs SQL, and writes dbt profiles."""

from __future__ import annotations

import contextlib
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import duckdb
import pytest
from phlo.cache_folders import is_cache
from phlo.capabilities.interfaces import (
    EngineAttachment,
    EngineFilesystem,
    EngineSecret,
    RefQueryCatalogManager,
    RelationColumnsEngine,
    SessionQueryEngine,
)
from phlo.exceptions import PhloConfigError

from phlo_duckdb import engine
from phlo_duckdb.engine import (
    DuckDBEngine,
    attach_sql,
    load_extensions,
    open_connection,
    setup_statements,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


def test_attach_sql_quotes_values_and_skips_false_options() -> None:
    sql = attach_sql(
        EngineAttachment(
            alias='my"lake',
            path="ducklake:sqlite:/tmp/it's.sqlite",
            options={"data_path": "/data/", "read_only": False, "override_data_path": True},
        )
    )
    assert sql == (
        "ATTACH 'ducklake:sqlite:/tmp/it''s.sqlite' AS \"my\"\"lake\" "
        "(DATA_PATH '/data/', OVERRIDE_DATA_PATH)"
    )


def test_query_resolves_tables_without_the_catalog(attachment: EngineAttachment) -> None:
    rows = DuckDBEngine().query("SELECT id, name FROM raw.events ORDER BY id")
    assert rows.columns == ["id", "name"]
    assert rows.column_types == ["INTEGER", "VARCHAR"]
    assert rows.rows == [(1, "a"), (2, "b"), (3, "c")]
    assert DuckDBEngine().query("SELECT count(*) FROM lake.raw.events").rows == [(3,)]


def test_is_nan_and_execute(attachment: EngineAttachment) -> None:
    db = DuckDBEngine()
    assert db.execute(f"SELECT count(*) FROM events WHERE {db.is_nan('score')}", schema="raw") == [
        (1,)
    ]
    assert db.execute("INSERT INTO raw.events VALUES (4, 'd', 4.0)") == [(1,)]
    assert db.query("SELECT max(id) FROM raw.events").rows == [(4,)]


def test_query_opens_the_store_read_only(attachment: EngineAttachment) -> None:
    with pytest.raises(Exception, match="read-only"):
        DuckDBEngine().query("INSERT INTO raw.events VALUES (9, 'z', 0)")


def test_preview_pages(attachment: EngineAttachment) -> None:
    page = DuckDBEngine().preview("events", limit=2, schema="raw")
    assert page.columns == ["id", "name", "score"]
    assert [row["id"] for row in page.rows] == [1, 2]
    assert page.has_more is True
    last = DuckDBEngine().preview("raw.events", limit=2, offset=2)
    assert [row["id"] for row in last.rows] == [3]
    assert last.has_more is False


def test_dbt_profile_output_attaches_the_store(attachment: EngineAttachment) -> None:
    output = DuckDBEngine().dbt_profile_output(schema="analytics")
    assert output["type"] == "duckdb"
    assert output["path"] == ":memory:"
    assert output["database"] == "lake"
    assert output["schema"] == "analytics"
    assert output["threads"] == 1
    assert output["settings"]["TimeZone"] == "UTC"
    # read_only=False is dropped rather than rendered.
    assert output["attach"] == [{"path": attachment.path, "alias": "lake"}]


def test_engine_session_setup_sql_opens_the_store(attachment: EngineAttachment) -> None:
    """Another DuckDB process running the session's setup SQL sees the same tables."""
    import duckdb

    db = DuckDBEngine()
    assert isinstance(db, SessionQueryEngine)
    session = db.engine_session()
    assert session.dialect == "duckdb"
    assert session.catalog == "lake"
    assert session.endpoint is None
    conn = duckdb.connect()
    try:
        for statement in session.setup_sql:
            conn.execute(statement)
        assert conn.execute("SELECT count(*) FROM raw.events").fetchall() == [(3,)]
    finally:
        conn.close()


def test_setup_statements_register_secrets_before_attaching() -> None:
    statements = setup_statements(
        EngineAttachment(
            alias="lake",
            path="ducklake:postgres:dbname=lake",
            extensions=("ducklake", "postgres"),
            secrets=(EngineSecret(kind="s3", options={"key_id": "k", "secret": "it's"}),),
            schema="raw",
        ),
        extension_directory="/ext",
    )
    assert statements == (
        "SET extension_directory = '/ext'",
        'INSTALL "ducklake"',
        'LOAD "ducklake"',
        'INSTALL "postgres"',
        'LOAD "postgres"',
        'INSTALL "icu"',
        'LOAD "icu"',
        "CREATE OR REPLACE TEMPORARY SECRET \"phlo_lake_0\" (TYPE s3, KEY_ID 'k', SECRET 'it''s')",
        "ATTACH 'ducklake:postgres:dbname=lake' AS \"lake\"",
        'USE "lake"."raw"',
    )


class _Resolution:
    def __init__(self, provider: Any, name: str) -> None:
        self.provider = provider
        self.name = name


def test_table_store_that_cannot_attach_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.capabilities as capabilities

    class IcebergLike:
        def engine_attachment(self, engine: str, *, read_only: bool = False) -> None:
            return None

    monkeypatch.setattr(
        capabilities, "resolve_capability", lambda *a, **k: _Resolution(IcebergLike(), "iceberg")
    )
    with pytest.raises(PhloConfigError, match="'iceberg' table store cannot be attached"):
        engine.table_store_attachment(read_only=True)


def test_a_branch_the_store_cannot_attach_is_refused_and_not_read_from_the_live_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import phlo.capabilities as capabilities

    class IcebergLike:
        def engine_attachment(
            self, engine: str, *, read_only: bool = False, ref: str | None = None
        ) -> EngineAttachment | None:
            return None if ref else EngineAttachment(alias="iceberg", path=":memory:")

    monkeypatch.setattr(
        capabilities, "resolve_capability", lambda *a, **k: _Resolution(IcebergLike(), "iceberg")
    )
    staged = DuckDBEngine().for_ref("pipeline-run-1")
    with pytest.raises(PhloConfigError, match="cannot read 'pipeline-run-1' of the 'iceberg'"):
        staged.query("SELECT 1")


def test_missing_table_store_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.application.discovery as discovery
    import phlo.capabilities as capabilities

    monkeypatch.setattr(capabilities, "resolve_capability", lambda *a, **k: None)
    monkeypatch.setattr(discovery, "discover_capabilities", lambda *a, **k: None)
    with pytest.raises(PhloConfigError, match="no table store"):
        engine.table_store_attachment(read_only=True)


def test_read_only_store_explains_it_cannot_be_written(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.capabilities as capabilities

    class ReadOnlyStore:
        def engine_attachment(self, engine: str, *, read_only: bool = False) -> Any:
            return EngineAttachment(alias="iceberg", path="warehouse") if read_only else None

    monkeypatch.setattr(
        capabilities, "resolve_capability", lambda *a, **k: _Resolution(ReadOnlyStore(), "iceberg")
    )
    assert engine.table_store_attachment(read_only=True).alias == "iceberg"
    with pytest.raises(PhloConfigError, match="reads the 'iceberg' table store but cannot write"):
        engine.table_store_attachment(read_only=False)


def test_secret_sql_registers_a_temporary_secret() -> None:
    sql = engine.secret_sql(
        "phlo_iceberg_0",
        EngineSecret(
            kind="s3",
            options={"key_id": "k", "secret": "it's", "use_ssl": False, "region": None},
        ),
    )
    assert sql == (
        'CREATE OR REPLACE TEMPORARY SECRET "phlo_iceberg_0" '
        "(TYPE s3, KEY_ID 'k', SECRET 'it''s', USE_SSL false)"
    )


def test_connection_registers_secrets_before_attaching(tmp_path: Any) -> None:
    import duckdb

    path = tmp_path / "store.duckdb"
    duckdb.connect(str(path)).close()
    attachment = EngineAttachment(
        alias="store",
        path=str(path),
        secrets=(EngineSecret(kind="s3", options={"key_id": "k", "secret": "s"}),),
    )
    conn = engine.open_connection(attachment, extension_directory=str(tmp_path / "ext"))
    try:
        names = [row[0] for row in conn.execute("SELECT name FROM duckdb_secrets()").fetchall()]
        assert names == ["phlo_store_0"]
        assert conn.execute("SELECT current_database()").fetchall() == [("store",)]
    finally:
        conn.close()


def test_files_outside_s3_are_read_through_a_registered_filesystem(tmp_path: Any) -> None:
    """A store reached over another protocol is read with its provider's fsspec filesystem."""
    import duckdb
    import fsspec

    memory = fsspec.filesystem("memory")
    with memory.open("/lake/events.csv", "w") as handle:
        handle.write("id\n1\n2\n")
    path = tmp_path / "store.duckdb"
    duckdb.connect(str(path)).close()
    attachment = EngineAttachment(
        alias="store",
        path=str(path),
        filesystems=(EngineFilesystem(protocol="memory", options={}),),
    )
    conn = engine.open_connection(attachment, extension_directory=str(tmp_path / "ext"))
    try:
        assert conn.execute("SELECT count(*) FROM 'memory://lake/events.csv'").fetchall() == [(2,)]
    finally:
        conn.close()
        memory.rm("/lake", recursive=True)


def test_a_python_filesystem_cannot_be_handed_to_another_process() -> None:
    attachment = EngineAttachment(
        alias="iceberg",
        path="warehouse",
        filesystems=(EngineFilesystem(protocol="gcs", options={"token": "anon"}),),
    )
    with pytest.raises(PhloConfigError, match=r"Python filesystem \(gcs\)"):
        setup_statements(attachment, extension_directory="/ext")


def test_dbt_profile_lists_the_filesystems(
    attachment: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    with_filesystem = EngineAttachment(
        alias=attachment.alias,
        path=attachment.path,
        filesystems=(EngineFilesystem(protocol="gcs", options={"token": "anon"}),),
    )
    monkeypatch.setattr(engine, "table_store_attachment", lambda **_: with_filesystem)
    output = DuckDBEngine().dbt_profile_output(schema="analytics")
    assert output["filesystems"] == [{"fs": "gcs", "token": "anon"}]


def test_with_tls_duckdb_trusts_the_stacks_ca_bundle(tmp_path, monkeypatch) -> None:
    ca = tmp_path / "ca.crt"
    ca.write_text("ca")
    (tmp_path / "ca-bundle.crt").write_text("ca and public roots")
    monkeypatch.setattr("phlo.config.tls.ca_file", lambda: str(ca))
    statements = setup_statements(
        EngineAttachment(alias="lake", path="warehouse", extensions=("iceberg",)),
        extension_directory="/ext",
    )
    assert statements[5:8] == (
        'INSTALL "httpfs"',
        'LOAD "httpfs"',
        f"SET ca_cert_file = '{tmp_path / 'ca-bundle.crt'}'",
    )
    # Before the catalogue is attached over HTTPS.
    assert statements.index(statements[7]) < statements.index("ATTACH 'warehouse' AS \"lake\"")


def test_without_tls_duckdb_keeps_its_own_ca_list(monkeypatch) -> None:
    monkeypatch.setattr("phlo.config.tls.ca_file", lambda: None)
    statements = setup_statements(
        EngineAttachment(alias="lake", path="warehouse", extensions=("iceberg",)),
        extension_directory="/ext",
    )
    assert not any("ca_cert_file" in statement for statement in statements)


def test_dbt_profile_keeps_credentials_out_of_the_file(monkeypatch) -> None:
    """dbt's profile lives in the project; its secrets are env_var() references."""
    from phlo_duckdb.engine import dbt_secret

    monkeypatch.delenv("PHLO_DUCKDB_SECRET_0_SECRET", raising=False)
    secret = EngineSecret(
        kind="s3",
        options={
            "key_id": "AKID",
            "secret": "do-not-write",
            "endpoint": "abc.r2.cloudflarestorage.com",
            "use_ssl": True,
            "scope": "s3://b/lake/",
        },
    )
    entry = dbt_secret(0, secret)
    assert entry == {
        "type": "s3",
        "key_id": "{{ env_var('PHLO_DUCKDB_SECRET_0_KEY_ID') }}",
        "secret": "{{ env_var('PHLO_DUCKDB_SECRET_0_SECRET') }}",
        "endpoint": "abc.r2.cloudflarestorage.com",
        "use_ssl": True,
        "scope": "s3://b/lake/",
    }
    import os

    # The dbt process phlo starts next inherits the values.
    assert os.environ["PHLO_DUCKDB_SECRET_0_SECRET"] == "do-not-write"
    monkeypatch.delenv("PHLO_DUCKDB_SECRET_0_SECRET")
    monkeypatch.delenv("PHLO_DUCKDB_SECRET_0_KEY_ID")


def test_dbt_profile_keeps_a_catalogue_password_out_of_the_file(monkeypatch) -> None:
    """A Postgres catalogue's connection string goes to dbt through the environment."""
    from phlo_duckdb.engine import dbt_attach_path

    plain = EngineAttachment(alias="lake", path="ducklake:sqlite:/lake/catalog.sqlite")
    assert dbt_attach_path(plain) == "ducklake:sqlite:/lake/catalog.sqlite"
    secret = EngineAttachment(
        alias="lake",
        path="ducklake:postgres:host=db dbname=lake password=hunter2",
        path_is_secret=True,
    )
    monkeypatch.delenv("PHLO_DUCKDB_ATTACH_LAKE_PATH", raising=False)
    assert dbt_attach_path(secret) == "{{ env_var('PHLO_DUCKDB_ATTACH_LAKE_PATH') }}"
    import os

    assert os.environ["PHLO_DUCKDB_ATTACH_LAKE_PATH"] == secret.path
    monkeypatch.delenv("PHLO_DUCKDB_ATTACH_LAKE_PATH")


REF = "try-events-1-20261222120000"


def _copy(attachment: EngineAttachment) -> None:
    import duckdb

    with duckdb.connect(str(Path(attachment.path).with_name(f"{REF}.duckdb"))) as conn:
        conn.execute("CREATE SCHEMA raw")
        conn.execute("CREATE TABLE raw.events (id INTEGER, note VARCHAR)")
        conn.execute("CREATE VIEW raw.ids AS SELECT id FROM raw.events")


def test_a_private_copy_is_read_next_to_the_live_tables(attachment: EngineAttachment) -> None:
    _copy(attachment)
    db = DuckDBEngine()
    assert isinstance(db, RefQueryCatalogManager) and isinstance(db, RelationColumnsEngine)

    catalog = db.provision_ref_query_catalog(REF)

    both = f'SELECT (SELECT count(*) FROM lake.raw.events), count(*) FROM "{catalog}".raw.events'
    assert db.query(both).rows == [(3, 0)]
    assert db.relation_columns(catalog, "raw", "events") == [("id", "INTEGER"), ("note", "VARCHAR")]
    assert db.relation_columns(catalog, "RAW", "IDS") == [("id", "INTEGER")]
    assert [name for name, _ in db.relation_columns("lake", "raw", "events")] == [
        "id",
        "name",
        "score",
    ]
    assert db.relation_columns(catalog, "raw", "nope") == []

    db.drop_ref_query_catalog(REF)
    with pytest.raises(Exception, match=catalog):
        db.query(f'SELECT * FROM "{catalog}".raw.events')


def test_an_engine_on_a_private_copy_reads_it_under_the_live_name(
    attachment: EngineAttachment,
) -> None:
    _copy(attachment)
    db = DuckDBEngine()
    copy = db.for_ref(REF)
    for table in ("raw.events", "lake.raw.events"):
        assert copy.query(f"SELECT count(*) FROM {table}").rows == [(0,)]
        assert copy.execute(f"SELECT count(*) FROM {table}") == [(0,)]
        assert db.query(f"SELECT count(*) FROM {table}").rows == [(3,)]
    assert copy.preview("raw.events", limit=5).columns == ["id", "note"]


def test_only_copies_phlo_made_get_a_catalog(attachment: EngineAttachment) -> None:
    db = DuckDBEngine()
    for manage in (db.provision_ref_query_catalog, db.drop_ref_query_catalog):
        with pytest.raises(ValueError, match="phlo made"):
            manage("main")


def test_dbt_builds_a_private_copy_with_only_the_copy_attached(
    attachment: EngineAttachment,
) -> None:
    output = DuckDBEngine().dbt_profile_output(schema="raw", ref=REF)
    (attached,) = output["attach"]
    assert attached["alias"] == output["database"] == "lake"
    assert attached["path"].endswith(f"{REF}.duckdb")


def test_a_session_on_a_private_copy_attaches_only_the_copy(attachment: EngineAttachment) -> None:
    session = DuckDBEngine().engine_session(ref=REF)
    setup = "\n".join(session.setup_sql)
    assert session.catalog == "lake"
    assert f'{REF}.duckdb\' AS "lake"' in setup
    assert attachment.path not in setup


def test_a_store_that_does_not_answer_does_not_show_its_password() -> None:
    class Refused:
        def execute(self, statement: str) -> None:
            raise duckdb.IOException(f"Unable to connect: {statement}")

    store = EngineAttachment(alias="lake", path="ducklake:postgres:postgresql://me:hunter2@db/lake")
    with pytest.raises(duckdb.IOException, match="db/lake") as caught:
        engine.attach(cast("duckdb.DuckDBPyConnection", Refused()), store)
    assert "hunter2" not in str(caught.value)


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Start with no idle DuckDB and record each one that is started."""
    created: list[str] = []
    real = engine.start_duckdb

    def start(attachment: EngineAttachment, directory: str) -> duckdb.DuckDBPyConnection:
        created.append(directory)
        return real(attachment, directory)

    monkeypatch.setattr(engine, "_idle", {})
    monkeypatch.setattr(engine, "start_duckdb", start)
    yield created
    for idle in engine._idle.values():
        for conn in idle:
            conn.close()


def test_reads_share_a_duckdb_and_see_new_rows(
    attachment: EngineAttachment, started: list[str]
) -> None:
    db = DuckDBEngine()
    assert db.query("SELECT count(*) FROM raw.events").rows == [(3,)]
    db.execute("INSERT INTO raw.events VALUES (4, 'd', 4.0)")
    started.clear()
    assert db.query("SELECT count(*) FROM raw.events").rows == [(4,)]
    assert len(db.preview("raw.events", limit=10).rows) == 4
    assert db.relation_columns("lake", "raw", "events")[0] == ("id", "INTEGER")
    assert started == []
    [[conn]] = engine._idle.values()
    assert conn.execute(
        "SELECT count(*) FROM duckdb_databases() WHERE NOT internal"
    ).fetchall() == [(1,)]


@pytest.mark.parametrize(
    "sql",
    [
        "SET threads = 1",
        "CREATE TABLE memory.main.left_behind (n INTEGER)",
        "ATTACH ':memory:' AS left_behind",
        "SELECT 1; SET threads = 1",
        "SELECT * FROM missing",
    ],
)
def test_a_duckdb_that_ran_more_than_selects_is_closed(
    attachment: EngineAttachment, started: list[str], sql: str
) -> None:
    with contextlib.suppress(duckdb.Error):
        DuckDBEngine().query(sql)
    assert [conn for idle in engine._idle.values() for conn in idle] == []


def test_a_failing_read_reports_its_own_error(
    attachment: EngineAttachment, started: list[str]
) -> None:
    with pytest.raises(duckdb.ParserException):
        DuckDBEngine().query("SELEC 1")


def test_every_use_of_the_store_takes_its_turn(
    attachment: EngineAttachment, started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    turns: list[str] = []

    @contextlib.contextmanager
    def turn() -> Iterator[None]:
        turns.append("start")
        yield
        turns.append("end")

    fake = engine.table_store_attachment
    monkeypatch.setattr(
        engine, "table_store_attachment", lambda **kwargs: replace(fake(**kwargs), turn=turn)
    )
    db = DuckDBEngine()
    db.query("SELECT 1")
    db.execute("SELECT 1")
    assert turns == ["start", "end"] * 2


def test_extensions_that_duckdb_installed_itself_stay_out_of_backups(tmp_path) -> None:
    class Connection:
        """Loads at once, as DuckDB does when it installs an extension by itself."""

        def execute(self, sql: str):
            if sql.startswith("LOAD"):
                (tmp_path / "v2").mkdir()
            return SimpleNamespace(fetchall=lambda: [(str(tmp_path),)])

    load_extensions(cast(Any, Connection()), ("ducklake",))
    assert is_cache(tmp_path)


def test_settings_are_given_before_the_attach_and_kept_out_of_dbts_file(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "lake.duckdb"
    duckdb.connect(str(path)).close()
    # Any setting will do here. The first real one is the token of a hosted catalogue.
    attachment = EngineAttachment(
        alias="lake", path=str(path), settings={"http_proxy": "it's here"}
    )
    asked = "SELECT current_setting('http_proxy')"
    with open_connection(attachment, extension_directory=str(tmp_path)) as conn:
        assert conn.execute(asked).fetchall() == [("it's here",)]
    statements = setup_statements(attachment, extension_directory=str(tmp_path))
    [given] = [index for index, sql in enumerate(statements) if "http_proxy" in sql]
    assert given < next(index for index, sql in enumerate(statements) if sql.startswith("ATTACH"))

    monkeypatch.setattr(engine, "table_store_attachment", lambda **_: attachment)
    output = DuckDBEngine().dbt_profile_output(schema="raw")
    assert "it's here" not in repr(output)
    [plugin] = output["plugins"]
    assert plugin["config"]["before_attach"] == {
        "http_proxy": "{{ env_var('PHLO_DUCKDB_SETTING_HTTP_PROXY') }}"
    }
    plugins = pytest.importorskip("dbt.adapters.duckdb.plugins")
    given_by_dbt = {"before_attach": {"http_proxy": os.environ["PHLO_DUCKDB_SETTING_HTTP_PROXY"]}}
    with duckdb.connect() as conn:
        plugins.BasePlugin.create(plugin["module"], config=given_by_dbt).configure_connection(conn)
        assert conn.execute(asked).fetchall() == [("it's here",)]


def test_a_duckdb_is_not_reused_with_another_token(
    attachment: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = "SELECT current_setting('http_proxy')"
    for token in ("one", "two"):
        given = replace(attachment, settings={"http_proxy": token})
        monkeypatch.setattr(engine, "table_store_attachment", lambda given=given, **_: given)
        assert DuckDBEngine().query(asked).rows == [(token,)]
