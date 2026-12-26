"""Shared ingestion policies decide from an engine's declared support."""

import pandas as pd
import pyarrow as pa
import pytest

from phlo.capabilities import IngestionSupport
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import (
    REDACTED,
    SchemaChangeError,
    apply_arrow_policies,
    apply_arrow_schema_change,
    resolve_ingest_policies,
)
from phlo.ingest_policies.pii import make_item_transform
from phlo.ingest_policies.rejected_rows import (
    RejectedRows,
    rejected_rows_table,
    require_rejected_table_protection,
)
from phlo.plugins.base import IngestionProviderPlugin

KEY = b"k" * 32


def test_default_declaration_is_none():
    assert IngestionSupport().policy_application == "none"
    assert not IngestionSupport().can_apply_policies
    assert IngestionSupport("staged").can_apply_policies
    assert IngestionSupport("in_flight").can_apply_policies
    assert IngestionProviderPlugin.ingestion_support.fget(object()) == IngestionSupport()


def test_no_policy_is_accepted_whatever_the_declaration():
    result = resolve_ingest_policies(provider="x", support=IngestionSupport("none"))
    assert not result.active and result.schema_policy == "strict"


@pytest.mark.parametrize("declared", ["in_flight", "staged"])
def test_policies_accepted_when_declared(declared):
    result = resolve_ingest_policies(
        provider="x",
        support=IngestionSupport(declared),
        pii={"email": "hash"},
        on_schema_change="freeze",
    )
    assert result.active and result.schema_policy == "strict"


def test_refusal_is_built_from_the_declaration():
    with pytest.raises(PhloConfigError) as raised:
        resolve_ingest_policies(
            provider="someengine",
            support=IngestionSupport("none"),
            pii={"email": "hash"},
            on_schema_change="freeze",
        )
    text = str(raised.value)
    assert "someengine declares ingestion policy application 'none'" in text
    assert "pii and on_schema_change" in text


def test_arrow_schema_change_modes():
    known = pa.schema([("id", pa.int64()), ("city", pa.string())])
    table = pa.table({"id": [1, 2], "city": ["a", "b"], "email": ["x", None]})
    assert apply_arrow_schema_change(table, None, mode="freeze", table_name="t") is table
    assert apply_arrow_schema_change(table, known, mode="evolve", table_name="t") is table
    with pytest.raises(SchemaChangeError, match="email"):
        apply_arrow_schema_change(table, known, mode="freeze", table_name="t")
    assert apply_arrow_schema_change(
        table, known, mode="discard_columns", table_name="t"
    ).column_names == ["id", "city"]
    rows = apply_arrow_schema_change(table, known, mode="discard_rows", table_name="t")
    assert rows.to_pydict() == {"id": [2], "city": ["b"]}
    retyped = pa.table({"id": ["1"], "city": ["a"]})
    with pytest.raises(SchemaChangeError, match="changed type"):
        apply_arrow_schema_change(retyped, known, mode="freeze", table_name="t")


def test_pii_runs_before_the_schema_comparison():
    policies = resolve_ingest_policies(
        provider="x",
        support=IngestionSupport("staged"),
        pii={"phone": "drop", "city": "redact"},
        on_schema_change="freeze",
    )
    known = pa.schema([("id", pa.int64()), ("city", pa.string())])
    table = pa.table({"id": [1], "city": ["a"], "phone": ["1"]})
    result = apply_arrow_policies(table, policies, known_schema=known, table_name="t", key=KEY)
    assert result.to_pydict() == {"id": [1], "city": [REDACTED]}
    with pytest.raises(PhloConfigError, match="PHLO_PII_HASH_KEY"):
        apply_arrow_policies(
            table,
            resolve_ingest_policies(
                provider="x", support=IngestionSupport("staged"), pii={"city": "hash"}
            ),
            known_schema=None,
            table_name="t",
            key=None,
        )


@pytest.mark.parametrize("change_tracking", [True, {}])
def test_change_tracking_is_refused_like_any_policy(change_tracking):
    # An empty mapping still turns change detection on, so it is refused too.
    with pytest.raises(PhloConfigError, match="change_tracking cannot be applied"):
        resolve_ingest_policies(
            provider="someengine",
            support=IngestionSupport("none"),
            unique_key="id",
            change_tracking=change_tracking,
        )


def test_change_tracking_off_is_no_policy():
    result = resolve_ingest_policies(
        provider="someengine", support=IngestionSupport("none"), change_tracking=False
    )
    assert result.change_tracking is None


def test_change_tracking_alone_is_an_active_policy():
    result = resolve_ingest_policies(
        provider="x", support=IngestionSupport("staged"), unique_key="id", change_tracking=True
    )
    assert result.active


@pytest.mark.parametrize("value", [None, False])
def test_rejected_rows_is_off_by_default(value):
    result = resolve_ingest_policies(
        provider="x", support=IngestionSupport("none"), rejected_rows=value
    )
    assert result.rejected_rows is None and not result.active


@pytest.mark.parametrize("value", ["yes", {"limit": 5}, {"max_percent": 0}, {"max_percent": True}])
def test_rejected_rows_refuses_options_it_does_not_know(value):
    with pytest.raises(PhloConfigError, match="rejected_rows"):
        resolve_ingest_policies(
            provider="x", support=IngestionSupport("staged"), rejected_rows=value
        )


def test_rejected_rows_cannot_be_combined_with_soft_delete():
    with pytest.raises(PhloConfigError, match="marked as deleted"):
        resolve_ingest_policies(
            provider="x",
            support=IngestionSupport("staged"),
            unique_key="id",
            change_tracking={"soft_delete": True},
            rejected_rows=True,
        )


def test_rejected_rows_ids_follow_the_row_not_the_load():
    rows = pa.table({"id": [1, 1], "_dlt_id": ["a", "b"]})
    rejected = RejectedRows(rows=rows, reasons=[[("id", "bad")], [("id", "bad")]], total=4)
    first = rejected_rows_table(rejected, partition_key="2026-01-01", run_id="one")
    again = rejected_rows_table(rejected, partition_key="2026-01-01", run_id="two")
    other_day = rejected_rows_table(rejected, partition_key="2026-01-02", run_id="one")

    ids = first["rejection_id"].to_pylist()
    assert len(set(ids)) == 2 and ids == again["rejection_id"].to_pylist()
    assert not set(ids) & set(other_day["rejection_id"].to_pylist())
    assert first["rejected_row"].to_pylist() == ['{"id": 1}'] * 2


def test_rejected_rows_of_a_protected_table_need_a_policy_of_their_own():
    masked = {"table": "raw.people", "users": ["analyst"], "column_masks": {"email": "'***'"}}
    with pytest.raises(PhloConfigError, match="raw.people_rejected"):
        require_rejected_table_protection("raw.people", {"access_policies": [masked]})
    require_rejected_table_protection("raw.orders", {"access_policies": [masked]})
    kept = {**masked, "table": "raw.people_rejected", "column_masks": {"rejected_row": "NULL"}}
    require_rejected_table_protection("raw.people", {"access_policies": [masked, kept]})


@pytest.mark.parametrize(
    ("source", "rejected", "allowed"),
    [
        pytest.param({"users": ["ana"]}, {"users": ["ana", "bo"]}, True, id="same-user"),
        pytest.param({"users": ["ana"]}, {"users": ["bo"]}, False, id="other-user"),
        pytest.param({"users": ["ana"]}, {"except_users": ["bo"]}, True, id="everyone-but"),
        pytest.param({"users": ["ana"]}, {"except_users": ["ana"]}, False, id="spared"),
        pytest.param({"except_users": ["bo"]}, {"except_users": ["bo"]}, True, id="same-except"),
        pytest.param({"except_users": ["bo"]}, {"users": ["ana"]}, False, id="only-one"),
        pytest.param(
            {"except_users": ["bo"]}, {"except_users": ["bo", "cy"]}, False, id="one-more"
        ),
        pytest.param(
            {"users": ["ana"]},
            {"users": ["ana"], "column_masks": {"reasons": "NULL"}},
            False,
            id="other-column",
        ),
        pytest.param(
            {"users": ["ana"], "catalog": "lake"},
            {"users": ["ana"], "catalog": "other"},
            False,
            id="other-catalog",
        ),
        pytest.param(
            {"users": ["ana"], "catalog": "lake"}, {"users": ["ana"]}, True, id="any-catalog"
        ),
        pytest.param(
            {"users": ["ana"]},
            {"users": ["ana"], "catalog": "lake"},
            False,
            id="one-catalog-of-several",
        ),
    ],
)
def test_rejected_rows_are_masked_for_whoever_the_table_restricts(source, rejected, allowed):
    config = {
        "access_policies": [
            {"table": "raw.people", "column_masks": {"email": "NULL"}, **source},
            {"table": "raw.people_rejected", "column_masks": {"Rejected_Row": "NULL"}, **rejected},
        ]
    }
    if allowed:
        require_rejected_table_protection("raw.people", config)
        return
    with pytest.raises(PhloConfigError, match="rejected_row"):
        require_rejected_table_protection("raw.people", config)


def test_a_user_who_cannot_read_the_rejected_table_needs_no_mask():
    masked = {"table": "raw.people", "users": ["ana"], "column_masks": {"email": "NULL"}}
    only = {"users": ["ana"], "tables": ["raw.people"]}
    require_rejected_table_protection("raw.people", {"access_policies": [masked, only]})
    only = {"users": ["ana"], "tables": ["raw.*"]}
    with pytest.raises(PhloConfigError, match="ana could read"):
        require_rejected_table_protection("raw.people", {"access_policies": [masked, only]})


def test_pii_reaches_inside_nested_columns_of_frames_and_arrow_tables():
    transform = make_item_transform(
        {"address__city": "redact", "address__geo__lat": "drop", "only__secret": "drop"},
        b"k" * 32,
    )
    rows = [
        {
            "id": 1,
            "address": {"city": "Paris", "geo": {"lat": 1.5, "lon": 2.5}},
            "only": {"secret": "x"},
        },
        {"id": 2, "address": None, "only": {"secret": "y"}},
    ]
    address = {"city": "[REDACTED]", "geo": {"lon": 2.5}}
    arrow = transform(pa.Table.from_pylist(rows))
    assert arrow.to_pylist() == [{"id": 1, "address": address}, {"id": 2, "address": None}]
    assert transform(pa.Table.from_pylist(rows).schema.empty_table()).num_rows == 0
    frame = transform(pd.DataFrame(rows))
    assert frame["address"].tolist() == [address, None]
    assert [transform(row)["address"] for row in rows] == [address, None]


def test_resolve_store_schema_policy_property_rejects_unknown_modes():
    from hypothesis import given
    from hypothesis import strategies as st

    from phlo.ingest_policies.schema_change import (
        ON_SCHEMA_CHANGE_VALUES,
        resolve_store_schema_policy,
    )

    @given(
        mode=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=20).filter(
            lambda value: value not in ON_SCHEMA_CHANGE_VALUES
        ),
        policy=st.sampled_from(["strict", "additive", "drop_extra"]),
    )
    def check(mode: str, policy: str) -> None:
        with pytest.raises(PhloConfigError, match="Unknown on_schema_change"):
            resolve_store_schema_policy(mode, policy)

    check()
