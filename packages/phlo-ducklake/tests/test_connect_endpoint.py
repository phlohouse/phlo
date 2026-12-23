"""DuckLake as a phlo connect endpoint: the catalogue DuckDB attaches."""

from __future__ import annotations

from pathlib import Path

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


def test_other_stacks_have_no_ducklake(tmp_path: Path) -> None:
    context = ConnectContext(project_root=tmp_path, config={})
    assert DuckLakeConnectEndpoint().describe(context) is None


def test_a_lake_in_a_bucket_names_its_keys_but_never_prints_them(
    tmp_path: Path, monkeypatch
) -> None:
    from phlo.connect.clients import _duckdb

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
    snippet = _duckdb(endpoint, {}).snippet
    assert "do-not-print" not in snippet
    assert "SECRET '{{secret:DUCKLAKE_S3_SECRET_ACCESS_KEY}}'" in snippet
    assert "ENDPOINT 'abc.r2.cloudflarestorage.com'" in snippet
    assert "SCOPE 's3://my-bucket/lake/'" in snippet
    assert snippet.index("CREATE SECRET") < snippet.index("ATTACH")


def test_a_metadata_schema_reaches_the_duckdb_recipe(tmp_path: Path) -> None:
    from phlo.connect.clients import _duckdb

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
    snippet = _duckdb(endpoint, {}).snippet
    assert "METADATA_SCHEMA 'ducklake', READ_ONLY" in snippet


def test_a_lake_in_the_stacks_own_store_names_that_stores_secret(
    tmp_path: Path, monkeypatch
) -> None:
    from phlo.config.object_store import ObjectStoreAddressing, S3Access
    from phlo.connect.clients import _duckdb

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
    snippet = _duckdb(endpoint, {}).snippet
    assert "KEY_ID 'phloadmin'" in snippet
    assert "SECRET '{{secret:STORE_KEY}}'" in snippet
    assert "ENDPOINT 'localhost:8333'" in snippet
    assert "do-not-print" not in snippet

    # Asked from a container, the lake knows the store by its inside address; the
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
    snippet = _duckdb(endpoint, {"s3": store}).snippet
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
