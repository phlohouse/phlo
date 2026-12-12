"""Tests the nessie catalog CLI: backend selection and behavior when the
catalog endpoint is unreachable."""

import socket
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from phlo.config.secrets import MissingSecretError

from phlo_nessie import cli_catalog
from phlo_nessie import catalog_backend


def test_pyiceberg_catalog_config_resolves_unreachable_minio_endpoint(
    tmp_path, monkeypatch
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env.local").write_text("MINIO_API_PORT=19001\nMINIO_ROOT_PASSWORD=generated\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MINIO_API_PORT", raising=False)
    monkeypatch.delenv("ICEBERG_S3_SECRET_KEY", raising=False)
    monkeypatch.delenv("ICEBERG_S3_ENDPOINT", raising=False)
    monkeypatch.delenv("S3_ENDPOINT", raising=False)

    def raise_unresolvable(_host: str) -> str:
        raise socket.gaierror()

    monkeypatch.setattr("phlo.config.network.socket.gethostbyname", raise_unresolvable)

    config = catalog_backend._pyiceberg_catalog_config("main")

    assert config["s3.endpoint"] == "http://localhost:19001"
    # Host-side commands use the project's generated object-store credential.
    assert config["s3.secret-access-key"] == "generated"


def test_pyiceberg_catalog_config_fails_closed_without_a_credential(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ICEBERG_S3_SECRET_KEY", raising=False)
    monkeypatch.delenv("MINIO_ROOT_PASSWORD", raising=False)

    with pytest.raises(MissingSecretError, match="ICEBERG_S3_SECRET_KEY"):
        catalog_backend._pyiceberg_catalog_config("main")


def test_pyiceberg_catalog_config_uses_nessie_warehouse_identifier(monkeypatch) -> None:
    monkeypatch.setenv("ICEBERG_WAREHOUSE_PATH", "s3://other-lake/other-warehouse")
    monkeypatch.setenv("ICEBERG_S3_SECRET_KEY", "configured")

    config = catalog_backend._pyiceberg_catalog_config("main")

    assert config["warehouse"] == "warehouse"


def test_pyiceberg_catalog_config_takes_a_non_s3_providers_properties(
    tmp_path, monkeypatch
) -> None:
    from phlo.config.object_store import ObjectStoreAddressing

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ICEBERG_S3_SECRET_KEY", raising=False)
    store = ObjectStoreAddressing(
        root="gs://lake/phlo", endpoint="", region="", path_style=False, protocol="gs"
    )
    clients = SimpleNamespace(pyiceberg_properties=lambda: {"gcs.project-id": "p"})
    monkeypatch.setattr(catalog_backend, "object_store_addressing", lambda: store)
    monkeypatch.setattr(catalog_backend, "object_store_clients", lambda _store: clients)

    config = catalog_backend._pyiceberg_catalog_config("dev")

    # No S3 credential is needed or asked for.
    assert config["uri"].endswith("/dev")
    assert config["warehouse"] == "warehouse"
    assert config["gcs.project-id"] == "p"
    assert not any(key.startswith("s3.") for key in config)


def test_get_iceberg_catalog_loads_catalog_backend(monkeypatch) -> None:
    mock_catalog = MagicMock()
    mock_loader = MagicMock(return_value=mock_catalog)

    monkeypatch.setattr(catalog_backend, "load_pyiceberg_catalog", mock_loader)

    result = cli_catalog._get_iceberg_catalog(ref="dev")

    mock_loader.assert_called_once_with(ref="dev")
    assert result is mock_catalog


def test_get_iceberg_catalog_raises_clear_error_when_backend_missing(monkeypatch) -> None:
    original_import = __import__

    def raising_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "phlo_nessie.catalog_backend":
            raise ImportError("missing backend")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr("builtins.__import__", raising_import)

    with pytest.raises(RuntimeError, match="Iceberg catalog support is not installed"):
        cli_catalog._get_iceberg_catalog()


def test_value_or_call_supports_property_and_method_values() -> None:
    assert cli_catalog._value_or_call(2) == 2
    assert cli_catalog._value_or_call(lambda: 2) == 2


def test_schema_field_display_current_pyiceberg() -> None:
    field = SimpleNamespace(name="id", field_type="long", required=True)
    optional = SimpleNamespace(name="nickname", field_type="string", required=False)

    assert cli_catalog._schema_field_display(field) == ("id", "long", "✓")
    assert cli_catalog._schema_field_display(optional) == ("nickname", "string", "")


def test_schema_field_display_legacy_type_marker() -> None:
    optional_type = SimpleNamespace(is_optional=True)
    required_type = SimpleNamespace(is_optional=False)

    optional = SimpleNamespace(name="name", type=optional_type)
    required = SimpleNamespace(name="name", type=required_type)

    assert cli_catalog._schema_field_display(optional) == ("name", str(optional_type), "")
    assert cli_catalog._schema_field_display(required) == ("name", str(required_type), "✓")
