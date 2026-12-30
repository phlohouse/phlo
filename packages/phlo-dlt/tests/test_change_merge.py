"""dlt ingestion with change-detecting merges and the nested child-table guard."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import dlt
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.change_merge import ChangeMergePolicy
from phlo.capabilities.interfaces import TableStoreSupport
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger

from phlo_dlt.dlt_helpers import (
    DltStagingError,
    merge_to_table_store,
    setup_dlt_pipeline,
    stage_to_parquet,
    validate_merge_config,
)
from phlo_dlt.registry import TableConfig

if TYPE_CHECKING:
    from pathlib import Path

SCHEMA = pa.schema([pa.field("id", pa.int64()), pa.field("name", pa.string())])
POLICY = ChangeMergePolicy(change_detection=True, hash_exclude=("name",), soft_delete=True)


def _config(policy: ChangeMergePolicy | None = POLICY) -> TableConfig:
    return TableConfig(
        table_name="papers",
        table_schema=SCHEMA,
        validation_schema=None,
        unique_key="id",
        group_name="raw",
        change_tracking=policy,
    )


def _parquet(tmp_path: Path) -> Path:
    path = tmp_path / "batch.parquet"
    pq.write_table(pa.table({"id": [1, 2], "name": ["a", "b"]}), path)
    return path


class PlainStore:
    support = TableStoreSupport()

    def __init__(self) -> None:
        self.ensured = False

    def ensure_table(self, **_kwargs: Any) -> None:
        self.ensured = True

    def merge_parquet(self, **_kwargs: Any) -> dict[str, int]:
        raise AssertionError("a plain merge must not run when a policy was asked for")


class ChangeStore(PlainStore):
    support = TableStoreSupport(merge_policies=frozenset({"change_detection", "soft_delete"}))

    def __init__(self) -> None:
        super().__init__()
        self.policies: list[ChangeMergePolicy] = []

    def change_merge_parquet(self, *, policy: ChangeMergePolicy, **_kwargs: Any) -> dict[str, int]:
        self.policies.append(policy)
        return {"rows_inserted": 1, "rows_updated": 1, "rows_unchanged": 0, "rows_deleted": 3}


def test_merge_config_no_longer_carries_change_tracking() -> None:
    with pytest.raises(PhloConfigError, match="soft_delete"):
        validate_merge_config("merge", "id", {"soft_delete": True})


def test_the_decorator_refuses_change_tracking_outside_a_merge() -> None:
    from phlo_dlt.decorator import phlo_ingestion

    with pytest.raises(PhloConfigError, match="merge_strategy='merge'"):
        phlo_ingestion(
            table_name="papers_append",
            unique_key="id",
            group="raw",
            merge_strategy="append",
            change_tracking=True,
        )


def test_the_decorator_records_the_policy() -> None:
    from pandera.pandas import DataFrameModel

    from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets, phlo_ingestion

    class PaperSchema(DataFrameModel):
        id: int
        name: str

    clear_ingestion_assets()

    @phlo_ingestion(
        table_name="papers_tracked",
        unique_key="id",
        group="raw",
        validation_schema=PaperSchema,
        change_tracking={"hash_exclude": ["name"], "soft_delete": True},
    )
    def papers_tracked(partition_date: str) -> Any:
        return [{"id": 1, "name": "a"}]

    (asset,) = get_ingestion_assets()
    clear_ingestion_assets()
    assert asset.metadata["change_tracking"] == POLICY.as_metadata()


def test_a_store_without_the_capability_is_refused_before_writing(tmp_path: Path) -> None:
    store = PlainStore()
    with pytest.raises(PhloConfigError, match="cannot do change_detection, soft_delete"):
        merge_to_table_store(
            get_logger("test"),
            store,  # type: ignore[arg-type]  # reason: duck-typed fake store
            _config(),
            [_parquet(tmp_path)],
            "main",
        )
    assert store.ensured is False


def test_a_partial_store_is_refused_for_what_it_lacks(tmp_path: Path) -> None:
    with pytest.raises(PhloConfigError, match="cannot do current_view"):
        merge_to_table_store(
            get_logger("test"),
            ChangeStore(),  # type: ignore[arg-type]  # reason: duck-typed fake store
            _config(ChangeMergePolicy(change_detection=True, soft_delete=True, current_view=True)),
            [_parquet(tmp_path)],
            "main",
        )


def test_the_policy_reaches_the_store_and_its_counts_come_back(tmp_path: Path) -> None:
    store = ChangeStore()
    metrics = merge_to_table_store(
        get_logger("test"),
        store,  # type: ignore[arg-type]  # reason: duck-typed fake store
        _config(),
        [_parquet(tmp_path)],
        "main",
        merge_config={"deduplication": True, "deduplication_method": "last"},
    )
    assert store.policies == [POLICY]
    assert metrics == {
        "rows_inserted": 1,
        "rows_deleted": 3,
        "rows_updated": 1,
        "rows_unchanged": 0,
    }


def test_nested_lists_split_into_child_tables_fail_fast(tmp_path: Path) -> None:
    pipeline, working_dir = setup_dlt_pipeline("child_guard_papers", "raw")
    rows = [{"id": 1, "authors": ["ada", "grace"]}]
    with pytest.raises(DltStagingError, match="papers__authors.*authors"):
        stage_to_parquet(
            get_logger("test"), pipeline, dlt.resource(rows, name="papers"), working_dir
        )

    pipeline, working_dir = setup_dlt_pipeline("child_guard_papers_json", "raw")
    staged = stage_to_parquet(
        get_logger("test"),
        pipeline,
        dlt.resource(rows, name="papers", columns={"authors": {"data_type": "json"}}),
        working_dir,
    )
    assert len(staged.parquet_paths) == 1


def test_a_store_without_the_capability_is_refused_before_the_source_is_read() -> None:
    from phlo_dlt.executor import DltIngester

    ingester = DltIngester(
        context=None,
        logger=get_logger("test_change_tracking_preflight"),
        table_config=_config(),
        table_store_resource=PlainStore(),  # type: ignore[arg-type]  # reason: test double
        dlt_source_func=lambda partition_date: pytest.fail("the source must not be read"),
    )

    with pytest.raises(PhloConfigError, match="change_detection"):
        ingester.run_ingestion(partition_key="2026-03-05")


def test_a_load_staged_as_several_files_soft_deletes_as_one_batch(tmp_path: Path) -> None:
    store = ChangeStore()
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    merge_to_table_store(
        get_logger("test"),
        store,  # type: ignore[arg-type]  # reason: duck-typed fake store
        _config(),
        [_parquet(first), _parquet(second)],
        "main",
    )
    # One store call sees every key, so no file soft-deletes another's rows.
    assert store.policies == [POLICY]
