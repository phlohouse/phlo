"""Tests for Airbyte connection asset registration and execution."""

from __future__ import annotations

import pytest
from phlo.exceptions import PhloConfigError
from phlo.helpers.testing import FakeRuntimeContext
from phlo.telemetry import rows_written

from phlo_airbyte.assets import (
    clear_airbyte_assets,
    get_airbyte_assets,
    phlo_airbyte_connection,
)


class FakeClient:
    def __init__(self, evidence: dict | None = None, error: Exception | None = None) -> None:
        self.evidence = evidence or {
            "job_id": "42",
            "connection_id": "conn-1",
            "status": "succeeded",
            "started_at": 1000,
            "ended_at": 2000,
            "elapsed_seconds": 1.5,
        }
        self.error = error
        self.ran: list[str] = []

    def run_sync(self, connection_id: str, **kwargs) -> dict:
        self.ran.append(connection_id)
        if self.error is not None:
            raise self.error
        return self.evidence


@pytest.fixture(autouse=True)
def _clean_registry():
    clear_airbyte_assets()
    yield
    clear_airbyte_assets()


def _runtime() -> FakeRuntimeContext:
    return FakeRuntimeContext(partition_key="2026-09-01", run_id="run-1")


def test_connection_asset_requires_tables_and_connection_id() -> None:
    with pytest.raises(PhloConfigError, match="connection_id"):
        phlo_airbyte_connection(connection_id="  ", tables=["t"], group="ingestion")
    with pytest.raises(PhloConfigError, match="output tables"):
        phlo_airbyte_connection(connection_id="conn-1", tables=[], group="ingestion")


def test_registered_asset_carries_airbyte_metadata() -> None:
    spec = phlo_airbyte_connection(
        connection_id="conn-1",
        tables=["bronze.users"],
        group="ingestion",
        name="users",
    )
    assert spec.key == "ingestion.users"
    assert spec.tags["provider"] == "airbyte"
    assert spec.metadata["airbyte_connection_id"] == "conn-1"
    assert spec.metadata["output_tables"] == ["bronze.users"]
    assert get_airbyte_assets() == [spec]


def test_asset_run_emits_job_evidence_metadata() -> None:
    client = FakeClient()
    spec = phlo_airbyte_connection(
        connection_id="conn-1",
        tables=["bronze.users"],
        group="ingestion",
        client_factory=lambda: client,
    )
    results = list(spec.run.fn(_runtime()))
    assert len(results) == 1
    metadata = results[0].metadata
    assert metadata["airbyte_job_id"] == "42"
    assert metadata["airbyte_connection_id"] == "conn-1"
    assert metadata["output_tables"] == ["bronze.users"]
    assert metadata["source_state"] == {"job_id": "42", "status": "succeeded"}
    assert client.ran == ["conn-1"]


def test_asset_run_reports_the_rows_airbyte_synced() -> None:
    client = FakeClient()
    client.evidence["rows_synced"] = 120
    spec = phlo_airbyte_connection(
        connection_id="conn-1",
        tables=["bronze.users"],
        group="ingestion",
        client_factory=lambda: client,
    )
    (result,) = spec.run.fn(_runtime())
    assert rows_written(result.metadata) == 120


def test_asset_run_fails_closed_on_sync_failure() -> None:
    client = FakeClient(error=RuntimeError("Airbyte sync ended with status 'failed'"))
    spec = phlo_airbyte_connection(
        connection_id="conn-1",
        tables=["bronze.users"],
        group="ingestion",
        client_factory=lambda: client,
    )
    with pytest.raises(RuntimeError, match="failed"):
        list(spec.run.fn(_runtime()))


def test_retention_applies_to_every_landed_table():
    spec = phlo_airbyte_connection(
        "conn-1", ["raw.a", "raw.b"], "raw", retention={"column": "ts", "keep": "14d"}
    )
    assert spec.metadata["phlo/retention"] == {
        "column": "ts",
        "keep": "14d",
        "tables": ["raw.a", "raw.b"],
    }


def test_no_retention_records_nothing():
    assert "phlo/retention" not in phlo_airbyte_connection("conn-1", ["raw.a"], "raw").metadata


def test_credentials_must_be_secret_references():
    with pytest.raises(PhloConfigError, match="client_id must be a secret reference"):
        phlo_airbyte_connection("conn-1", ["raw.a"], "raw", client_id="plain-id")


def test_a_missing_secret_names_how_to_set_it(tmp_path, monkeypatch):
    from phlo_airbyte.assets import client_from_references
    from phlo_airbyte.secrets import SecretLookup

    monkeypatch.delenv("AIRBYTE_CLIENT_ID", raising=False)
    with pytest.raises(PhloConfigError) as caught:
        client_from_references(lookup=SecretLookup(tmp_path))
    assert "AIRBYTE_CLIENT_ID is not set" in str(caught.value)
    assert "abctl local credentials" in str(caught.value)


def test_runs_sign_in_with_the_named_secrets(monkeypatch):
    from phlo_airbyte import assets

    seen = {}

    def fake_client(client_id, client_secret, **_):
        seen["refs"] = (client_id, client_secret)
        return FakeClient()

    monkeypatch.setattr(assets, "client_from_references", fake_client)
    spec = phlo_airbyte_connection(
        "conn-1",
        ["raw.a"],
        "raw",
        client_id="${SALES_AIRBYTE_ID}",
        client_secret="${SALES_AIRBYTE_SECRET}",
    )
    list(spec.run.fn(_runtime()))
    assert seen["refs"] == ("${SALES_AIRBYTE_ID}", "${SALES_AIRBYTE_SECRET}")
