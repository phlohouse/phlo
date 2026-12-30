"""The gcs provider fills the stack's object_store role and configures phlo's clients."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import yaml
from google.auth.exceptions import RefreshError, TransportError
from phlo.config.object_store import (
    ListableObjectStore,
    ObjectStoreClients,
    ObjectStoreUnreachable,
)
from phlo.plugins.discovery._service_definition import ServiceDefinition

from phlo_gcs.plugin import (
    GCSObjectStore,
    GCSResourceProvider,
    GCSServicePlugin,
    check_bucket,
    parse_list_page,
)
from phlo_gcs.settings import bucket_from_config

if TYPE_CHECKING:
    from pathlib import Path

KEY = {
    "type": "service_account",
    "project_id": "from-key",
    "client_email": "phlo@p.iam.gserviceaccount.com",
    "private_key": "not-a-real-private-key",
}


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, key: str | None = None, **block):
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "p",
                "object_store": {"provider": "gcs", "location": "gs://acme-lake/phlo", **block},
            }
        )
    )
    secrets_dir = tmp_path / ".phlo" / "secrets"
    secrets_dir.mkdir(parents=True)
    (secrets_dir / ".env").write_text(f"GCS_SERVICE_ACCOUNT_KEY='{key}'\n" if key else "")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for name in ("GCS_SERVICE_ACCOUNT_KEY", "GOOGLE_APPLICATION_CREDENTIALS"):
        monkeypatch.delenv(name, raising=False)


def test_the_service_runs_outside_the_stack() -> None:
    definition = ServiceDefinition.from_dict(GCSServicePlugin().service_definition, None)
    assert definition.external
    assert definition.image is None and not definition.compose
    assert definition.provides["object_store"]["protocol"] == "gs"
    assert definition.env_vars["GCS_SERVICE_ACCOUNT_KEY"]["generate"] is False


def test_the_capability_configures_phlos_clients(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, key=json.dumps(KEY, separators=(",", ":")))
    [spec] = GCSResourceProvider().get_object_stores()
    store = spec.provider
    assert spec.name == "gcs"
    assert isinstance(store, ObjectStoreClients) and isinstance(store, ListableObjectStore)
    assert store.addressing().root == "gs://acme-lake/phlo"

    properties = store.pyiceberg_properties()
    assert properties["py-io-impl"] == "pyiceberg.io.fsspec.FsspecFileIO"
    assert properties["gcs.oauth2.token"] == KEY
    assert "gcs.service.host" not in properties  # Google's own endpoint

    delta = json.loads(store.delta_storage_options()["google_service_account_key"])
    assert delta == KEY

    protocol, options = store.filesystem_options()
    assert protocol == "gcs"
    assert options == {"token": KEY, "project": "from-key"}


def test_an_emulator_without_credentials(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, endpoint="http://fakegcs:4443", credentials="none")
    store = GCSObjectStore()
    properties = store.pyiceberg_properties()
    assert properties["gcs.oauth2.token"] == "anon"
    assert properties["gcs.service.host"] == "http://fakegcs:4443"
    delta = json.loads(store.delta_storage_options()["google_service_account_key"])
    assert delta["disable_oauth"] is True
    assert delta["gcs_base_url"] == "http://fakegcs:4443"
    assert store.filesystem_options() == (
        "gcs",
        {"token": "anon", "endpoint_url": "http://fakegcs:4443"},
    )
    # Sling talks only to Google's endpoint, with a key file.
    assert store.to_sling_connection() == {}


def test_a_public_bucket_without_credentials_skips_signing(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, credentials="none")
    assert GCSObjectStore().delta_storage_options() == {"google_skip_signature": "true"}


def test_a_missing_key_is_named(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    with pytest.raises(ObjectStoreUnreachable, match="GCS_SERVICE_ACCOUNT_KEY not set"):
        GCSObjectStore().pyiceberg_properties()


def test_a_bad_key_is_named(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, key="not-json")
    with pytest.raises(ObjectStoreUnreachable, match="not JSON"):
        GCSObjectStore().check_access()


def test_a_stack_service_reads_the_mounted_key_file(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    key_file = tmp_path / "key.json"
    key_file.write_text(json.dumps(KEY))
    monkeypatch.setattr("phlo_gcs.plugin.KEY_FILE", str(key_file))
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(key_file))
    assert GCSObjectStore().pyiceberg_properties()["gcs.oauth2.token"] == KEY


def test_a_list_page_is_read_strictly() -> None:
    page = parse_list_page(
        {
            "items": [
                {
                    "name": "phlo/a.parquet",
                    "size": "12",
                    "updated": "2026-12-12T07:00:00.000Z",
                    "generation": 7,
                }
            ],
            "nextPageToken": "next",
        }
    )
    [item] = page.objects
    assert (item.key, item.size, item.version) == ("phlo/a.parquet", 12, "7")
    assert item.modified_at == datetime(2026, 12, 12, 7, tzinfo=UTC)
    assert page.next_token == "next"
    assert parse_list_page({}).objects == ()
    with pytest.raises(ValueError, match="has no size"):
        parse_list_page({"items": [{"name": "x"}]})
    with pytest.raises(ValueError, match="malformed page token"):
        parse_list_page({"items": [], "nextPageToken": ""})


def test_the_access_check_reports_an_unreachable_endpoint_as_a_warning() -> None:
    bucket = bucket_from_config(
        {
            "object_store": {
                "provider": "gcs",
                "location": "gs://b",
                "endpoint": "http://127.0.0.1:9",
                "credentials": "none",
            }
        }
    )
    with pytest.raises(ObjectStoreUnreachable, match="Could not reach") as raised:
        check_bucket(bucket, None)
    assert raised.value.local is False


class _FailingFilesystem:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def exists(self, path: str) -> bool:
        raise self.error


@pytest.mark.parametrize(
    ("error", "message", "local"),
    [
        (
            TransportError("down"),
            "token server",
            False,
        ),
        (
            RefreshError("invalid_grant"),
            "refused the project's credentials",
            True,
        ),
    ],
)
def test_the_access_check_names_token_failures(monkeypatch, error, message, local) -> None:
    bucket = bucket_from_config({"object_store": {"provider": "gcs", "location": "gs://b/p"}})
    monkeypatch.setattr("phlo_gcs.plugin.filesystem_for", lambda *_: _FailingFilesystem(error))
    with pytest.raises(ObjectStoreUnreachable, match=message) as raised:
        check_bucket(bucket, KEY)
    assert raised.value.local is local
