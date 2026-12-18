"""``type: bigquery`` connections: settings, Sling properties, SQLAlchemy engine and probe."""

from __future__ import annotations

import json
from typing import Any

import pytest
import sqlalchemy as sa
from phlo.capabilities.connection_types import Connection

from phlo_bigquery.connection import BigQueryConnectionType
from phlo_bigquery.plugin import BigQueryResourceProvider

KEY = {"type": "service_account", "project_id": "acme", "private_key": "PEM", "client_email": "e"}


def connection(**settings: Any) -> Connection:
    return Connection(name="analytics", type="bigquery", settings={"project": "acme", **settings})


def test_plugin_offers_the_type_and_no_resources() -> None:
    provider = BigQueryResourceProvider()
    (spec,) = provider.get_connection_types()
    assert spec.name == "bigquery"
    assert provider.get_resources() == []


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({}, "set one of key or key_file or application_default"),
        ({"key": json.dumps(KEY), "key_file": "/k"}, "set only one of"),
        ({"application_default": "yes"}, "application_default must be true"),
        ({"key": "not json"}, "key is not a service account key"),
        ({"key": json.dumps({"type": "authorized_user"})}, "key is not a service account key"),
        ({"key": "[]"}, "key is not a service account key"),
        ({"key": "null"}, "key is not a service account key"),
        ({"key": "1"}, "key is not a service account key"),
    ],
)
def test_check_refuses_bad_settings(settings: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError) as caught:
        BigQueryConnectionType().check(connection(**settings))
    assert str(caught.value).startswith(message)
    assert "PEM" not in str(caught.value)


def test_check_accepts_a_key_as_json_or_mapping_and_application_default() -> None:
    kind = BigQueryConnectionType()
    kind.check(connection(key=json.dumps(KEY)))
    kind.check(connection(key=KEY))
    kind.check(connection(application_default=True))


def test_sling_properties() -> None:
    kind = BigQueryConnectionType()
    props = kind.sling_connection(
        connection(key=json.dumps(KEY), dataset="raw", location="EU", bucket="stage")
    )
    assert json.loads(props.pop("gc_key_body")) == KEY
    assert props == {
        "type": "bigquery",
        "project": "acme",
        "dataset": "raw",
        "location": "EU",
        "gc_bucket": "stage",
    }
    assert kind.sling_connection(connection(key_file="/k"))["gc_key_file"] == "/k"
    assert kind.sling_connection(connection(application_default=True)) == {
        "type": "bigquery",
        "project": "acme",
    }


def test_engine_for_each_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, dict[str, Any]]] = []
    monkeypatch.setattr(sa, "create_engine", lambda url, **kw: calls.append((url, kw)) or "e")
    kind = BigQueryConnectionType()
    kind.sqlalchemy_engine(connection(key=json.dumps(KEY), dataset="raw", location="EU"))
    kind.sqlalchemy_engine(connection(key_file="/k"))
    kind.sqlalchemy_engine(connection(application_default=True))
    assert calls == [
        ("bigquery://acme/raw", {"location": "EU", "credentials_info": KEY}),
        ("bigquery://acme", {"credentials_path": "/k"}),
        ("bigquery://acme", {}),
    ]


def test_probe_runs_a_query(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    class Engine:
        def connect(self) -> Any:
            class Session:
                def __enter__(self) -> Any:
                    return self

                def __exit__(self, *exc: object) -> None:
                    return None

                def execute(self, statement: Any) -> Any:
                    ran.append(str(statement))
                    return type("R", (), {"one": lambda self: (1,)})()

            return Session()

        def dispose(self) -> None:
            ran.append("disposed")

    kind = BigQueryConnectionType()
    monkeypatch.setattr(kind, "sqlalchemy_engine", lambda _c: Engine())
    assert kind.probe(connection(key_file="/k", location="EU")) == "BigQuery project acme (EU)"
    assert ran == ["SELECT 1", "disposed"]
