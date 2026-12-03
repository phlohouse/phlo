"""Sling stages privately, Phlo applies pii and on_schema_change, then commits."""

from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.catalog.sql import SqlCatalog

from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.ingest_policies import REDACTED, SchemaChangeError
from phlo_iceberg.resource import IcebergResource
from phlo_sling.decorator import (
    clear_sling_assets,
    get_sling_assets,
    phlo_sling_replication,
)
from phlo_sling.registry import SLING_INGESTION_SUPPORT

KEY = "k" * 64


@pytest.fixture
def lakehouse(tmp_path, monkeypatch):
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "ingestion", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr("phlo_sling.staged.resolve_table_store", lambda runtime: IcebergResource())
    monkeypatch.setattr("phlo_sling.staged.resolve_pii_key", lambda: KEY.encode())
    clear_sling_assets()
    yield catalog
    clear_sling_assets()
    catalog.engine.dispose()


class FakeSling:
    """Stands in for the Sling binary: writes ROWS as parquet to the requested target."""

    rows: list[dict] = []
    last_kwargs: dict = {}

    def __init__(self, **kwargs):
        FakeSling.last_kwargs = kwargs

    def run(self):
        target = FakeSling.last_kwargs["tgt_object"].removeprefix("file://")
        pq.write_table(pa.Table.from_pylist(FakeSling.rows), Path(target))


@pytest.fixture(autouse=True)
def fake_sling(monkeypatch):
    import sling

    monkeypatch.setattr(sling, "Sling", FakeSling)
    monkeypatch.setattr("phlo_sling.connections.apply_sling_connection_env", lambda: None)


def _register(**policy):
    @phlo_sling_replication(
        stream_name="public.customers",
        table_name="customers",
        source_conn="PHLO_POSTGRES",
        group="raw",
        mode="incremental",
        update_key="customer_id",
        primary_key="customer_id",
        target_conn="PHLO_ICEBERG",
        **policy,
    )
    def customers(runtime):
        return None

    return get_sling_assets()[0]


def _run(spec):
    runtime = SimpleNamespace(
        run_id="r",
        partition_key="2026-12-01",
        tags={"phlo/ref": "main"},
        resources={},
        logger=get_logger("sling-staged"),
    )
    return list(spec.run.fn(runtime))


ROWS = [
    {"customer_id": 1, "email": "ada@example.com", "phone": "555-0100", "city": "London"},
    {"customer_id": 2, "email": "bob@example.com", "phone": "555-0101", "city": "Leeds"},
]


def test_sling_declares_staged_application():
    assert SLING_INGESTION_SUPPORT.policy_application == "staged"


def test_pii_is_applied_before_the_table_and_staging_is_removed(lakehouse):
    FakeSling.rows = ROWS
    spec = _register(pii={"email": "hash", "phone": "drop", "city": "redact"})
    assert spec.metadata["pii"] == {"email": "hash", "phone": "drop", "city": "redact"}
    _run(spec)

    # Sling was pointed at a private file target, not at the configured connection.
    kwargs = FakeSling.last_kwargs
    assert "tgt_conn" not in kwargs and kwargs["tgt_object"].startswith("file://")
    assert not Path(kwargs["tgt_object"].removeprefix("file://")).parent.exists()

    table = lakehouse.load_table("raw.customers")
    assert "phone" not in table.schema().column_names
    rows = {r["customer_id"]: r for r in table.scan().to_arrow().to_pylist()}
    import hashlib
    import hmac

    assert (
        rows[1]["email"] == hmac.new(KEY.encode(), b"ada@example.com", hashlib.sha256).hexdigest()
    )
    assert {r["city"] for r in rows.values()} == {REDACTED}
    assert "ada@example.com" not in str(rows)


def test_no_policy_is_unchanged(lakehouse):
    spec = _register()
    assert "pii" not in spec.metadata
    # Without a policy Sling keeps writing to the configured target as before.
    assert spec.metadata["on_schema_change"] is None


@pytest.mark.parametrize(
    ("mode", "emails", "has_column"),
    [
        ("evolve", {1: None, 2: "x@y.z", 3: None}, True),
        ("discard_columns", {1: None, 2: None, 3: None}, False),
        ("discard_rows", {1: None, 3: None}, False),
    ],
)
def test_on_schema_change_modes(lakehouse, mode, emails, has_column):
    FakeSling.rows = [{"customer_id": 1, "city": "London"}]
    spec = _register(on_schema_change=mode)
    _run(spec)
    FakeSling.rows = [
        {"customer_id": 2, "city": "Leeds", "email": "x@y.z"},
        {"customer_id": 3, "city": "Hull", "email": None},
    ]
    _run(spec)
    table = lakehouse.load_table("raw.customers")
    assert ("email" in table.schema().column_names) is has_column
    got = {r["customer_id"]: r.get("email") for r in table.scan().to_arrow().to_pylist()}
    assert got == emails


def test_freeze_rejects_and_leaves_table_unchanged(lakehouse):
    FakeSling.rows = [{"customer_id": 1, "city": "London"}]
    spec = _register(on_schema_change="freeze")
    _run(spec)
    before = lakehouse.load_table("raw.customers").metadata_location
    FakeSling.rows = [{"customer_id": 2, "city": "Leeds", "email": "x@y.z"}]
    with pytest.raises(SchemaChangeError, match="email"):
        _run(spec)
    assert lakehouse.load_table("raw.customers").metadata_location == before


def test_missing_key_fails_before_sling_runs(lakehouse, monkeypatch):
    def no_key():
        raise PhloConfigError(message="PHLO_PII_HASH_KEY is not set")

    monkeypatch.setattr("phlo_sling.staged.resolve_pii_key", no_key)
    FakeSling.last_kwargs = {}
    spec = _register(pii={"email": "hash"})
    with pytest.raises(PhloConfigError, match="PHLO_PII_HASH_KEY"):
        _run(spec)
    assert FakeSling.last_kwargs == {}
