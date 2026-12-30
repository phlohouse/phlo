"""The s3 provider fills the stack's object_store role and the object_store capability."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from phlo.config.secrets import MissingSecretError
from phlo.plugins.discovery._service_definition import ServiceDefinition

from phlo_s3.plugin import S3ObjectStore, S3ResourceProvider, S3ServicePlugin

if TYPE_CHECKING:
    from pathlib import Path


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **secrets: str) -> None:
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "p",
                "object_store": {
                    "provider": "s3",
                    "location": "s3://acme-lake/phlo",
                    "region": "eu-west-2",
                },
            }
        )
    )
    secrets_dir = tmp_path / ".phlo" / "secrets"
    secrets_dir.mkdir(parents=True)
    (secrets_dir / ".env").write_text("".join(f"{k}={v}\n" for k, v in secrets.items()))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for name in ("S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "PHLO_OBJECT_STORE_ROOT"):
        monkeypatch.delenv(name, raising=False)


def test_the_service_runs_outside_the_stack_and_reads_its_credentials_from_secrets() -> None:
    definition = ServiceDefinition.from_dict(S3ServicePlugin().service_definition, None)
    assert definition.external
    assert definition.image is None and not definition.compose
    role = definition.provides["object_store"]
    assert role["protocol"] == "s3"
    assert role["secret_key"].startswith("${S3_SECRET_ACCESS_KEY:?")
    assert definition.env_vars["S3_SECRET_ACCESS_KEY"]["generate"] is False


def test_the_service_computes_the_rest_of_the_role_from_phlo_yaml() -> None:
    config = {"object_store": {"provider": "s3", "location": "s3://b", "region": "eu-west-1"}}
    values = S3ServicePlugin().generate_provides(config)
    assert values["object_store"]["root"] == "s3://b"
    assert values["object_store"]["endpoint"] == "https://s3.eu-west-1.amazonaws.com"


def test_the_capability_reads_the_bucket_from_the_project(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch, S3_ACCESS_KEY_ID="AK", S3_SECRET_ACCESS_KEY="SK")
    [spec] = S3ResourceProvider().get_object_stores()
    assert spec.name == "s3"
    addressing = spec.provider.addressing()
    assert addressing.root == "s3://acme-lake/phlo"
    assert addressing.path_style is False
    connection = spec.provider.to_sling_connection()
    assert connection["bucket"] == "acme-lake"
    assert (connection["access_key_id"], connection["secret_access_key"]) == ("AK", "SK")


def test_sling_needs_the_bucket_credentials(tmp_path, monkeypatch) -> None:
    _project(tmp_path, monkeypatch)
    with pytest.raises(MissingSecretError):
        S3ObjectStore().to_sling_connection()


def test_the_access_check_names_a_missing_secret(tmp_path, monkeypatch) -> None:
    from phlo.config.object_store import ObjectStoreUnreachable

    _project(tmp_path, monkeypatch, S3_ACCESS_KEY_ID="AK")
    with pytest.raises(ObjectStoreUnreachable, match="S3_SECRET_ACCESS_KEY not set") as raised:
        S3ObjectStore().check_access()
    assert raised.value.fix == "Run phlo secrets set S3_SECRET_ACCESS_KEY."


def test_the_access_check_reports_an_unreachable_endpoint_as_a_warning() -> None:
    from phlo.config.object_store import ObjectStoreUnreachable

    from phlo_s3.plugin import check_bucket
    from phlo_s3.settings import bucket_from_config

    bucket = bucket_from_config(
        {"object_store": {"provider": "s3", "location": "s3://b", "endpoint": "http://127.0.0.1:9"}}
    )
    with pytest.raises(ObjectStoreUnreachable, match="Could not reach") as raised:
        check_bucket(bucket, "AK", "SK")
    assert raised.value.local is False
