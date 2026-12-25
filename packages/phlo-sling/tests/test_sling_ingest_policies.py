"""Sling stages privately, Phlo applies pii and on_schema_change, then commits."""

from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import REDACTED, SchemaChangeError
from phlo.logging import get_logger
from phlo_iceberg.resource import IcebergResource
from pyiceberg.catalog.sql import SqlCatalog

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
    monkeypatch.setattr("phlo_sling.connections.apply_sling_connection_env", lambda **_: None)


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


def _staged_config(**overrides):
    from phlo_sling.registry import ReplicationConfig

    return ReplicationConfig(
        stream_name="public.customers",
        table_name="customers",
        source_conn="PHLO_POSTGRES",
        mode=overrides.pop("mode", "incremental"),
        primary_key=overrides.pop("primary_key", ["customer_id"]),
        **overrides,
    )


def _policies(**kwargs):
    from phlo.ingest_policies import IngestPolicies

    return IngestPolicies(
        pii=kwargs.get("pii"),
        on_schema_change=kwargs.get("on_schema_change"),
        schema_policy="strict",
    )


class RecordingStore:
    """A minimal table store that records which write method was used."""

    support = IcebergResource().support

    def __init__(self, observer=True):
        self.calls = []
        if observer:
            self.observe_table_schema = lambda **_: None

    def schema_from_arrow(self, schema):
        return schema

    def ensure_table(self, **kwargs):
        self.calls.append("ensure")

    def append_parquet(self, **kwargs):
        self.calls.append("append")
        return {"rows_inserted": 2}

    def merge_parquet(self, **kwargs):
        self.calls.append(("merge", kwargs["unique_key"]))
        return {"rows_inserted": 2, "rows_deleted": 1}

    def overwrite_parquet(self, **kwargs):
        self.calls.append("overwrite")
        return {"rows_inserted": 2}


def _stage(tmp_path):
    pq.write_table(pa.Table.from_pylist(ROWS), tmp_path / "data.parquet")
    return tmp_path


def _commit(tmp_path, config, store, policies=None):
    from phlo_sling.staged import commit_staged

    return commit_staged(
        staging=_stage(tmp_path),
        config=config,
        policies=policies or _policies(pii={"city": "redact"}),
        table_store=store,
        branch="main",
        key=KEY.encode(),
        log=lambda *a, **k: None,
    )


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (_staged_config(mode="full-refresh"), "overwrite"),
        (_staged_config(primary_key=[]), "append"),
        (_staged_config(), ("merge", "customer_id")),
    ],
)
def test_commit_chooses_the_write_that_matches_the_replication(tmp_path, config, expected):
    store = RecordingStore()
    metrics = _commit(tmp_path, config, store)
    assert expected in store.calls
    assert metrics["rows_inserted"] == 2


def test_commit_without_staged_files_writes_nothing(tmp_path):
    store = RecordingStore()
    from phlo_sling.staged import commit_staged

    assert commit_staged(
        staging=tmp_path,
        config=_staged_config(),
        policies=_policies(pii={"city": "redact"}),
        table_store=store,
        branch="main",
        key=KEY.encode(),
        log=lambda *a, **k: None,
    ) == {"rows_inserted": 0, "rows_deleted": 0}
    assert store.calls == []


def test_commit_refuses_composite_keys_and_incapable_stores(tmp_path):
    with pytest.raises(PhloConfigError, match="single primary_key"):
        _commit(tmp_path, _staged_config(primary_key=["a", "b"]), RecordingStore())
    with pytest.raises(PhloConfigError, match="report its current columns"):
        _commit(
            tmp_path,
            _staged_config(),
            RecordingStore(observer=False),
            _policies(on_schema_change="freeze"),
        )

    class NoArrowStore:
        support = RecordingStore.support

        def observe_table_schema(self, **_):
            return None

    with pytest.raises(PhloConfigError, match="derive a schema from Arrow"):
        _commit(tmp_path, _staged_config(), NoArrowStore())


def test_resolve_table_store_uses_the_capability_registry(monkeypatch):
    from phlo_sling import staged

    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(staged, "resolve_capability", lambda *a, **k: None)
    monkeypatch.setattr(staged, "list_capabilities", lambda kind: [])
    with pytest.raises(PhloConfigError, match="table_store provider"):
        staged.resolve_table_store(object())
    monkeypatch.setattr(
        staged, "resolve_capability", lambda *a, **k: SimpleNamespace(provider="store")
    )
    assert staged.resolve_table_store(object()) == "store"


def test_policies_apply_to_discovered_assets_and_plugin_declares_support(lakehouse):
    from phlo_sling import phlo_sling_assets
    from phlo_sling.plugin import SlingIngestionProvider
    from phlo_sling.registry import SlingReplication

    @phlo_sling_assets(group="raw")
    def discover():
        yield SlingReplication(
            stream_name="public.t",
            table_name="t",
            source_conn="PHLO_POSTGRES",
            mode="full-refresh",
            pii={"email": "hash"},
            on_schema_change="evolve",
        )

    spec = get_sling_assets()[0]
    assert spec.metadata["pii"] == {"email": "hash"}
    assert spec.metadata["on_schema_change"] == "evolve"
    assert SlingIngestionProvider().ingestion_support is SLING_INGESTION_SUPPORT


def test_template_and_lazy_exports():
    import phlo_sling
    from phlo_sling.templates import SlingReplicationTemplate, templates

    assert templates()[0].metadata.name == "sling-replication"
    assert isinstance(templates()[0], SlingReplicationTemplate)
    assert phlo_sling.get_sling_assets() == get_sling_assets()


def test_incremental_resumes_from_the_committed_bookmark(lakehouse):
    FakeSling.rows = ROWS
    spec = _register(pii={"email": "hash"})
    _run(spec)
    assert "where" not in FakeSling.last_kwargs  # first load has no bookmark

    FakeSling.rows = [{"customer_id": 3, "email": "c@x.io", "phone": "1", "city": "Hull"}]
    _run(spec)
    # Merge on a key is inclusive so a row sharing the boundary value is not lost.
    assert FakeSling.last_kwargs["where"] == "customer_id >= 2"
    assert FakeSling.last_kwargs["mode"] == "full-refresh"
    assert lakehouse.load_table("raw.customers").scan().to_arrow().num_rows == 3


def test_failed_commit_still_removes_the_staging_directory(lakehouse):
    FakeSling.rows = [{"customer_id": 1, "city": "London"}]
    spec = _register(on_schema_change="freeze")
    _run(spec)
    FakeSling.rows = [{"customer_id": 2, "city": "Leeds", "email": "x@y.z"}]
    with pytest.raises(SchemaChangeError):
        _run(spec)
    staged = Path(FakeSling.last_kwargs["tgt_object"].removeprefix("file://")).parent
    assert not staged.exists()


def _config(**fields):
    from phlo_sling.registry import ReplicationConfig

    base = {
        "stream_name": "public.t",
        "table_name": "t",
        "source_conn": "S",
        "mode": "incremental",
        "update_key": "updated_at",
        "primary_key": [],
    }
    return ReplicationConfig(**{**base, **fields})


class BoundStore:
    def __init__(self, value):
        self.value = value

    def max_column_value(self, *, table_name, column, override_ref=None):
        return self.value


@pytest.mark.parametrize(
    ("value", "primary_key", "expected"),
    [
        (7, ["id"], "updated_at >= 7"),
        (7, [], "updated_at > 7"),
        (1.5, [], "updated_at > 1.5"),
        (True, [], "updated_at > TRUE"),
        ("o'brien", [], "updated_at > 'o''brien'"),
        (
            __import__("datetime").datetime(2026, 12, 1, 3, 4, 5),
            [],
            "updated_at > '2026-12-01 03:04:05'",
        ),
        (__import__("datetime").date(2026, 12, 1), [], "updated_at > '2026-12-01'"),
        (None, [], None),
    ],
)
def test_incremental_filter_literals(value, primary_key, expected):
    from phlo_sling.staged import incremental_filter

    got = incremental_filter(
        config=_config(primary_key=primary_key),
        policies=_policies(on_schema_change="freeze"),
        table_store=BoundStore(value),
        branch="main",
        log=lambda *a, **k: None,
    )
    assert got == expected


def test_incremental_filter_is_skipped_when_it_cannot_be_trusted():
    from phlo_sling.staged import incremental_filter

    events = []

    def log(event, **_fields):
        events.append(event)

    plain = _policies(on_schema_change="freeze")
    # Not incremental, no update key, rewritten key, or a store that cannot report it.
    assert (
        incremental_filter(
            config=_config(mode="full-refresh"),
            policies=plain,
            table_store=BoundStore(1),
            branch="main",
            log=log,
        )
        is None
    )
    assert (
        incremental_filter(
            config=_config(update_key=None),
            policies=plain,
            table_store=BoundStore(1),
            branch="main",
            log=log,
        )
        is None
    )
    assert (
        incremental_filter(
            config=_config(),
            policies=_policies(pii={"updated_at": "hash"}),
            table_store=BoundStore(1),
            branch="main",
            log=log,
        )
        is None
    )
    assert (
        incremental_filter(
            config=_config(),
            policies=plain,
            table_store=object(),
            branch="main",
            log=log,
        )
        is None
    )
    assert events.count("sling_staged_bookmark_skipped") == 2


def test_bookmark_is_and_ed_onto_a_configured_where(tmp_path):
    from phlo_sling.executor import SlingIngester

    ingester = SlingIngester(
        context=SimpleNamespace(job_name="j"),
        logger=SimpleNamespace(),
        replication_config=_config(where="active"),
        source_func=lambda _context: None,
    )
    kwargs = ingester._build_sling_kwargs(None, staging=tmp_path, extra_where="updated_at > 7")
    assert kwargs["where"] == "(active) AND updated_at > 7"
    kwargs = ingester._build_sling_kwargs(None, staging=tmp_path)
    assert kwargs["where"] == "active"


def test_iceberg_reports_the_column_maximum(lakehouse):
    store = IcebergResource()

    def ask(table, column):
        return store.max_column_value(table_name=table, column=column, override_ref="main")

    assert ask("raw.customers", "customer_id") is None  # no table yet
    FakeSling.rows = ROWS
    _run(_register(on_schema_change="evolve"))
    assert ask("raw.customers", "customer_id") == 2
    assert ask("raw.customers", "no_such_column") is None


def test_approve_tags_replications_for_the_promotion_gate(lakehouse):
    from phlo_sling.decorator import phlo_sling_assets
    from phlo_sling.registry import SlingReplication

    @phlo_sling_replication(
        stream_name="public.users",
        table_name="users",
        source_conn="PG",
        group="raw",
        mode="full-refresh",
        approve=True,
    )
    def users(context):
        return None

    @phlo_sling_assets(group="raw")
    def discovered():
        yield SlingReplication(
            stream_name="public.orders",
            table_name="orders",
            source_conn="PG",
            mode="full-refresh",
            approve=True,
        )
        yield SlingReplication(
            stream_name="public.items", table_name="items", source_conn="PG", mode="full-refresh"
        )

    tags = {spec.key: spec.tags.get("phlo/approve") for spec in get_sling_assets()}
    assert list(tags.values()) == ["required", "required", None]
    with pytest.raises(PhloConfigError, match="approve must be True or False"):
        phlo_sling_replication(
            stream_name="s",
            table_name="t",
            source_conn="PG",
            group="raw",
            mode="full-refresh",
            approve="yes",
        )


def _rows(lakehouse) -> list[dict]:
    return lakehouse.load_table("raw.customers").scan().to_arrow().to_pylist()


def test_policies_and_keys_match_columns_sling_renamed(lakehouse):
    """A warehouse's EMAIL arrives as email, and must still be hashed."""
    FakeSling.rows = ROWS
    clear_sling_assets()

    @phlo_sling_replication(
        stream_name="public.customers",
        table_name="customers",
        source_conn="SNOW",
        group="raw",
        mode="incremental",
        update_key='"CUSTOMER_ID"',
        primary_key="CUSTOMER_ID",
        pii={"EMAIL": "redact"},
    )
    def customers(runtime):
        return None

    _run(get_sling_assets()[0])
    assert {row["email"] for row in _rows(lakehouse)} == {REDACTED}
    _run(get_sling_assets()[0])
    assert FakeSling.last_kwargs["where"] == '"CUSTOMER_ID" >= 2'


def test_a_pii_column_the_source_lacks_stops_the_load(lakehouse):
    FakeSling.rows = ROWS
    with pytest.raises(PhloConfigError, match="pii names 'e_mail'.*Nothing was written"):
        _run(_register(pii={"e_mail": "hash"}))
    assert not lakehouse.table_exists("raw.customers")


def test_rows_without_a_merge_key_are_refused(lakehouse):
    from phlo.operations.merge_keys import EmptyMergeKeyError

    FakeSling.rows = [*ROWS, {**ROWS[0], "customer_id": None}]
    with pytest.raises(EmptyMergeKeyError, match="customer_id"):
        _run(_register(pii={"email": "hash"}))


def test_uuids_and_changed_decimal_widths_load_again_under_freeze(lakehouse, monkeypatch):
    """Sling writes UUIDs as their own Arrow type and sizes decimals per file."""
    import uuid
    from decimal import Decimal

    widths = iter([(10, 2), (12, 2), (8, 2)])

    def run(self):
        width = next(widths)
        table = pa.table(
            {
                "customer_id": [1],
                "token": pa.array([uuid.UUID(int=7).bytes], pa.uuid()),
                "amount": pa.array([Decimal("9.99")], pa.decimal128(*width)),
            }
        )
        pq.write_table(table, FakeSling.last_kwargs["tgt_object"].removeprefix("file://"))

    monkeypatch.setattr(FakeSling, "run", run)
    spec = _register(on_schema_change="freeze")
    _run(spec)
    _run(spec)
    row = _rows(lakehouse)[0]
    assert row["token"] == str(uuid.UUID(int=7))
    assert row["amount"] == Decimal("9.99")
