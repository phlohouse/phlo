"""HTTP contract for /api/v1/connect: endpoints and tool recipes, never secret values."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from phlo_api.api import v1_connect

COMPOSE = {"services": {"trino": {"ports": ["127.0.0.1:${TRINO_PORT:-10005}:8080"]}}}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "shop",
                "tls": {"enabled": True},
                "query_auth": {"enabled": True},
                "connect": {"reader": True},
            }
        )
    )
    phlo_dir = tmp_path / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True)
    (phlo_dir / "docker-compose.yml").write_text(yaml.safe_dump(COMPOSE))
    (phlo_dir / "secrets" / ".env").write_text("TRINO_READER_PASSWORD=never-sent\n")
    app = FastAPI()
    app.include_router(v1_connect.router, prefix="/api/v1")
    with TestClient(app) as test_client:
        yield test_client


def test_plan_lists_the_reader_and_recipes_without_secrets(client: TestClient) -> None:
    response = client.get("/api/v1/connect", params={"env": "prod"})
    assert response.status_code == 200, response.text
    assert "never-sent" not in response.text
    body = response.json()
    assert body["reader"] is True and body["query_auth"] is True
    trino = next(item for item in body["endpoints"] if item["protocol"] == "trino")
    assert trino["url"] == "https://localhost:10005"
    assert trino["credential"] == {
        "sign_in": "password",
        "access": "read",
        "user": "phlo-reader",
        "secret": "TRINO_READER_PASSWORD",
    }
    # The API cannot see where the project is on the reader's machine.
    assert trino["ca_file"] == ".phlo/certs/ca.crt"
    power_bi = next(item for item in body["clients"] if item["name"] == "powerbi")
    fields = {field["label"]: field["value"] for field in power_bi["recipe"]["fields"]}
    assert fields["Password"] == "<TRINO_READER_PASSWORD>"
    assert power_bi["recipe"]["secrets"] == ["TRINO_READER_PASSWORD"]


def test_only_the_env_selector_is_accepted(client: TestClient) -> None:
    from phlo_api.errors import PhloApiError

    with pytest.raises(PhloApiError):
        client.get("/api/v1/connect", params={"env": "prod", "x": "1"})
