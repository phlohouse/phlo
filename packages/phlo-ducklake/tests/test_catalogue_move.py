"""A lake's catalogue moves to another database and back, and the tables stay the same."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.interfaces import (
    CatalogueHome,
    CatalogueMoveError,
    FilesMoveError,
    HostedCatalogue,
    MovableCatalogueStore,
)
from phlo.exceptions import PhloConfigError
from phlo.storage.buckets import r2_place
from phlo.storage.files import Bucket
from pydantic import SecretStr

from phlo_ducklake import catalogue_move
from phlo_ducklake.catalogue_move import LakeCatalogueMove
from phlo_ducklake.connection import lake_attachment, lake_connection, secret_sql
from phlo_ducklake.copies import copy_settings, create_copy, drop_copy
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.settings import DuckLakeSettings

IN_BUCKET = {
    "ducklake_data_path": "s3://far/shop/",
    "ducklake_s3_access_key_id": "id",
    "ducklake_s3_secret_access_key": "key",
    "ducklake_s3_endpoint": "https://far.example.com",
}
IN_MOTHERDUCK = {**IN_BUCKET, "ducklake_catalog": "motherduck:shop"}
TO_SHOP = HostedCatalogue("motherduck", "shop", "the-token")
TRY = "try-20261226_0123456789ab"


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure:\n  container_backend: none\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _settings(root: Path, **chosen: str) -> DuckLakeSettings:
    settings = DuckLakeSettings(_project_root=root, **chosen)
    settings._lake_root = root
    settings.ducklake_extension_directory = str(Path.home() / ".duckdb" / "extensions")
    return settings


class _Elsewhere:
    """A DuckDB file in place of MotherDuck, which keeps its tables in the same types."""

    def __init__(self, settings: DuckLakeSettings) -> None:
        self.settings = settings.model_copy(update={"ducklake_catalog": "duckdb:there.duckdb"})

    def check(self) -> None:
        pass

    def make(self) -> None:
        with lake_connection(self.settings):
            pass

    def unmake(self) -> None:
        Path(self.settings.catalog()[1]).unlink(missing_ok=True)


def _fill(settings: DuckLakeSettings) -> None:
    with lake_connection(settings) as conn:
        for statement in (
            "CREATE SCHEMA lake.raw",
            "CREATE TABLE lake.raw.orders (id INTEGER, name VARCHAR)",
            "INSERT INTO lake.raw.orders VALUES (1, 'a'), (2, 'b')",
            "INSERT INTO lake.raw.orders SELECT range, 'z' FROM range(100, 5000)",
            "DELETE FROM lake.raw.orders WHERE id = 1",
            "UPDATE lake.raw.orders SET name = 'bb' WHERE id = 2",
            "ALTER TABLE lake.raw.orders ADD COLUMN paid BOOLEAN",
            "INSERT INTO lake.raw.orders VALUES (3, 'c', true)",
            "CREATE TABLE lake.raw.kinds AS SELECT TIMESTAMPTZ '2026-01-02 03:04:05+00' AS at, "
            "1.10::DECIMAL(9, 2) AS price, [1, 2] AS list, 'x'::BLOB AS bytes, {'a': 1} AS struct, "
            "uuid() AS key, DATE '2026-02-03' AS day",
            "COMMENT ON TABLE lake.raw.orders IS 'What was sold'",
            "CREATE VIEW lake.raw.count AS SELECT count(*) AS n FROM lake.raw.orders",
            # What was dropped can be brought back, and DuckLake keeps these rows itself.
            "CREATE TABLE lake.raw.gone AS SELECT * FROM lake.raw.kinds",
            "INSERT INTO lake.raw.gone (price, list) VALUES (2.5, [NULL, 3]), (-1, [])",
            "DELETE FROM lake.raw.gone WHERE price < 0",
            "DROP TABLE lake.raw.gone",
            "CREATE SCHEMA lake.old",
            "CREATE TABLE lake.old.big AS SELECT range AS id FROM range(1000)",
            "DELETE FROM lake.old.big WHERE id < 3",
            "DROP TABLE lake.old.big",
            "DROP SCHEMA lake.old",
        ):
            conn.execute(statement)


def _versions(settings: DuckLakeSettings) -> dict[object, object]:
    """Every row of every table at every version that a person can go back to, and more."""
    found: dict[object, object] = {}
    with lake_connection(settings, read_only=True) as conn:
        found["view"] = conn.execute("SELECT * FROM lake.raw.count").fetchall()
        found["comment"] = conn.execute(
            "SELECT comment FROM duckdb_tables() WHERE table_name = 'orders'"
        ).fetchall()
        for version in range(21):
            for table in ("raw.orders", "raw.kinds", "raw.gone", "old.big"):
                try:
                    rows = conn.execute(
                        f"SELECT * FROM lake.{table} AT (VERSION => {version}) ORDER BY ALL"
                    ).fetchall()
                except duckdb.Error:
                    rows = None
                found[version, table] = rows
    return found


def _seen(versions: dict[object, object], table: str) -> list[list[object]]:
    """The rows of a table at each version that has it."""
    return [
        rows
        for key, rows in versions.items()
        if isinstance(key, tuple) and key[1] == table and isinstance(rows, list)
    ]


def _in_postgres(root: Path) -> DuckLakeSettings:
    dsn = os.environ.get("PHLO_TEST_POSTGRES_DSN")
    if not dsn:
        # reason: needs a running PostgreSQL
        pytest.skip("set PHLO_TEST_POSTGRES_DSN to a disposable database")
    schema = f"lake_{uuid.uuid4().hex[:8]}"
    return _settings(root, ducklake_catalog=f"postgres:{dsn}", ducklake_metadata_schema=schema)


@pytest.mark.parametrize("own", [_settings, _in_postgres], ids=["sqlite", "postgres"])
def test_the_tables_and_their_history_are_the_same_there_and_back(
    tmp_path: Path, own: Callable[[Path], DuckLakeSettings]
) -> None:
    here = own(tmp_path)
    _fill(here)
    before = _versions(here)
    assert before[3, "raw.orders"] and before[3, "raw.orders"] != before[8, "raw.orders"]
    for gone in ("raw.gone", "old.big"):
        assert len({len(rows) for rows in _seen(before, gone)}) > 1

    there = _Elsewhere(here)
    move = LakeCatalogueMove(here, there)
    move.check()
    move.copy()
    assert move.try_tables() == 2
    assert _versions(there.settings) == before
    with lake_connection(there.settings) as conn:
        # Few rows stay in the catalogue, in the types of the new place.
        conn.execute("INSERT INTO lake.raw.kinds SELECT * FROM lake.raw.kinds")
        conn.execute("INSERT INTO lake.raw.orders VALUES (4, 'd', false)")
        conn.execute("CREATE TABLE lake.raw.later AS SELECT 1 AS one")
    after = _versions(there.settings)
    assert _versions(here) == before, "the old catalogue is as it was"

    back = LakeCatalogueMove(there.settings, catalogue_move._InProject(here))
    back.check()
    back.copy()
    assert back.try_tables() == 3
    back.finish()
    assert _versions(here) == after
    if own is _settings:
        assert len(list(here.lake_dir().glob("catalog.sqlite.before_*"))) >= 1


def test_what_was_at_the_target_comes_back_when_the_move_does_not_go_on(tmp_path: Path) -> None:
    here = _settings(tmp_path)
    _fill(here)
    there = _Elsewhere(here)
    LakeCatalogueMove(here, there).copy()
    with lake_connection(there.settings) as conn:
        conn.execute("DROP TABLE lake.raw.kinds")

    back = LakeCatalogueMove(there.settings, catalogue_move._InProject(here))
    back.copy()
    back.abandon()
    assert DuckLakeResource(here).list_table_names() == ["raw.kinds", "raw.orders"]
    assert not list(here.lake_dir().glob("*before_*"))


def test_an_open_try_keeps_the_catalogue_here(tmp_path: Path) -> None:
    here = _settings(tmp_path)
    _fill(here)
    create_copy(here, TRY, source="main")
    move = LakeCatalogueMove(here, _Elsewhere(here))
    with pytest.raises(CatalogueMoveError, match="private copy"):
        move.check()
    drop_copy(here, TRY)
    move.check()


def test_a_move_says_what_it_would_set_and_what_is_secret(tmp_path: Path) -> None:
    store = DuckLakeResource(_settings(tmp_path, **IN_BUCKET))
    assert isinstance(store, MovableCatalogueStore)
    assert [service.name for service in store.catalogue_services()] == [TO_SHOP.service]
    assert store.catalogue_home() is None
    move = store.plan_catalogue_move(TO_SHOP)
    assert (move.source, move.target) == (
        ".phlo/ducklake/catalog.sqlite",
        "the MotherDuck database shop",
    )
    assert {name: value for name, value in move.settings.items() if value} == {
        "DUCKLAKE_CATALOG": "motherduck:shop"
    }
    assert move.secrets == {"DUCKLAKE_MOTHERDUCK_TOKEN": "the-token"}
    assert "the-token" not in repr(TO_SHOP)


def test_the_way_back_takes_every_setting_out(tmp_path: Path) -> None:
    there = DuckLakeResource(
        _settings(tmp_path, **IN_MOTHERDUCK, ducklake_motherduck_token="the-token")
    )
    assert there.catalogue_home() == CatalogueHome(
        "motherduck", "shop", "the MotherDuck database shop"
    )
    move = there.plan_catalogue_move(None)
    assert move.target == ".phlo/ducklake/catalog.sqlite"
    assert not any(move.settings.values()) and not any(move.secrets.values())
    assert there.outside_backup() == "the MotherDuck database shop"


@pytest.mark.parametrize(
    ("chosen", "to", "why"),
    [
        ({}, TO_SHOP, "in a bucket"),
        (IN_BUCKET, None, "not in MotherDuck"),
        (IN_BUCKET, HostedCatalogue("elsewhere", "shop", "t"), "at elsewhere"),
        (IN_BUCKET, HostedCatalogue("motherduck", "My Shop", "t"), "small letters"),
        (IN_MOTHERDUCK, HostedCatalogue("motherduck", "other", "t"), "shop already"),
        (
            {"ducklake_data_path": "s3://far/", "ducklake_s3_credential_chain": "true"},
            TO_SHOP,
            "--keep-keys",
        ),
    ],
)
def test_a_move_that_cannot_be_made_says_why(
    tmp_path: Path, chosen: dict[str, str], to: HostedCatalogue | None, why: str
) -> None:
    with pytest.raises(CatalogueMoveError, match=why):
        DuckLakeResource(_settings(tmp_path, **chosen)).plan_catalogue_move(to)


def test_the_files_stay_while_motherduck_reads_them(tmp_path: Path) -> None:
    with pytest.raises(FilesMoveError, match="--back"):
        DuckLakeResource(_settings(tmp_path, **IN_MOTHERDUCK)).plan_files_move(None)


def test_duckdb_gets_the_token_as_a_setting_and_never_in_the_address(tmp_path: Path) -> None:
    settings = _settings(tmp_path, **IN_MOTHERDUCK)
    with pytest.raises(PhloConfigError, match="DUCKLAKE_MOTHERDUCK_TOKEN is not set"):
        lake_attachment(settings)
    settings.ducklake_motherduck_token = SecretStr("the-token")
    attachment = lake_attachment(settings)
    assert attachment.path == "ducklake:md:__ducklake_metadata_shop"
    assert attachment.settings == {
        "motherduck_token": "the-token",
        "motherduck_attach_mode": "single",
    }
    assert "motherduck" in attachment.extensions
    assert "the-token" not in repr(attachment)


def test_the_keys_of_the_bucket_are_kept_at_motherduck(tmp_path: Path) -> None:
    secret = _settings(tmp_path, **IN_BUCKET).object_store_secret()
    assert secret is not None
    sql = secret_sql("phlo_shop_files", secret, kept_in="motherduck")
    assert sql.startswith('CREATE OR REPLACE PERSISTENT SECRET "phlo_shop_files" IN motherduck (')
    assert "SCOPE 's3://far/shop/'" in sql


@pytest.mark.integration
@pytest.mark.skipif(
    not os.environ.get("MOTHERDUCK_TEST_TOKEN"),
    reason="needs a MotherDuck and an R2 account for tests",
)
def test_the_tables_are_the_same_in_motherduck(tmp_path: Path) -> None:
    mark = uuid.uuid4().hex[:8]
    place = r2_place(
        f"https://{os.environ['R2_TEST_ACCOUNT_ID']}.r2.cloudflarestorage.com/"
        f"{os.environ.get('R2_TEST_BUCKET') or 'phlo-test'}",
        f"catalogue-{mark}",
    )
    keys = (os.environ["R2_TEST_ACCESS_KEY_ID"], os.environ["R2_TEST_SECRET_ACCESS_KEY"])
    here = _settings(
        tmp_path,
        ducklake_data_path=place.url,
        ducklake_s3_endpoint=place.endpoint,
        ducklake_s3_region=place.region,
        ducklake_s3_access_key_id=keys[0],
        ducklake_s3_secret_access_key=keys[1],
    )
    to = HostedCatalogue("motherduck", f"phlo_test_{mark}", os.environ["MOTHERDUCK_TEST_TOKEN"])
    _fill(here)
    before = _versions(here)
    refused = HostedCatalogue("motherduck", to.database, "wrong")
    with pytest.raises(CatalogueMoveError, match="did not accept the token"):
        DuckLakeResource(here).plan_catalogue_move(refused).check()

    move = DuckLakeResource(here).plan_catalogue_move(to)
    there = move._after
    try:
        move.check()
        move.copy()
        assert move.try_tables() == 2
        assert _versions(there) == before
        with pytest.raises(CatalogueMoveError, match="Choose another name"):
            move.check()
        DuckLakeResource(there).plan_catalogue_move(to).check()
        _use(there, tmp_path)
        assert _read_by_motherduck(there) == 4905

        after = _versions(there)
        back = DuckLakeResource(there).plan_catalogue_move(None)
        back.check()
        back.copy()
        assert back.try_tables() == 2
        back.finish()
        assert _versions(here) == after
    finally:
        catalogue_move._InMotherDuck(there, share_files=False, there=True).unmake()
        bucket = Bucket(place.url, endpoint=place.endpoint, region=place.region, keys=keys)
        for name in bucket.files():
            bucket.remove(name)


def _use(there: DuckLakeSettings, folder: Path) -> None:
    """Write from several connections at once, and in a private copy."""
    store = DuckLakeResource(there)

    def append(number: int) -> None:
        path = folder / f"{number}.parquet"
        rows = {"id": [number], "name": ["new"], "paid": [True]}
        types = pa.schema([("id", pa.int32()), ("name", pa.string()), ("paid", pa.bool_())])
        pq.write_table(pa.table(rows, schema=types), path)
        store.append_parquet(table_name="raw.orders", data_path=path)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(append, (6001, 6002, 6003)))
    create_copy(there, TRY, source="main")
    with lake_connection(copy_settings(there, TRY)) as conn:
        conn.execute("DELETE FROM lake.raw.orders")
    drop_copy(there, TRY)


def _read_by_motherduck(there: DuckLakeSettings) -> int:
    name = there.catalog()[1]
    with catalogue_move._signed_in(there) as conn:
        conn.execute(f"ATTACH 'md:{name}'")
        [(rows,)] = conn.execute(f"SELECT count(*) FROM {name}.raw.orders").fetchall()
    return rows
