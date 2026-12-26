"""pii pseudonymises columns before rows are staged, and fails closed without a key."""

import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import dlt
import pandas as pd
import phlo
import pyarrow as pa
import pytest
from pandera.pandas import DataFrameModel
from phlo.config.env import use_project_root
from phlo.config.project_secrets import read_project_secrets
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo_iceberg.resource import IcebergResource
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.exceptions import NoSuchTableError

from phlo_dlt import executor
from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets
from phlo_dlt.pii import (
    PII_KEY_NAME,
    REDACTED,
    apply_pii_policy,
    make_row_transform,
    normalize_pii_policy,
    resolve_pii_key,
)

KEY = "k" * 64


class Customers(DataFrameModel):
    customer_id: int
    email: str
    phone: str
    city: str


class Stored(DataFrameModel):
    customer_id: int
    email: str
    city: str


def _hmac(value: str, key: str = KEY) -> str:
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def _project(tmp_path, key: str | None):
    secrets = tmp_path / ".phlo" / "secrets"
    secrets.mkdir(parents=True)
    (secrets / ".env").write_text(f"{PII_KEY_NAME}={key}\n" if key is not None else "OTHER=1\n")
    return tmp_path


@pytest.fixture
def lakehouse(tmp_path, monkeypatch):
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "ingestion", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    monkeypatch.setattr(
        "phlo_dlt.decorator._resolve_table_store_capability",
        lambda runtime: (IcebergResource(), "iceberg"),
    )

    def setup_pipeline(pipeline_name, dataset_name):
        pipeline = dlt.pipeline(
            pipeline_name=pipeline_name,
            destination=dlt.destinations.filesystem(bucket_url=str(tmp_path / "bucket")),
            dataset_name=dataset_name,
            pipelines_dir=str(tmp_path / "pipelines"),
        )
        return pipeline, tmp_path / "pipelines" / pipeline_name

    monkeypatch.setattr("phlo_dlt.dlt_helpers.setup_dlt_pipeline", setup_pipeline)
    clear_ingestion_assets()
    yield catalog
    clear_ingestion_assets()
    catalog.engine.dispose()


ROWS = [
    {"customer_id": 1, "email": "ada@example.com", "phone": "555-0100", "city": "London"},
    {"customer_id": 2, "email": "bob@example.com", "phone": "555-0101", "city": "Leeds"},
]


def _ingest(schema=Customers, **options):
    @phlo.ingest.dlt(
        table_name="customers",
        unique_key="customer_id",
        group="raw",
        validation_schema=schema,
        validate=False,
        strict_validation=False,
        **options,
    )
    def customers(partition_date):
        yield from ROWS

    return customers


def _run(partition_key="2026-10-07"):
    runtime = SimpleNamespace(
        run_id="pii",
        partition_key=partition_key,
        tags={"phlo/ref": "main", "phlo/project_id": "pii-test"},
        resources={},
        logger=get_logger("pii"),
    )
    return list(get_ingestion_assets()[0].run.fn(runtime))


def test_hash_drop_and_redact_never_reach_the_table(lakehouse, tmp_path):
    _ingest(Stored, pii={"email": "hash", "phone": "drop", "city": "redact"})
    with use_project_root(_project(tmp_path, KEY)):
        _run()
    table = lakehouse.load_table("raw.customers")
    assert "phone" not in table.schema().column_names
    rows = {r["customer_id"]: r for r in table.scan().to_arrow().to_pylist()}
    assert rows[1]["email"] == _hmac("ada@example.com")
    assert rows[2]["email"] == _hmac("bob@example.com")
    assert {r["city"] for r in rows.values()} == {REDACTED}
    assert "ada@example.com" not in str(table.scan().to_arrow().to_pylist())


def test_hash_is_stable_across_runs_and_keyed(lakehouse, tmp_path):
    _ingest(pii={"email": "hash"})
    with use_project_root(_project(tmp_path, KEY)):
        _run("2026-10-07")
        _run("2026-10-08")
    emails = [
        r["email"] for r in lakehouse.load_table("raw.customers").scan().to_arrow().to_pylist()
    ]
    assert set(emails) == {_hmac("ada@example.com"), _hmac("bob@example.com")}
    assert _hmac("ada@example.com") != _hmac("ada@example.com", "z" * 64)
    assert _hmac("ada@example.com") != hashlib.sha256(b"ada@example.com").hexdigest()


def test_off_by_default_changes_nothing(lakehouse, tmp_path):
    _ingest()
    spec = get_ingestion_assets()[0]
    assert "pii" not in spec.metadata
    _run()
    rows = lakehouse.load_table("raw.customers").scan().to_arrow().to_pylist()
    assert {r["email"] for r in rows} == {"ada@example.com", "bob@example.com"}


def test_asset_metadata_records_the_policy():
    _ingest(Stored, pii={"email": "hash", "phone": "drop"})
    spec = get_ingestion_assets()[0]
    assert spec.metadata["pii"] == {"email": "hash", "phone": "drop"}


@pytest.mark.parametrize("key", [None, "short"])
def test_missing_or_weak_key_fails_closed_before_reading_the_source(lakehouse, tmp_path, key):
    _ingest(pii={"email": "hash"})
    with use_project_root(_project(tmp_path, key)), pytest.raises(PhloConfigError) as raised:
        _run()
    assert PII_KEY_NAME in str(raised.value)
    with pytest.raises(NoSuchTableError):
        lakehouse.load_table("raw.customers")


def test_missing_key_error_says_how_to_create_it(tmp_path):
    with use_project_root(_project(tmp_path, None)), pytest.raises(PhloConfigError) as raised:
        resolve_pii_key()
    text = " ".join([str(raised.value), *map(str, raised.value.suggestions)])
    assert "phlo services start" in text
    assert "phlo secrets set" in text


def test_a_project_without_containers_makes_its_key_once(tmp_path):
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")

    with ThreadPoolExecutor(4) as pool:
        keys = set(pool.map(resolve_pii_key, [tmp_path] * 4))

    (key,) = keys
    assert len(key) == 64
    assert read_project_secrets(tmp_path / ".phlo")[PII_KEY_NAME] == key.decode()
    assert resolve_pii_key(tmp_path) == key


def test_policy_validation():
    assert normalize_pii_policy(None) is None
    with pytest.raises(PhloConfigError, match="Unknown pii action"):
        normalize_pii_policy({"email": "encrypt"})
    with pytest.raises(PhloConfigError, match="non-empty mapping"):
        normalize_pii_policy({})
    with pytest.raises(PhloConfigError, match="unique_key"):
        normalize_pii_policy({"customer_id": "drop"}, unique_key="customer_id")
    with pytest.raises(PhloConfigError, match="still declares"):
        normalize_pii_policy({"phone": "drop"}, schemas=(Customers,), unique_key="customer_id")
    assert normalize_pii_policy({"customer_id": "hash"}, unique_key="customer_id") == {
        "customer_id": "hash"
    }


def test_row_transform_handles_dicts_frames_and_arrow():
    transform = make_row_transform(
        {"email": "hash", "phone": "drop", "city": "redact"}, KEY.encode()
    )
    expected = {"id": 1, "email": _hmac("a@b.c"), "city": REDACTED}
    row = {"id": 1, "email": "a@b.c", "phone": "1", "city": "X"}
    assert transform(row) == expected
    assert row["phone"] == "1"  # input untouched
    assert transform([row]) == [expected]
    frame = transform(pd.DataFrame([row]))
    assert frame.to_dict("records") == [expected]
    table = transform(pa.Table.from_pylist([row]))
    assert table.to_pylist() == [expected]
    batch = transform(pa.RecordBatch.from_pylist([row]))
    assert batch.to_pylist() == [expected]
    with pytest.raises(PhloConfigError, match="cannot transform"):
        transform(object())


def test_null_values_stay_null():
    transform = make_row_transform({"email": "hash", "city": "redact"}, KEY.encode())
    assert transform({"email": None, "city": None}) == {"email": None, "city": None}


def test_nested_values_hash_deterministically():
    transform = make_row_transform({"tags": "hash"}, KEY.encode())
    assert transform({"tags": {"b": 1, "a": 2}}) == transform({"tags": {"a": 2, "b": 1}})


def _large(table: pa.Table) -> pa.Table:
    kind = table.schema.field("contacts").type
    return table.set_column(1, "contacts", table["contacts"].cast(pa.large_list(kind.value_field)))


@pytest.mark.parametrize(
    "build",
    [
        lambda rows: rows,
        pd.DataFrame,
        pa.Table.from_pylist,
        lambda rows: pa.Table.from_pylist([rows[0], *rows]).slice(1),
        lambda rows: _large(pa.Table.from_pylist(rows)),
    ],
    ids=["dicts", "pandas", "arrow", "part of an arrow table", "large lists"],
)
def test_a_policy_reaches_the_rows_in_a_list(build):
    transform = make_row_transform(
        {"contacts__email": "hash", "contacts__phone": "drop"}, KEY.encode()
    )
    rows = [
        {"id": 1, "contacts": [{"email": "a@b.c", "phone": "1", "kind": "home"}]},
        {"id": 2, "contacts": []},
        {"id": 3, "contacts": None},
        {"id": 4, "contacts": [{"email": None, "phone": "2", "kind": "x"}] * 2},
    ]
    changed = transform(build(rows))
    if isinstance(changed, pd.DataFrame):
        changed = changed.to_dict("records")
    elif isinstance(changed, pa.Table):
        changed = changed.to_pylist()
    assert [row["contacts"] for row in changed] == [
        [{"email": _hmac("a@b.c"), "kind": "home"}],
        [],
        None,
        [{"email": None, "kind": "x"}] * 2,
    ]


def test_columns_inside_others_count_as_loaded():
    contact = pa.struct([("email", pa.string())])
    schema = pa.schema([("id", pa.int64()), ("address", contact), ("contacts", pa.list_(contact))])
    assert {"id", "address__email", "contacts__email"} <= set(executor._names(schema))


def test_apply_without_policy_returns_source_untouched():
    source = object()
    assert apply_pii_policy(source, policy=None, key=None, name="t") is source
    with pytest.raises(PhloConfigError):
        apply_pii_policy(source, policy={"a": "hash"}, key=None, name="t")


def test_nulls_stay_null_in_every_container():
    import math

    transform = make_row_transform({"email": "hash", "city": "redact"}, KEY.encode())
    nulls = {"email": None, "city": float("nan")}
    assert transform(nulls) == {"email": None, "city": None}

    frame = transform(pd.DataFrame({"email": [None, "a@b.c"], "city": [pd.NA, "X"]}))
    assert frame["email"].tolist() == [None, _hmac("a@b.c")]
    assert frame["city"].tolist() == [None, REDACTED]
    floats = transform(pd.DataFrame({"email": [math.nan], "city": [math.nan]}))
    assert floats["email"].tolist() == [None] and floats["city"].tolist() == [None]

    table = transform(pa.table({"email": pa.array([None, "a@b.c"]), "city": pa.array([None, "X"])}))
    assert table.to_pylist() == [
        {"email": None, "city": None},
        {"email": _hmac("a@b.c"), "city": REDACTED},
    ]


def test_dropped_column_declared_by_a_pyiceberg_or_arrow_schema_is_caught():
    from pyiceberg.schema import Schema
    from pyiceberg.types import LongType, NestedField, StringType

    iceberg = Schema(
        NestedField(1, "customer_id", LongType(), required=True),
        NestedField(2, "phone", StringType(), required=False),
    )
    with pytest.raises(PhloConfigError, match="still declares"):
        normalize_pii_policy({"phone": "drop"}, schemas=(iceberg,), unique_key="customer_id")
    arrow = pa.schema([("customer_id", pa.int64()), ("phone", pa.string())])
    with pytest.raises(PhloConfigError, match="still declares"):
        normalize_pii_policy({"phone": "drop"}, schemas=(arrow,), unique_key="customer_id")
    assert normalize_pii_policy({"email": "drop"}, schemas=(iceberg,), unique_key="customer_id")


def test_invalid_source_error_names_pii():
    with pytest.raises(PhloConfigError) as raised:
        apply_pii_policy(object(), policy={"a": "hash"}, key=KEY.encode(), name="t")
    assert "pii" in str(raised.value) and "on_schema_change" not in str(raised.value)


def test_a_column_is_protected_however_the_source_spells_it():
    """dlt stores emailAddress in email_address, and a nested city in address__city."""
    source = dlt.resource(
        [{"id": 1, "emailAddress": "ada@example.com", "Phone": "1", "address": {"City": "Bath"}}],
        name="customers",
    )
    policy = {"email_address": "hash", "phone": "drop", "address__city": "redact"}
    (row,) = apply_pii_policy(source, policy=policy, key=KEY.encode(), name="customers")
    assert row == {
        "id": 1,
        "emailAddress": _hmac("ada@example.com"),
        "address": {"City": REDACTED},
    }


@pytest.mark.parametrize("build", [pd.DataFrame, pa.Table.from_pylist])
def test_frames_are_protected_however_they_spell_a_column(build):
    source = dlt.resource(build([{"id": 1, "Email": "ada@example.com"}]), name="customers")
    protected = apply_pii_policy(
        source, policy={"email": "hash"}, key=KEY.encode(), name="customers"
    )
    assert "ada@example.com" not in str(list(protected))


def test_a_dropped_column_that_a_parent_contract_declares_is_refused():
    class Child(Stored):
        extra: str

    with pytest.raises(PhloConfigError, match="still declares it"):
        normalize_pii_policy({"email": "drop"}, schemas=(Child,))


def test_a_contract_declares_the_alias_of_a_field_and_not_the_field():
    from pandera.pandas import DataFrameModel, Field
    from phlo.ingest_policies.pii import declared_column_names

    class Aliased(DataFrameModel):
        kind: str = Field(alias="class")

    assert declared_column_names(Aliased) == {"class"}
