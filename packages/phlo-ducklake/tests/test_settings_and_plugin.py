"""DuckLake settings and capability registration."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest
from phlo.exceptions import PhloConfigError

from phlo_ducklake.catalog import DuckLakeCatalog
from phlo_ducklake.plugin import DuckLakeResourceProvider
from phlo_ducklake.resource import DuckLakeResource
from phlo_ducklake.schema import pandera_to_arrow
from phlo_ducklake.settings import DuckLakeSettings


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
    assert attachment is not None and attachment.secrets == () and attachment.locations == ()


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
    from phlo.config.object_store import ObjectStoreAddressing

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
