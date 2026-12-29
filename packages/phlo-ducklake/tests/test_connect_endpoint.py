"""DuckLake as a phlo connect endpoint: the catalogue DuckDB attaches."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import duckdb as duckdb_library
from phlo.connect import ConnectContext, ConnectCredential, ConnectEndpoint

from phlo_ducklake.connect import DuckLakeConnectEndpoint

DUCKLAKE = {"capabilities": {"defaults": {"table_store": "ducklake"}}}


def test_a_ducklake_project_offers_its_catalogue_file(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config=DUCKLAKE, display_root=tmp_path)
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == f"ducklake:sqlite:{tmp_path}/.phlo/ducklake/catalog.sqlite"
    assert endpoint.properties["data_path"] == f"{tmp_path}/.phlo/ducklake/data/"
    assert endpoint.credential.sign_in == "file"


def test_paths_are_relative_for_a_reader_elsewhere(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config=DUCKLAKE)
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == "ducklake:sqlite:.phlo/ducklake/catalog.sqlite"


def test_a_shared_catalogue_hides_its_password(tmp_path: Path) -> None:
    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={"DUCKLAKE_CATALOG": "postgres:host=db dbname=lake password=hunter2"},
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert "hunter2" not in endpoint.url
    assert "password=***" in endpoint.url


def test_a_shared_catalogue_url_hides_its_password(tmp_path: Path) -> None:
    env = {"DUCKLAKE_CATALOG": "postgres:postgresql://lake:hunter2@db:5432/lake"}
    context = ConnectContext(project_root=tmp_path, config=DUCKLAKE, env=env)
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == "ducklake:postgres:postgresql://lake:***@db:5432/lake"


def test_the_projects_own_catalogue_names_its_published_port_and_secret(tmp_path: Path) -> None:
    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={"DUCKLAKE_CATALOG": "postgres", "POSTGRES_USER": "me", "PG_PORT": "15432"},
        services={"postgres": {"ports": ["127.0.0.1:${PG_PORT:-5432}:5432"]}},
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == (
        "ducklake:postgres:postgresql://me:{{secret:POSTGRES_PASSWORD}}@localhost:15432/phlo"
    )
    assert endpoint.properties["metadata_schema"] == "ducklake"


def test_a_lake_on_disk_warns_about_the_computer_and_the_access_rules(tmp_path: Path) -> None:
    config = {**DUCKLAKE, "name": "My shop-2"}
    context = ConnectContext(project_root=tmp_path, config=config, display_root=tmp_path)
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert any("same computer" in warning for warning in endpoint.warnings)
    assert any("hidden columns" in warning for warning in endpoint.warnings)
    assert any("no tables yet" in hint for hint in endpoint.hints)
    assert endpoint.properties["connection_name"].startswith("phlo_my_shop_2_")
    assert duckdb_library.__version__.startswith(endpoint.properties["duckdb_version"])


def test_projects_with_names_alike_save_their_lakes_apart() -> None:
    def saved(name: str, port: str = "15432") -> str:
        context = ConnectContext(
            project_root=Path("/project"),
            config={**DUCKLAKE, "name": name},
            env={"DUCKLAKE_CATALOG": "postgres", "PG_PORT": port},
            services={"postgres": {"ports": ["127.0.0.1:${PG_PORT:-5432}:5432"]}},
        )
        endpoint = DuckLakeConnectEndpoint().describe(context)
        assert endpoint is not None
        return endpoint.properties["connection_name"]

    names = [saved("My shop-2"), saved("my_shop_2"), saved("shop"), saved("shop", port="15433")]
    assert len(set(names)) == len(names)
    # The bucket's keys are saved as `<name>_files`, which no lake's name can be.
    assert not saved("shop_files").endswith("_files")
    assert saved("shop") == saved("shop")


def test_a_lake_whose_folder_moved_says_which_tools_miss_it(tmp_path: Path) -> None:
    catalogue = tmp_path / ".phlo" / "ducklake" / "catalog.sqlite"
    catalogue.parent.mkdir(parents=True)
    context = ConnectContext(project_root=tmp_path, config=DUCKLAKE, display_root=tmp_path)
    for recorded, moved in (("/old/place/", True), (f"{catalogue.parent}/data/", False)):
        catalogue.unlink(missing_ok=True)
        connection = sqlite3.connect(catalogue)
        connection.execute("CREATE TABLE ducklake_metadata (key VARCHAR, value VARCHAR)")
        connection.execute("INSERT INTO ducklake_metadata VALUES ('data_path', ?)", (recorded,))
        connection.commit()
        connection.close()
        endpoint = DuckLakeConnectEndpoint().describe(context)
        assert endpoint is not None
        assert not endpoint.hints
        assert any(f"names {recorded}" in warning for warning in endpoint.warnings) is moved


def test_other_stacks_have_no_ducklake(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config={})
    assert DuckLakeConnectEndpoint().describe(context) is None


def test_a_lake_in_a_bucket_names_its_keys_but_never_prints_them(
    tmp_path: Path, monkeypatch
) -> None:
    from phlo.connect.ducklake import duckdb

    for name in ("S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(name, raising=False)
    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={
            "DUCKLAKE_DATA_PATH": "s3://my-bucket/lake",
            "DUCKLAKE_S3_ENDPOINT": "https://abc.r2.cloudflarestorage.com",
            "DUCKLAKE_S3_REGION": "auto",
            "DUCKLAKE_S3_ACCESS_KEY_ID": "AKID",
            "DUCKLAKE_S3_SECRET_ACCESS_KEY": "do-not-print",
        },
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.credential.sign_in == "access_key"
    assert endpoint.credential.user == "AKID"
    assert endpoint.credential.secret == "DUCKLAKE_S3_SECRET_ACCESS_KEY"
    assert endpoint.properties["s3_endpoint"] == "abc.r2.cloudflarestorage.com"
    assert "do-not-print" not in repr(endpoint)
    snippet = duckdb(endpoint, {}).snippet
    assert "do-not-print" not in snippet
    assert "SECRET '{{secret:DUCKLAKE_S3_SECRET_ACCESS_KEY}}'" in snippet
    assert "ENDPOINT 'abc.r2.cloudflarestorage.com'" in snippet
    assert "SCOPE 's3://my-bucket/lake/'" in snippet
    assert snippet.index("CREATE OR REPLACE SECRET") < snippet.index("ATTACH")


def test_a_metadata_schema_reaches_the_duckdb_recipe(tmp_path: Path) -> None:
    from phlo.connect.ducklake import duckdb

    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={
            "DUCKLAKE_CATALOG": "postgres:host=db dbname=lake",
            "DUCKLAKE_METADATA_SCHEMA": "ducklake",
        },
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.properties["metadata_schema"] == "ducklake"
    snippet = duckdb(endpoint, {}).snippet
    assert "METADATA_SCHEMA 'ducklake', READ_ONLY" in snippet


def test_a_lake_in_the_stacks_own_store_names_that_stores_secret(
    tmp_path: Path, monkeypatch
) -> None:
    from phlo.config.object_store import ObjectStoreAddressing, S3Access
    from phlo.connect.ducklake import duckdb

    class Store:
        def addressing(self) -> ObjectStoreAddressing:
            return ObjectStoreAddressing("s3://lake", "http://store:8333", "us-east-1", True)

        def s3_access(self) -> S3Access:
            return S3Access("http://localhost:8333", "phloadmin", "do-not-print", "STORE_KEY")

    monkeypatch.setattr("phlo.plugins.object_store.enabled_object_store", Store)
    endpoint = DuckLakeConnectEndpoint().describe(
        ConnectContext(project_root=tmp_path, config=DUCKLAKE)
    )
    assert endpoint is not None
    snippet = duckdb(endpoint, {}).snippet
    assert "KEY_ID 'phloadmin'" in snippet
    assert "SECRET '{{secret:STORE_KEY}}'" in snippet
    assert "ENDPOINT 'localhost:8333'" in snippet
    assert "do-not-print" not in snippet

    # Asked from a container, the lakehouse knows the store by its inside address; the
    # store's own endpoint is what a tool on the host can use.
    store = ConnectEndpoint(
        name="store",
        protocol="s3",
        title="Store",
        url="http://lake.example:18333",
        credential=ConnectCredential(
            sign_in="access_key", access="write", user="outside", secret="OUTSIDE_KEY"
        ),
    )
    snippet = duckdb(endpoint, {"s3": store}).snippet
    assert "KEY_ID 'outside'" in snippet
    assert "SECRET '{{secret:OUTSIDE_KEY}}'" in snippet
    assert "ENDPOINT 'lake.example:18333'" in snippet
    assert "localhost:8333" not in snippet


def test_a_catalogue_and_keys_kept_as_project_secrets_are_described(tmp_path: Path) -> None:
    secrets = tmp_path / ".phlo" / "secrets" / ".env"
    secrets.parent.mkdir(parents=True)
    secrets.write_text(
        "DUCKLAKE_CATALOG=postgres:postgresql://lake:hunter2@db:5432/lake\n"
        "DUCKLAKE_S3_ACCESS_KEY_ID=key-id\n"
        "DUCKLAKE_S3_SECRET_ACCESS_KEY=key-secret\n",
        encoding="utf-8",
    )
    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={"DUCKLAKE_CATALOG": "sqlite:old.sqlite", "DUCKLAKE_DATA_PATH": "s3://bucket/lake/"},
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == "ducklake:postgres:postgresql://lake:***@db:5432/lake"
    assert endpoint.credential.secret == "DUCKLAKE_S3_SECRET_ACCESS_KEY"
    assert "key-secret" not in repr(endpoint)


def test_a_lake_in_motherduck_is_opened_there_with_a_token_that_is_only_named(
    tmp_path: Path,
) -> None:
    from phlo.connect.ducklake import duckdb, jdbc, metabase, power_bi

    context = ConnectContext(
        project_root=tmp_path,
        config=DUCKLAKE,
        env={
            "DUCKLAKE_CATALOG": "motherduck:shop",
            "DUCKLAKE_MOTHERDUCK_TOKEN": "do-not-print",
            "DUCKLAKE_DATA_PATH": "s3://my-bucket/lake",
        },
    )
    endpoint = DuckLakeConnectEndpoint().describe(context)
    assert endpoint is not None
    assert endpoint.url == "ducklake:md:__ducklake_metadata_shop"
    token = "{{secret:DUCKLAKE_MOTHERDUCK_TOKEN}}"
    snippet = duckdb(endpoint, {}).snippet
    assert snippet.index(f"SET motherduck_token = '{token}'") < snippet.index("ATTACH")
    assert "jdbc:duckdb:md:shop;" in jdbc(endpoint, {}).snippet
    for recipe in (power_bi(endpoint, {}), metabase(endpoint, {}), jdbc(endpoint, {})):
        assert "do-not-print" not in repr(recipe)
        assert any("md:shop" in field.value for field in recipe.fields)
        assert "DUCKLAKE_MOTHERDUCK_TOKEN" in recipe.secrets()
        assert any("--keep-keys" in note for note in recipe.notes)
