"""The shared ``change_tracking`` ingestion policy and its store check."""

from __future__ import annotations

from typing import Any

import pytest

from phlo.capabilities.change_merge import ChangeMergePolicy, require_change_merge_support
from phlo.capabilities.interfaces import TableStoreSupport
from phlo.capabilities.support import IngestionSupport
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import resolve_ingest_policies


def test_true_turns_on_the_hash_only() -> None:
    assert ChangeMergePolicy.from_argument(True) == ChangeMergePolicy(change_detection=True)
    assert ChangeMergePolicy.from_argument(None) is None
    assert ChangeMergePolicy.from_argument(False) is None


def test_a_mapping_reads_every_option() -> None:
    policy = ChangeMergePolicy.from_argument(
        {
            "hash_exclude": ["fetched_at"],
            "soft_delete": {"scope": ["paper_id"]},
            "current_view": True,
        }
    )
    assert policy == ChangeMergePolicy(
        change_detection=True,
        hash_exclude=("fetched_at",),
        soft_delete=True,
        delete_scope=("paper_id",),
        current_view=True,
    )
    assert policy.features == {"change_detection", "soft_delete", "current_view"}
    assert policy.hashed_columns(
        ["id", "title", "fetched_at", "_phlo_run_id", "_dlt_id", "_phlo_row_hash"], "id"
    ) == ["title"]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("yes", "True or a mapping"),
        ({"soft_deletes": True}, "Unsupported change_tracking"),
        ({"hash_exclude": "a"}, "list of column names"),
        ({"hash_exclude": ["a", "a"]}, "twice"),
        ({"soft_delete": "yes"}, "soft_delete"),
        ({"soft_delete": {"scope": []}}, "names no column"),
        ({"soft_delete": {"by": ["a"]}}, "Unsupported"),
        ({"current_view": "yes"}, "current_view"),
        ({"hash_exclude": ["_phlo_row_hash"]}, "written by the table store"),
    ],
)
def test_malformed_options_are_refused(value: Any, message: str) -> None:
    with pytest.raises(PhloConfigError, match=message):
        ChangeMergePolicy.from_argument(value)


def test_missing_columns_are_named() -> None:
    policy = ChangeMergePolicy(change_detection=True, hash_exclude=("gone",))
    with pytest.raises(PhloConfigError, match="gone"):
        policy.check_columns(["id"], table_name="raw.t")


def test_the_policy_resolves_with_the_other_ingestion_policies() -> None:
    support = IngestionSupport(policy_application="in_flight")
    policies = resolve_ingest_policies(
        provider="x", support=support, unique_key="id", change_tracking=True
    )
    assert policies.change_tracking == ChangeMergePolicy(change_detection=True)
    with pytest.raises(PhloConfigError, match="one"):
        resolve_ingest_policies(
            provider="x", support=support, unique_key=["a", "b"], change_tracking=True
        )
    with pytest.raises(PhloConfigError, match="change_tracking"):
        resolve_ingest_policies(
            provider="x",
            support=IngestionSupport(),
            unique_key="id",
            change_tracking=True,
        )


class _Store:
    def __init__(self, declared: frozenset[str]) -> None:
        self.support = TableStoreSupport(merge_policies=declared)

    def change_merge_parquet(self, **_kwargs: Any) -> dict[str, int]:
        return {}


def test_the_store_check_names_what_is_missing() -> None:
    policy = ChangeMergePolicy(change_detection=True, soft_delete=True)
    require_change_merge_support(_Store(frozenset({"change_detection", "soft_delete"})), policy)
    with pytest.raises(PhloConfigError, match="cannot do soft_delete"):
        require_change_merge_support(_Store(frozenset({"change_detection"})), policy)

    class Declares:
        support = TableStoreSupport(merge_policies=frozenset({"change_detection"}))

    with pytest.raises(PhloConfigError, match="cannot do change_detection"):
        require_change_merge_support(Declares(), ChangeMergePolicy(change_detection=True))
