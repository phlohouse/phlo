"""DuckLake settings and capability registration."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from phlo.config.object_store import ObjectStoreAddressing, S3Access
from phlo.exceptions import PhloConfigError

from phlo_ducklake.catalog import DuckLakeCatalog
from phlo_ducklake.plugin import DuckLakeResourceProvider
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.schema import pandera_to_arrow
from phlo_ducklake.settings import DuckLakeSettings

if TYPE_CHECKING:
    from pathlib import Path


def _settings(tmp_path: Path, **values: str) -> DuckLakeSettings:
    settings = DuckLakeSettings(_project_root=tmp_path, **values)
    settings._lake_root = tmp_path
    return settings


def test_defaults_keep_the_lake_in_the_project(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.catalog() == ("sqlite", str(tmp_path / ".phlo/ducklake/catalog.sqlite"))
    assert settings.data_path() == f"{tmp_path}/.phlo/ducklake/data/"
    assert settings.extensions() == ("ducklake", "sqlite")


def test_catalog_backends(tmp_path: Path) -> None:
    shared = _settings(tmp_path, ducklake_catalog="postgres:host=db dbname=lake")
    assert shared.attach_path() == "ducklake:postgres:host=db dbname=lake"
    assert shared.extensions() == ("ducklake", "postgres")
    relative = _settings(tmp_path, ducklake_catalog="duckdb:lake/meta.duckdb")
    assert relative.catalog() == ("duckdb", str(tmp_path / "lake/meta.duckdb"))
    with pytest.raises(PhloConfigError):
        _settings(tmp_path, ducklake_catalog="oracle:x").catalog()


@pytest.mark.parametrize(
    ("catalog", "outside"),
    [
        ("sqlite:lake/meta.sqlite", None),
        ("duckdb:lake/meta.duckdb", None),
        ("duckdb:/srv/meta.duckdb", "the duckdb file /srv/meta.duckdb"),
        ("postgres:host=localhost dbname=lake", None),
        (
            "postgres:host=db.example.com password=x dbname=lake",
            "the postgres database db.example.com",
        ),
        (
            "postgres:postgresql://me:p%40x@db.example.com:5432/lake",
            "the postgres database db.example.com",
        ),
        ("postgres:dbname=lake", "the postgres database"),
    ],
)
def test_a_catalogue_elsewhere_is_in_no_backup(
    tmp_path: Path, catalog: str, outside: str | None
) -> None:
    assert _settings(tmp_path, ducklake_catalog=catalog).outside_catalog() == outside


def test_provider_registers_table_store_catalog_and_scanner() -> None:
    provider = DuckLakeResourceProvider()
    assert [spec.name for spec in provider.get_table_stores()] == ["ducklake"]
    assert isinstance(provider.get_table_stores()[0].provider, DuckLakeResource)
    catalog = provider.get_catalogs()[0]
    assert catalog.name == "ducklake"
    assert catalog.support.supports_refs is False and catalog.support.supports_promote is False
    assert provider.get_table_stores()[0].support.supports_row_delete is True


def test_catalog_scanner_lists_tables(store: DuckLakeResource) -> None:
    store.ensure_table(table_name="raw.events", schema=pa.schema([pa.field("id", pa.int64())]))
    catalog = DuckLakeCatalog(store)
    assert catalog.list_tables() == {"raw": ["events"]}
    scanned = catalog.scan_all_tables()
    assert scanned["raw"][0]["schema"]["fields"] == [
        {"name": "id", "type": "int64", "required": False}
    ]
    assert catalog.current_snapshot() is not None


def test_pandera_schema_adds_metadata_columns() -> None:
    import pandera.pandas as pa_

    class Events(pa_.DataFrameModel):
        id: int
        name: str | None = pa_.Field(nullable=True)

    schema = pandera_to_arrow(Events)
    assert schema.field("id").type == pa.int64()
    assert schema.field("name").nullable is True
    assert "_phlo_row_id" in schema.names and "_dlt_id" in schema.names


def test_a_column_has_the_alias_of_its_field() -> None:
    from pandera.pandas import DataFrameModel, Field

    class Aliased(DataFrameModel):
        kind: str = Field(alias="class", nullable=True)

    schema = pandera_to_arrow(Aliased, add_metadata=False)

    assert [(field.name, field.nullable) for field in schema] == [("class", True)]


# -- Data in an S3-compatible bucket ---------------------------------------

R2 = "https://abc123.r2.cloudflarestorage.com"


@pytest.fixture
def no_ambient_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "S3_ACCESS_KEY_ID",
        "S3_SECRET_ACCESS_KEY",
        "DUCKLAKE_S3_ACCESS_KEY_ID",
        "DUCKLAKE_S3_SECRET_ACCESS_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_local_data_needs_no_secret(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.object_store_secret() is None
    assert settings.remote_data() is False
    attachment = DuckLakeResource(settings).engine_attachment("duckdb")
    assert attachment is not None and attachment.secrets == ()
    assert attachment.locations == (settings.data_path(),)


def test_r2_data_path_gets_a_scoped_s3_secret(tmp_path: Path, no_ambient_keys: None) -> None:
    settings = _settings(
        tmp_path,
        ducklake_data_path="s3://my-bucket/lake",
        ducklake_s3_access_key_id="key",
        ducklake_s3_secret_access_key="s3cr3t",
        ducklake_s3_endpoint=R2,
        ducklake_s3_region="auto",
    )
    secret = settings.object_store_secret()
    assert secret is not None and secret.kind == "s3"
    assert dict(secret.options) == {
        "key_id": "key",
        "secret": "s3cr3t",
        "region": "auto",
        "endpoint": "abc123.r2.cloudflarestorage.com",
        "use_ssl": True,
        "url_style": "path",
        "scope": "s3://my-bucket/lake/",
    }
    assert settings.extensions() == ("ducklake", "sqlite", "httpfs")
    attachment = DuckLakeResource(settings).engine_attachment("duckdb", read_only=True)
    assert attachment is not None
    assert attachment.secrets == (secret,)
    assert attachment.locations == ("s3://my-bucket/lake/",)
    # The secret key never shows in the settings' repr or in logs of the settings.
    assert "s3cr3t" not in repr(settings) and "s3cr3t" not in str(settings)


def test_secret_sql_registers_a_temporary_secret(tmp_path: Path, no_ambient_keys: None) -> None:
    from phlo_ducklake.connection import secret_sql

    settings = _settings(
        tmp_path,
        ducklake_data_path="s3://b/p/",
        ducklake_s3_access_key_id="key",
        ducklake_s3_secret_access_key="it's",
        ducklake_s3_endpoint="http://minio:9000",
        ducklake_s3_url_style="vhost",
    )
    secret = settings.object_store_secret()
    assert secret is not None
    assert secret_sql("phlo_lake_0", secret) == (
        "CREATE OR REPLACE TEMPORARY SECRET \"phlo_lake_0\" (TYPE s3, KEY_ID 'key', "
        "SECRET 'it''s', ENDPOINT 'minio:9000', USE_SSL false, URL_STYLE 'vhost', "
        "SCOPE 's3://b/p/')"
    )


def test_aws_bucket_without_endpoint_uses_defaults(tmp_path: Path, no_ambient_keys: None) -> None:
    settings = _settings(
        tmp_path,
        ducklake_data_path="s3://b/p/",
        ducklake_s3_access_key_id="key",
        ducklake_s3_secret_access_key="s",
    )
    secret = settings.object_store_secret()
    assert secret is not None
    assert set(secret.options) == {"key_id", "secret", "scope"}


def test_project_s3_secrets_are_used(
    tmp_path: Path, no_ambient_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "project-key")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "project-secret")
    secret = _settings(tmp_path, ducklake_data_path="s3://b/p/").object_store_secret()
    assert secret is not None
    assert secret.options["key_id"] == "project-key"
    assert secret.options["secret"] == "project-secret"


def test_a_half_set_key_pair_is_not_completed_from_elsewhere(
    tmp_path: Path, no_ambient_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "project-key")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "project-secret")
    settings = _settings(tmp_path, ducklake_data_path="s3://b/p/", ducklake_s3_access_key_id="key")
    with pytest.raises(PhloConfigError, match="DUCKLAKE_S3_SECRET_ACCESS_KEY is not set"):
        settings.object_store_secret()


def test_remote_data_without_keys_is_refused(tmp_path: Path, no_ambient_keys: None) -> None:
    settings = _settings(tmp_path, ducklake_data_path="s3://b/p/", ducklake_s3_access_key_id="key")
    with pytest.raises(PhloConfigError, match="DUCKLAKE_S3_SECRET_ACCESS_KEY is not set"):
        settings.object_store_secret()
    with pytest.raises(PhloConfigError):
        DuckLakeResource(settings).engine_attachment("duckdb")


def test_credential_chain_is_opt_in(tmp_path: Path, no_ambient_keys: None) -> None:
    secret = _settings(
        tmp_path,
        ducklake_data_path="s3://b/p/",
        ducklake_s3_credential_chain="true",
        ducklake_s3_region="eu-west-2",
    ).object_store_secret()
    assert secret is not None
    assert dict(secret.options) == {
        "provider": "credential_chain",
        "region": "eu-west-2",
        "scope": "s3://b/p/",
    }


def test_other_schemes_and_url_styles_are_refused(tmp_path: Path, no_ambient_keys: None) -> None:
    with pytest.raises(PhloConfigError, match="only s3://"):
        _settings(tmp_path, ducklake_data_path="gs://b/p/").object_store_secret()
    with pytest.raises(ValueError, match="path or vhost"):
        _settings(tmp_path, ducklake_s3_url_style="sideways")


def test_phlo_yaml_object_store_holds_the_lake_by_default(
    tmp_path: Path, no_ambient_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ObjectStoreAddressing(
        root="s3://acme/phlo", endpoint="http://rustfs:9000", region="eu-west-2", path_style=True
    )
    monkeypatch.setattr(DuckLakeSettings, "project_object_store", lambda self: store)
    settings = _settings(
        tmp_path, ducklake_s3_access_key_id="key", ducklake_s3_secret_access_key="s"
    )
    assert settings.data_path() == "s3://acme/phlo/ducklake/"
    secret = settings.object_store_secret()
    assert secret is not None
    assert secret.options["endpoint"] == "rustfs:9000"
    assert secret.options["use_ssl"] is False
    assert secret.options["region"] == "eu-west-2"
    assert secret.options["url_style"] == "path"
    # A data path in another bucket takes nothing from phlo.yaml's block.
    other = _settings(
        tmp_path,
        ducklake_data_path="s3://elsewhere/lake/",
        ducklake_s3_access_key_id="key",
        ducklake_s3_secret_access_key="s",
    ).object_store_secret()
    assert other is not None and "endpoint" not in other.options


# -- Data in the in-stack store phlo.yaml enables ---------------------------


class _InStackStore:
    """A store that runs with the stack, as phlo-minio, -rustfs and -seaweedfs provide one."""

    secret_key = "generated"

    def addressing(self) -> ObjectStoreAddressing:
        return ObjectStoreAddressing("s3://lake", "http://store:8333", "us-east-1", True)

    def s3_access(self) -> S3Access:
        return S3Access("http://localhost:18333", "phloadmin", self.secret_key, "STORE_SECRET_KEY")


@pytest.fixture
def in_stack_store(monkeypatch: pytest.MonkeyPatch, no_ambient_keys: None) -> _InStackStore:
    store = _InStackStore()
    monkeypatch.setattr("phlo.plugins.object_store.enabled_object_store", lambda: store)
    return store


def test_an_enabled_in_stack_store_holds_the_lake_with_no_settings(
    tmp_path: Path, in_stack_store: _InStackStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keys for the project's own bucket elsewhere must not be sent to this store.
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "project-key")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "project-secret")
    settings = _settings(tmp_path)
    assert settings.data_path() == "s3://lake/ducklake/"
    secret = settings.object_store_secret()
    assert secret is not None
    assert dict(secret.options) == {
        "key_id": "phloadmin",
        "secret": "generated",
        "region": "us-east-1",
        "endpoint": "localhost:18333",
        "use_ssl": False,
        "url_style": "path",
        "scope": "s3://lake/ducklake/",
    }


def test_a_store_without_its_key_is_refused_by_name(
    tmp_path: Path, in_stack_store: _InStackStore
) -> None:
    in_stack_store.secret_key = ""
    with pytest.raises(PhloConfigError, match="STORE_SECRET_KEY is not set"):
        _settings(tmp_path).object_store_secret()


@pytest.mark.parametrize(
    "elsewhere",
    [
        {"ducklake_data_path": "s3://other/lake/"},
        # The same bucket name at another endpoint is another bucket.
        {"ducklake_data_path": "s3://lake/x/", "ducklake_s3_endpoint": R2},
    ],
)
def test_the_stores_keys_stay_with_the_store(
    tmp_path: Path, in_stack_store: _InStackStore, elsewhere: dict[str, str]
) -> None:
    with pytest.raises(PhloConfigError, match="DUCKLAKE_S3_ACCESS_KEY_ID"):
        _settings(tmp_path, **elsewhere).object_store_secret()


def test_a_store_that_is_not_s3_or_hands_out_no_keys_is_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_ambient_keys: None
) -> None:
    class Cloud(_InStackStore):
        def addressing(self) -> ObjectStoreAddressing:
            return ObjectStoreAddressing("gs://lake", "", "", False, protocol="gs")

    for store in (Cloud(), object(), None):
        monkeypatch.setattr("phlo.plugins.object_store.enabled_object_store", lambda s=store: s)
        assert _settings(tmp_path).remote_data() is False


def test_enabling_a_store_over_data_on_disk_is_refused_until_it_is_settled(
    tmp_path: Path, in_stack_store: _InStackStore
) -> None:
    """The catalogue would look for the old files in the bucket and not find them."""
    data = tmp_path / ".phlo/ducklake/data/raw/events"
    data.mkdir(parents=True)
    DuckLakeResource(_settings(tmp_path)).engine_attachment("duckdb")  # no files yet: fine
    (data / "a.parquet").write_bytes(b"x")
    with pytest.raises(PhloConfigError, match="tables are in .*but phlo.yaml's object store"):
        DuckLakeResource(_settings(tmp_path)).engine_attachment("duckdb")
    # The files of a puddle this project moved away from belong to its own catalogue.
    moved = _settings(tmp_path, ducklake_catalog=f"sqlite:{tmp_path / 'new.sqlite'}")
    with pytest.raises(PhloConfigError, match="tables are in"):
        moved.refuse_data_left_on_disk()  # nothing says whose files these are
    (tmp_path / ".phlo/ducklake/catalog.sqlite").touch()
    moved.refuse_data_left_on_disk()
    with pytest.raises(PhloConfigError, match="tables are in"):
        _settings(tmp_path).refuse_data_left_on_disk()
    kept = _settings(tmp_path, ducklake_data_path=".phlo/ducklake/data")
    # The old files stay after a move, so the settings say where the lakehouse is from then on.
    path = DuckLakeResource(kept).plan_files_move(None).settings["DUCKLAKE_DATA_PATH"]
    assert path == _settings(tmp_path).data_path()
    _settings(tmp_path, ducklake_data_path=path).refuse_data_left_on_disk()
    attachment = DuckLakeResource(kept).engine_attachment("duckdb")
    assert attachment is not None and attachment.secrets == ()
